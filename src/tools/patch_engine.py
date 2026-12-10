"""
ISHA Patch Engine — Apply unified diffs with git, then manual fallback.

Supports:
  * Unified diffs applied via `git apply --3way` and `git apply`
  * Robust manual hunk application with exact and fuzzy whitespace matching
  * SEARCH/REPLACE blocks with fuzzy whitespace tolerance
  * Line ending preservation (CRLF on Windows vs LF on Linux)
  * Patch validation via `git apply --check`
  * Apply failure classification and recording for Stage B reporting
"""

from __future__ import annotations

import difflib
import json
import os
import re
import subprocess
import time
from pathlib import Path
from typing import TypedDict

_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def _run(args: list, cwd: str, text: str, timeout: int = 60) -> tuple[bool, str]:
    try:
        proc = subprocess.run(
            args,
            cwd=cwd,
            input=text,
            capture_output=True,
            text=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
        )
        return proc.returncode == 0, (proc.stdout + proc.stderr).strip()
    except subprocess.TimeoutExpired:
        return False, f"Git operation timed out after {timeout}s"
    except Exception as exc:
        return False, f"Git operation failed: {exc}"


def apply_patch(repo_path: str, diff_text: str) -> tuple[bool, str]:
    """Apply a unified diff patch or SEARCH/REPLACE block. Returns (success: bool, message: str)."""
    if not diff_text or not diff_text.strip():
        return False, "Empty patch"

    try:
        root = Path(repo_path).resolve()
    except (ValueError, RuntimeError, OSError) as e:
        return False, f"Invalid repo path: {e}"

    if not root.is_dir():
        return False, f"Repo path is not a directory: {repo_path}"

    # 0) If SEARCH/REPLACE markers are detected, try search/replace first
    if "<<<<<<< SEARCH" in diff_text or "<<<< SEARCH" in diff_text:
        ok_sr, msg_sr = _apply_search_replace(root, diff_text)
        if ok_sr:
            return True, msg_sr

    diff = _normalize(diff_text)
    msg = ""
    # 1) git apply --3way (best fidelity inside a git repo)
    if (root / ".git").exists():
        ok, msg = _run(["git", "apply", "--3way", "--whitespace=nowarn", "-"], str(root), diff)
        if not ok:
            ok, msg2 = _run(["git", "apply", "--whitespace=nowarn", "-"], str(root), diff)
            msg = f"{msg}\n{msg2}"
        if ok:
            # P0-07: --3way can succeed with conflict markers left in files.
            if _files_have_markers(root, diff):
                return False, "git apply succeeded with conflict markers — rejecting"
            return True, "Applied via git apply --3way"

    # 2) Manual unified-diff hunk application with line-ending preservation
    msg_m = ""
    try:
        ok_m, msg_m = _apply_manual(root, diff)
        if ok_m:
            return True, msg_m
    except Exception as exc:
        msg_m = f"Manual apply failed: {exc}"

    # 3) Fallback: try SEARCH/REPLACE parser if not tried already
    ok_sr, msg_sr = _apply_search_replace(root, diff_text)
    if ok_sr:
        return True, msg_sr

    return False, f"{msg_m} (git: {msg}; sr: {msg_sr})"


def validate_patch(repo_path: str, diff_text: str) -> tuple[bool, str]:
    """Validate patch on a clean checkout using git apply --check.

    ``--ignore-whitespace`` is required on hosts whose checkout worktree is
    CRLF (Windows with autocrlf): the regenerated diff is LF, and without it
    the check false-flags every patch ("patch failed / corrupt patch") even
    though the harness — which applies the LF diff to the LF container
    checkout — would apply it cleanly. It still rejects genuinely broken
    hunks (verified: corrupt context line -> non-zero)."""
    if not diff_text or not diff_text.strip():
        return False, "Empty patch"
    try:
        root = Path(repo_path).resolve()
    except (ValueError, RuntimeError, OSError) as e:
        return False, f"Invalid repo path: {e}"
    if not root.is_dir() or not (root / ".git").exists():
        return True, "Not a git repo, skipping git apply --check"
    diff = _normalize(diff_text)
    ok, msg = _run(["git", "apply", "--check", "--whitespace=nowarn", "--ignore-whitespace", "-"], str(root), diff)
    return ok, msg


def classify_apply_failure(error_msg: str, diff_text: str = "") -> str:
    """Classify apply failure into {context_mismatch, whitespace, wrong_path, line_endings, malformed_hunk}."""
    err = (error_msg or "").lower()
    if any(h in err for h in ("corrupt patch", "malformed", "patch fragment without header", "fatal: git diff header")):
        return "malformed_hunk"
    if any(h in err for h in ("no such file", "does not exist", "missing file", "unrecognized file path")):
        return "wrong_path"
    if any(h in err for h in ("trailing whitespace", "whitespace error")):
        return "whitespace"
    if any(h in err for h in ("carriage return", "crlf", "\\r", "line ending")):
        return "line_endings"
    return "context_mismatch"


def record_apply_failure(
    instance_id: str,
    candidate_idx: int,
    round_idx: int,
    patch_text: str,
    error_msg: str,
) -> str:
    """Save failing patch and error to results/apply_failures/ and update summary.json."""
    root = os.environ.get("ISHA_RESULTS_DIR") or Path(__file__).resolve().parents[2] / "results"
    failures_dir = Path(root) / "apply_failures"
    failures_dir.mkdir(parents=True, exist_ok=True)

    cause = classify_apply_failure(error_msg, patch_text)
    slug = (instance_id or "unknown").replace("/", "__")
    base_name = f"{slug}_c{candidate_idx}_round{round_idx}"

    try:
        (failures_dir / f"{base_name}.patch").write_text(patch_text or "", encoding="utf-8")
        (failures_dir / f"{base_name}.json").write_text(
            json.dumps({
                "instance_id": instance_id,
                "candidate": candidate_idx,
                "round": round_idx,
                "error": error_msg,
                "cause": cause,
                "timestamp": time.time(),
            }, indent=2),
            encoding="utf-8",
        )

        summary_path = failures_dir / "summary.json"
        summary = {}
        if summary_path.is_file():
            try:
                summary = json.loads(summary_path.read_text(encoding="utf-8"))
            except Exception:
                summary = {}
        summary[cause] = summary.get(cause, 0) + 1
        summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    except Exception:
        pass
    return cause


def diagnose_missing_removals(worktree: str, diff_text: str, max_lines: int = 6) -> str:
    """Name hallucinated `-` lines so the coder can repair them.

    Returns "" when every removal line exists in its target file (exact or
    whitespace-insensitive). Otherwise returns a short hint listing the
    missing lines plus one real snippet from the target file, capped so it
    fits in a repair prompt. Never raises.
    """
    try:
        root = Path(worktree)
        if not root.is_dir():
            return ""
        diff = _normalize(diff_text or "")
        if not diff.strip():
            return ""
        hints: list[str] = []
        for record in _split_files(diff):
            rel = record["new"] or record["old"]
            if not rel:
                continue
            target = root / rel
            if not target.is_file():
                continue
            try:
                file_lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            exact = set(file_lines)
            soft = set(ln.strip() for ln in file_lines)
            missing: list[str] = []
            for hunk in record["hunks"]:
                for ln in hunk[1:]:
                    if not ln.startswith("-") or ln.startswith("---"):
                        continue
                    body = ln[1:]
                    if body not in exact and body.strip() not in soft:
                        missing.append(body.strip()[:120])
            missing = [m for m in missing if m][:max_lines]
            if missing:
                snippet = "\n".join(file_lines[:8])[:600]
                hints.append(
                    f"In {rel} these `-` lines were NOT found (do not invent them): "
                    + "; ".join(repr(m) for m in missing)
                    + f". Real file head:\n{snippet}"
                )
        return "\n".join(hints)[:1500]
    except Exception:
        return ""


def _normalize(diff_text: str) -> str:
    """Strip markdown fences and keep only the diff body."""
    text = diff_text.strip()
    if "```" in text:
        blocks = re.findall(r"```(?:diff|patch|[a-zA-Z0-9_+-]+)?\n(.*?)```", text, flags=re.S)
        if blocks:
            diff_blocks = [
                b for b in blocks
                if any(m in b for m in ("diff --git", "--- ", "+++ ", "@@"))
            ]
            pool = diff_blocks or blocks
            best_block = max(pool, key=lambda b: len(b))
            text = str(best_block).strip()
    markers = ("diff --git ", "--- a/", "--- ")
    starts = [text.find(m) for m in markers if text.find(m) != -1]
    if starts:
        text = text[min(starts):]
    return text.rstrip() + "\n"


class _FileRecord(TypedDict):
    old: str | None
    new: str | None
    hunks: list[list[str]]


def _split_files(diff: str) -> list[_FileRecord]:
    """Split a multi-file diff into per-file (path, hunks) records."""
    raw = diff.splitlines()
    files: list[_FileRecord] = []
    current: _FileRecord | None = None

    def _new_record() -> _FileRecord:
        return {"old": None, "new": None, "hunks": []}

    i = 0
    while i < len(raw):
        line = raw[i]
        if line.startswith("diff --git "):
            if current:
                files.append(current)
            current = _new_record()
            for token in line.split()[2:]:
                if token.startswith("a/"):
                    current["old"] = token[2:]
                elif token.startswith("b/"):
                    current["new"] = token[2:]
        elif line.startswith("--- ") and i + 1 < len(raw) and raw[i + 1].startswith("+++ "):
            if current is None:
                current = _new_record()
            elif current["hunks"]:
                files.append(current)
                current = _new_record()
            path = line[4:].strip()
            current["old"] = path[2:] if path.startswith("a/") else path
        elif line.startswith("+++ "):
            if current is None:
                current = _new_record()
            path = line[4:].strip()
            if path != "/dev/null":
                current["new"] = path[2:] if path.startswith("b/") else path
        elif line.startswith("@@"):
            if current is None:
                current = _new_record()
            current["hunks"].append([line])
        elif current is not None and current["hunks"]:
            current["hunks"][-1].append(line)
        i += 1

    if current:
        files.append(current)
    return [f for f in files if f["hunks"]]


def _apply_manual(root: Path, diff: str) -> tuple[bool, str]:
    applied = []
    errors = []
    for record in _split_files(diff):
        rel = record["new"] or record["old"]
        if not rel:
            errors.append("Unrecognized file path in diff")
            continue
        target = root / rel
        if not target.exists():
            is_new_file = (record["old"] or "") in ("/dev/null", "dev/null", "a/dev/null") or record["old"] is None
            if not is_new_file and record["old"] and (root / record["old"].lstrip("/\\")).exists():
                target = root / record["old"].lstrip("/\\")
            elif not is_new_file:
                # Strip nested-repo prefixes (e.g. tests/dummy_repo/calculator.py -> calculator.py in sandbox)
                parts = [p for p in rel.replace("\\", "/").split("/") if p]
                matched = next(
                    (root / "/".join(parts[idx:]) for idx in range(1, len(parts)) if (root / "/".join(parts[idx:])).is_file()),
                    None,
                )
                if matched is not None:
                    target = matched
            if not target.exists():
                if is_new_file:
                    # P0-07: new-file diff — create it from added lines.
                    try:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        content = "".join(
                            ln[1:] + "\n" for hunk in record["hunks"] for ln in hunk[1:] if ln.startswith("+") and not ln.startswith("+++")
                        )
                        target.write_text(content, encoding="utf-8")
                        applied.append(rel)
                        continue
                    except Exception as exc:
                        errors.append(f"Cannot create {rel}: {exc}")
                        continue
                else:
                    errors.append(f"Missing file: {rel}")
                    continue

        raw_bytes = target.read_bytes()
        is_crlf = b"\r\n" in raw_bytes
        newline = "\r\n" if is_crlf else "\n"

        original = raw_bytes.decode("utf-8", errors="replace").splitlines(keepends=True)
        updated = list(original)
        failed = False
        for hunk in record["hunks"]:
            ok, updated = _apply_hunk(updated, hunk, newline=newline)
            if not ok:
                errors.append(
                    f"Hunk failed in {rel}: {hunk[0]} — expected context "
                    f"not found in file: {_context_preview(hunk)}"
                )
                failed = True
                break
        if not failed:
            target.write_bytes("".join(updated).encode("utf-8"))
            applied.append(rel)

    if applied:
        # P0-07: partial apply (some files ok, some failed) is FAILURE, not success.
        if errors:
            return False, f"Partial apply: {', '.join(applied)} ok; failures: {'; '.join(errors)}"
        return True, f"Applied patch to: {', '.join(applied)}"
    return False, "; ".join(errors) or "No hunks applied"


def _apply_search_replace(root: Path, text: str) -> tuple[bool, str]:
    """Parse and apply SEARCH/REPLACE blocks with exact and fuzzy matching."""
    lines = text.splitlines()
    blocks = []
    current_file = None
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        # P0-07: allow spaces in file paths (was [a-zA-Z0-9_-./\\]+, missed "my file.py").
        file_m = re.match(r"^(?:###?\s*)?(?:File:\s*|Path:\s*|--- a/|\+\+\+ b/)?([a-zA-Z0-9_\-./\\ ]+\.[a-zA-Z0-9_]+)", line)
        if file_m and not line.startswith("<<<<"):
            cand_p = file_m.group(1).strip().replace("\\", "/")
            if (root / cand_p).is_file():
                current_file = cand_p

        if line.startswith("<<<<<<< SEARCH") or line.startswith("<<<< SEARCH"):
            search_lines = []
            replace_lines = []
            i += 1
            while i < len(lines) and not (lines[i].strip().startswith("=======") or lines[i].strip().startswith("====")):
                search_lines.append(lines[i])
                i += 1
            if i < len(lines):
                i += 1
            while i < len(lines) and not (lines[i].strip().startswith(">>>>>>> REPLACE") or lines[i].strip().startswith(">>>> REPLACE")):
                replace_lines.append(lines[i])
                i += 1
            blocks.append({
                "file": current_file,
                "search": search_lines,
                "replace": replace_lines,
            })
        i += 1

    if not blocks:
        return False, "No SEARCH/REPLACE blocks found"

    applied = []
    errors = []
    for b in blocks:
        rel = b["file"]
        search_lines = b["search"]
        replace_lines = b["replace"]

        target = None
        if rel and (root / rel).is_file():
            target = root / rel
        else:
            search_exact = "\n".join(search_lines)
            candidates = []
            for p in root.rglob("*.py"):
                if not p.is_file() or any(ign in p.parts for ign in (".git", "venv", ".venv", "__pycache__")):
                    continue
                try:
                    txt = p.read_text(encoding="utf-8", errors="replace")
                    if search_exact and search_exact in txt:
                        candidates.append(p)
                except Exception:
                    pass
            if len(candidates) == 1:
                target = candidates[0]
                rel = str(target.relative_to(root)).replace("\\", "/")

        if not target or not target.is_file():
            errors.append(f"Target file not found for block (hint: {rel})")
            continue

        raw_bytes = target.read_bytes()
        is_crlf = b"\r\n" in raw_bytes
        newline = "\r\n" if is_crlf else "\n"
        file_lines = raw_bytes.decode("utf-8", errors="replace").splitlines(keepends=True)
        stripped_file = [ln.rstrip("\r\n") for ln in file_lines]
        stripped_search = [ln.rstrip("\r\n") for ln in search_lines]

        idx = _locate(stripped_file, stripped_search, 0)
        if idx is None:
            idx = _locate_fuzzy(stripped_file, stripped_search, 0)
        if idx is None:
            idx = _locate_similar(stripped_file, stripped_search, 0)

        if idx is not None:
            new_lines = [f"{line}{newline}" for line in replace_lines]
            file_lines[idx : idx + len(stripped_search)] = new_lines
            target.write_bytes("".join(file_lines).encode("utf-8"))
            applied.append(rel)
        else:
            errors.append(f"Search block not found in {rel}")

    if applied:
        return True, f"Applied SEARCH/REPLACE to: {', '.join(set(applied))}"
    return False, "; ".join(errors) or "Failed to apply SEARCH/REPLACE blocks"


def _align_indentation(matched_lines: list, old_block: list, new_block: list) -> list:
    """Preserve file indentation when patch has whitespace/indentation drift.

    If the LLM emitted a replacement hunk whose indentation differs from the actual
    file (e.g. 12 spaces in diff vs 16 spaces in file under a nested statement or try/except),
    re-align new_block lines by the indentation delta to prevent SyntaxError: expected an indented block.
    """
    if not matched_lines or not old_block or not new_block:
        return new_block

    m_indent: int | None = None
    o_indent: int | None = None
    for m, o in zip(matched_lines, old_block):
        m_str = str(m).rstrip("\r\n")
        o_str = str(o).rstrip("\r\n")
        if m_str.strip() and o_str.strip():
            m_indent = len(m_str) - len(m_str.lstrip())
            o_indent = len(o_str) - len(o_str.lstrip())
            break

    if m_indent is None or o_indent is None or m_indent == o_indent:
        return new_block

    delta = m_indent - o_indent
    aligned = []
    for line in new_block:
        if not line.strip():
            aligned.append(line)
        elif delta > 0:
            aligned.append(" " * delta + line)
        else:
            trim = min(abs(delta), len(line) - len(line.lstrip()))
            aligned.append(line[trim:])
    return aligned


def _context_preview(hunk: list) -> str:
    """First context/removal line of a hunk — the line that failed to match."""
    for line in hunk[1:]:
        if line[:1] in (" ", "-"):
            return repr(line[1:][:120])
    return repr(hunk[0][:120])


def _apply_hunk(lines: list, hunk: list, newline: str = "\n") -> tuple[bool, list]:
    header = _HUNK_RE.match(hunk[0])
    start = int(header.group(1)) - 1 if header else 0

    body = [ln.rstrip("\r\n") for ln in hunk[1:] if not ln.startswith("\\")]
    old_block = [ln[1:] for ln in body if ln[:1] in (" ", "-")]
    new_block = [ln[1:] for ln in body if ln[:1] in (" ", "+")]
    if not old_block:
        # Insert-only hunk: nothing to match, anchor from the header offset.
        if _apply_body(lines, body, start, newline=newline):
            return True, lines
        return False, lines

    idx = _locate(lines, old_block, start)
    fuzzy_mode = None
    if idx is None:
        idx = _locate_fuzzy(lines, old_block, start)
        if idx is not None:
            fuzzy_mode = "whitespace_fuzzy"
    if idx is None:
        idx = _locate_similar(lines, old_block, start)
        if idx is not None:
            fuzzy_mode = "similarity_ratio"
    if idx is not None:
        if fuzzy_mode:
            print(f"  [patch_engine] {fuzzy_mode} apply anchored at line {idx} (offset {idx - start:+d})")
        aligned_new = _align_indentation(lines[idx : idx + len(old_block)], old_block, new_block)
        lines[idx : idx + len(old_block)] = [f"{line}{newline}" for line in aligned_new]
        return True, lines

    if _apply_body(lines, body, start, newline=newline):
        return True, lines

    # Anchor fallback: if surrounding context had noisy/hallucinated lines,
    # match uniquely on the actual lines being removed (-) and replace with (+)
    rem_lines = [ln[1:] for ln in body if ln.startswith("-")]
    add_lines = [ln[1:] for ln in body if ln.startswith("+")]
    if rem_lines:
        n_rem = len(rem_lines)
        want = [ln.rstrip("\r\n") for ln in rem_lines]
        soft = [ln.strip() for ln in want]
        matches = []
        for i in range(len(lines) - n_rem + 1):
            cur = [lines[j].rstrip("\r\n") for j in range(i, i + n_rem)]
            if cur == want:
                matches.append(i)
            elif [c.strip() for c in cur] == soft:
                matches.append(i)
        unique_matches = sorted(list(set(matches)))
        if len(unique_matches) == 1:
            m_idx = unique_matches[0]
            aligned_add = _align_indentation(lines[m_idx : m_idx + n_rem], rem_lines, add_lines)
            lines[m_idx : m_idx + n_rem] = [f"{line}{newline}" for line in aligned_add]
            return True, lines

    return False, lines


def _body_ops(body: list) -> list:
    """Group a hunk body into keep / replace / insert operations."""
    ops: list = []
    i = 0
    while i < len(body):
        ch = body[i][:1]
        if ch == " ":
            ops.append(("keep", [body[i][1:]], []))
            i += 1
        elif ch == "-":
            old: list = []
            new: list = []
            while i < len(body) and body[i][:1] in "-+":
                (old if body[i][:1] == "-" else new).append(body[i][1:])
                i += 1
            ops.append(("replace", old, new))
        elif ch == "+":
            new = []
            while i < len(body) and body[i][:1] == "+":
                new.append(body[i][1:])
                i += 1
            ops.append(("insert", [], new))
        else:
            i += 1
    return ops


def _apply_body(lines: list, body: list, start: int, newline: str = "\n") -> bool:
    """Apply a hunk operation-by-operation when the full block will not match."""
    ops = _body_ops(body)
    if not ops:
        return False
    work = list(lines)
    pos = start if 0 <= start < len(work) else 0
    anchored = False
    changed = 0
    for kind, old, new in ops:
        if kind == "keep":
            idx = _locate_near(work, old, pos)
            if idx is not None:
                pos = idx + len(old)
                anchored = True
            continue
        if kind == "replace":
            idx = _locate_near(work, old, pos, span=200) if anchored else None
            if idx is None:
                idx = _locate(work, old, pos)
            if idx is None:
                idx = _locate_fuzzy(work, old, pos)
            if idx is None:
                idx = _locate_similar(work, old, pos)
            if idx is None:
                return False
            aligned_new = _align_indentation(work[idx : idx + len(old)], old, new)
            work[idx : idx + len(old)] = [f"{line}{newline}" for line in aligned_new]
            pos = idx + len(aligned_new)
            anchored = True
            changed += 1
            continue
        if 0 <= pos <= len(work):
            work[pos:pos] = [f"{line}{newline}" for line in new]
            pos += len(new)
            changed += 1
    if changed > 0:
        lines[:] = work
        return True
    return False


def _locate_near(lines: list, content: list, center: int, span: int = 120) -> int | None:
    """Exact-then-whitespace match inside a window around *center*, fallback to full file."""
    if not content:
        return None
    n = len(content)
    want = [c.rstrip("\r\n") for c in content]
    soft = [c.strip() for c in want]

    # 1) Search locally within expanded window around center
    lo = max(0, center - span)
    hi = min(len(lines) - n + 1, center + span + 1)
    if lo < hi:
        for i in range(lo, hi):
            if [lines[j].rstrip("\r\n") for j in range(i, i + n)] == want:
                return i
        local_soft = [i for i in range(lo, hi) if [lines[j].rstrip("\r\n").strip() for j in range(i, i + n)] == soft]
        if len(local_soft) == 1:
            return local_soft[0]

    # 2) Fallback: search across entire file if line numbers drifted heavily.
    # P0.4 Ambiguity Guard: require a unique match across the entire file.
    exact_matches = [i for i in range(len(lines) - n + 1) if [lines[j].rstrip("\r\n") for j in range(i, i + n)] == want]
    if len(exact_matches) == 1:
        return exact_matches[0]

    soft_matches = [i for i in range(len(lines) - n + 1) if [lines[j].rstrip("\r\n").strip() for j in range(i, i + n)] == soft]
    if len(soft_matches) == 1:
        return soft_matches[0]

    return None


def _files_have_markers(root: Path, diff: str) -> bool:
    """True if any file touched by the diff now contains conflict markers."""
    try:
        for record in _split_files(diff):
            rel = record["new"] or record["old"]
            if not rel or rel in ("/dev/null", "dev/null"):
                continue
            target = root / rel
            if not target.is_file():
                continue
            try:
                text = target.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if "<<<<<<< " in text or ">>>>>>> " in text:
                return True
    except Exception:
        return False
    return False


_SIMILAR_AVG = 0.85
_SIMILAR_LINE = 0.75
# P0-07: cap fuzzy scan to ±200 lines around the hunk start (was whole-file O(N*M)).
_SIMILAR_WINDOW = 200


def _locate_similar(lines: list, old_block: list, start: int) -> int | None:
    """Similarity fallback for paraphrased context lines.

    Weak models sometimes re-emit the surrounding context slightly wrong
    (renamed local, dropped comma, altered trailing spaces that survived the
    whitespace pass). Exact and whitespace matching then fail even though the
    hunk belongs at one obvious place.  Slide a window the size of the old
    block over the file and keep the position where the lines are *mostly*
    the same.  Guardrails: only blocks with real content qualify, most
    non-blank lines must match individually, and the mean similarity has to
    clear 0.85 — below that, a silent wrong placement is worse than a failed
    apply.  Callers still run the static gate afterwards.
    """
    if not old_block or len(lines) < 3:
        return None
    n = len(old_block)
    if n > len(lines):
        return None
    want = [ln.rstrip("\r\n") for ln in old_block]
    if not any(w.strip() for w in want):
        return None
    # P0-07: require an anchor — first or last non-blank line must match closely.
    anchors = [w for w in (want[0], want[-1]) if w.strip()]
    file_norm = [ln.rstrip("\r\n") for ln in lines]

    lo = max(0, start - _SIMILAR_WINDOW)
    hi = min(len(file_norm) - n, start + _SIMILAR_WINDOW)
    if hi < lo:
        lo, hi = 0, max(0, len(file_norm) - n)

    best_idx: int | None = None
    best_score = 0.0
    for i in range(lo, hi + 1):
        window = file_norm[i : i + n]
        non_blank = 0
        good = 0
        total = 0.0
        for w, c in zip(want, window):
            if not w.strip() and not c.strip():
                total += 1.0
                continue
            non_blank += 1
            total += difflib.SequenceMatcher(None, w, c, autojunk=False).ratio()
            if c.strip() and (w in c or c in w or difflib.SequenceMatcher(None, w, c, autojunk=False).ratio() >= _SIMILAR_LINE):
                good += 1
        if non_blank == 0:
            continue
        score = total / n
        if score > best_score and score >= _SIMILAR_AVG and good >= max(1, non_blank // 2):
            # Anchor: first or last line must be a near-exact hit, else misplacement.
            first_ok = not anchors or difflib.SequenceMatcher(None, want[0], window[0], autojunk=False).ratio() >= 0.9 or want[0].strip() == window[0].strip()
            last_ok = len(want) < 2 or difflib.SequenceMatcher(None, want[-1], window[-1], autojunk=False).ratio() >= 0.9 or want[-1].strip() == window[-1].strip()
            if not (first_ok or last_ok):
                continue
            best_score = score
            best_idx = i
    return best_idx


def _locate_fuzzy(lines: list, old_block: list, start: int) -> int | None:
    """Whitespace-tolerant fallback used only after an exact match fails.

    P0.4 Ambiguity Guard: verifies that the soft match is unique across the file,
    or has a single local candidate near start, to prevent applying edits to the wrong method.
    """
    if not old_block:
        return None
    want = [ln.strip() for ln in old_block]
    n = len(want)
    if n > len(lines):
        return None

    matches = [i for i in range(len(lines) - n + 1) if [lines[j].rstrip("\r\n").strip() for j in range(i, i + n)] == want]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        # If multiple matches exist across the file, check if exactly one is close to `start`
        local = [m for m in matches if abs(m - start) <= 40]
        if len(local) == 1:
            return local[0]
        # Ambiguous across methods/classes — reject to prevent wrong-symbol edits!
        return None
    return None


def _locate(lines: list, old_block: list, start: int) -> int | None:
    if not old_block:
        return start if 0 <= start <= len(lines) else None
    if 0 <= start <= len(lines) - len(old_block):
        current = [ln.rstrip("\r\n") for ln in lines[start : start + len(old_block)]]
        if current == old_block:
            return start
    matches = [i for i in range(0, len(lines) - len(old_block) + 1) if [ln.rstrip("\r\n") for ln in lines[i : i + len(old_block)]] == old_block]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        local = [m for m in matches if abs(m - start) <= 40]
        if len(local) == 1:
            return local[0]
        return None
    return None
