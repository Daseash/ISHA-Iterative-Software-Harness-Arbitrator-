"""Deterministic SEARCH/REPLACE edit-block parser and unified-diff converter."""
from __future__ import annotations

import difflib
import re
from pathlib import Path

_SOURCE_EXTS = (
    ".py", ".pyx", ".pxd", ".txt", ".cfg", ".ini", ".toml",
    ".yaml", ".yml", ".json", ".rst", ".md", ".c", ".h", ".cpp", ".js", ".ts",
)
_LINE_NUM_RE = re.compile(r"^\s*\d+:\s?")


def has_search_replace(text: str) -> bool:
    """Return True when ``text`` contains at least one SEARCH/REPLACE edit block."""
    return bool(text and "<<<<<<< SEARCH" in text and ">>>>>>> REPLACE" in text)


def _clean_rel_path(raw_header: str) -> str:
    h = (raw_header or "").strip()
    h = re.sub(r"^(?:File\s*:\s*|###+\s*|---+\s*|\+\+\+\s*)", "", h, flags=re.I).strip()
    h = h.strip("`*\"' ")
    if h.startswith(("a/", "b/")):
        h = h[2:]
    if h.startswith("./"):
        h = h[2:]
    return h.replace("\\", "/")


def _extract_file_header(line: str) -> str:
    cleaned = _clean_rel_path(line)
    if not cleaned or any(ch.isspace() for ch in cleaned) or ".." in Path(cleaned).parts:
        return ""
    if "/" in cleaned or cleaned.endswith(_SOURCE_EXTS):
        return cleaned
    return ""


def _parse_blocks(text: str) -> list[tuple[str, str, str]]:
    """Parse sequential SEARCH/REPLACE blocks with sticky file headers and fence skipping."""
    blocks: list[tuple[str, str, str]] = []
    lines = text.replace("\r\n", "\n").splitlines()
    current_file = ""
    i = 0
    n = len(lines)
    while i < n:
        stripped = lines[i].strip()
        if stripped.startswith("<<<<<<< SEARCH"):
            i += 1
            search_lines: list[str] = []
            while i < n and not lines[i].strip().startswith("======="):
                search_lines.append(lines[i])
                i += 1
            if i >= n:
                break
            i += 1  # skip =======
            replace_lines: list[str] = []
            while i < n and not lines[i].strip().startswith(">>>>>>> REPLACE"):
                replace_lines.append(lines[i])
                i += 1
            if i >= n:
                break
            blocks.append((current_file, "\n".join(search_lines), "\n".join(replace_lines)))
            i += 1
            continue
        if stripped and not stripped.startswith(("```", "~~~")):
            hdr = _extract_file_header(lines[i])
            if hdr:
                current_file = hdr
        i += 1
    return blocks


def _splice_lines(content: str, orig_lines: list[str], start: int, span: int, rep_lines: list[str]) -> str:
    updated = orig_lines[:start] + rep_lines + orig_lines[start + span :]
    trailing_nl = "\n" if content.endswith("\n") else ""
    return "\n".join(updated) + trailing_nl


def _apply_exact_or_rstrip(content: str, search: str, replace: str) -> str | None:
    if not search:
        return None
    if content.count(search) == 1:
        return content.replace(search, replace, 1)

    orig_lines = content.splitlines()
    search_lines = search.splitlines()
    if not search_lines:
        return None
    norm_search = [ln.rstrip() for ln in search_lines]
    n = len(norm_search)
    matches = [idx for idx in range(len(orig_lines) - n + 1) if [ln.rstrip() for ln in orig_lines[idx : idx + n]] == norm_search]
    if len(matches) == 1:
        rep_lines = replace.splitlines() if replace else []
        return _splice_lines(content, orig_lines, matches[0], n, rep_lines)
    return None


def _strip_line_numbers(text: str) -> tuple[str, bool]:
    lines = text.splitlines()
    non_empty = [ln for ln in lines if ln.strip()]
    if not non_empty or not all(_LINE_NUM_RE.match(ln) for ln in non_empty):
        return text, False
    return "\n".join(_LINE_NUM_RE.sub("", ln, count=1) for ln in lines), True


def _apply_single_block(content: str, search: str, replace: str) -> str | None:
    res = _apply_exact_or_rstrip(content, search, replace)
    if res is not None:
        return res

    # Line-number prefix recovery (e.g. copied from ` 208: code` snippets).
    stripped_search, had_nums = _strip_line_numbers(search)
    if had_nums:
        stripped_replace, _ = _strip_line_numbers(replace)
        res = _apply_exact_or_rstrip(content, stripped_search, stripped_replace)
        if res is not None:
            return res
        search, replace = stripped_search, stripped_replace

    # Whitespace-indent fallback for multi-line blocks.
    orig_lines = content.splitlines()
    search_lines = search.splitlines()
    non_empty_search = [ln for ln in search_lines if ln.strip()]
    if len(non_empty_search) < 2:
        return None
    norm_search = [ln.strip() for ln in search_lines]
    n = len(norm_search)
    matches = [idx for idx in range(len(orig_lines) - n + 1) if [ln.strip() for ln in orig_lines[idx : idx + n]] == norm_search]
    if len(matches) != 1:
        return None

    start = matches[0]
    first_orig_ws = len(orig_lines[start]) - len(orig_lines[start].lstrip())
    first_srch_ws = len(non_empty_search[0]) - len(non_empty_search[0].lstrip())
    delta = first_orig_ws - first_srch_ws
    rep_lines = []
    for ln in (replace.splitlines() if replace else []):
        if not ln.strip():
            rep_lines.append("")
        elif delta >= 0:
            rep_lines.append((" " * delta) + ln)
        else:
            trim = min(-delta, len(ln) - len(ln.lstrip()))
            rep_lines.append(ln[trim:])
    return _splice_lines(content, orig_lines, start, n, rep_lines)


def _resolve_hint_file(root: Path, hint_files: list[str] | None, search: str, replace: str) -> str:
    if not hint_files:
        return ""
    matched: list[str] = []
    seen: set[str] = set()
    for hf in hint_files:
        rel = _clean_rel_path(hf)
        if not rel or rel in seen or ".." in Path(rel).parts:
            continue
        seen.add(rel)
        cand = root / rel
        if not cand.is_file():
            continue
        text = cand.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
        if _apply_single_block(text, search, replace) is not None:
            matched.append(rel)
            if len(matched) > 1:
                return ""
    return matched[0] if len(matched) == 1 else ""


def search_replace_to_unified_diff(text: str, repo_path: str | Path, hint_files: list[str] | None = None) -> str:
    """Convert SEARCH/REPLACE blocks in ``text`` into a POSIX-LF unified diff."""
    if not has_search_replace(text) or not repo_path:
        return ""
    root = Path(repo_path)
    if not root.is_dir():
        return ""

    by_file: dict[str, list[tuple[str, str]]] = {}
    for raw_rel, search, replace in _parse_blocks(text):
        rel = raw_rel if (raw_rel and ".." not in Path(raw_rel).parts and (root / raw_rel).is_file()) else ""
        if not rel:
            rel = _resolve_hint_file(root, hint_files, search, replace)
        if not rel:
            continue
        by_file.setdefault(rel, []).append((search, replace))

    diff_chunks: list[str] = []
    for rel, blocks in by_file.items():
        target = root / rel
        if not target.is_file():
            continue
        orig = target.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
        cur = orig
        for search, replace in blocks:
            nxt = _apply_single_block(cur, search, replace)
            if nxt is not None:
                cur = nxt
        if cur == orig:
            continue
        udiff = list(difflib.unified_diff(orig.splitlines(), cur.splitlines(), fromfile=f"a/{rel}", tofile=f"b/{rel}", lineterm=""))
        if udiff:
            diff_chunks.append(f"diff --git a/{rel} b/{rel}\n" + "\n".join(udiff))

    return ("\n".join(diff_chunks) + "\n") if diff_chunks else ""
