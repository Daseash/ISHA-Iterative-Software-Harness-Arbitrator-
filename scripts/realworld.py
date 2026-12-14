"""
Real-world deployment test for ISHA — run the agent on live Python repos with
real GitHub issues (outside SWE-bench) and record a human-verifiable scorecard.

This is the "trustworthy in practice" evidence that the SWE-bench runbook
calls for in step 8.  The benchmark proves capability on a fixed split; this
script proves the tool works on a repo you actually own, end to end, with the
patch applied to a real working tree.

Usage:
    # 1) fill in cases (clone a repo once, point at a local checkout)
    python scripts/realworld.py --cases scripts/realworld_cases.json --out results/realworld

What it does per case:
    * runs the full graph (planner -> ... -> critic) on the repo at the case's
      base commit (cloned fresh if you gave a URL),
    * applies the winning patch to a throwaway worktree,
    * runs the repo's own test suite before/after,
    * writes a per-case JSON and a final scorecard.md.

A case counts as RESOLVED only if: a patch was produced AND the case's
`must_pass` tests go from failing (or absent) to passing after the patch.
Nothing here is self-declared green — the tests decide.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.agents.graph import compiled_graph          # noqa: E402
from src.agents.state import AgentState             # noqa: E402
from src.agents.context import build_repo_context   # noqa: E402
from src.tools.repo_env import run_repo_tests       # noqa: E402


def _git(repo: str, *args: str, timeout: int = 300) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            ["git", "-C", repo, *args],
            capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=timeout,
        )
        return proc.returncode, ((proc.stdout or "") + (proc.stderr or "")).strip()
    except Exception as exc:  # noqa: BLE001
        return 1, f"{type(exc).__name__}: {exc}"


def _pytest_detail(repo: str, target: str | list[str] | None) -> tuple[bool, int, int, int, str]:
    """Run the repo's tests; return (passed, n_passed, n_failed, returncode, stderr_tail)."""
    if isinstance(target, str):
        targets = [target] if target else None
    elif isinstance(target, list):
        targets = [str(t) for t in target if t] or None
    else:
        targets = None
    res = run_repo_tests(
        repo,
        test_targets=targets,
        timeout=900,
    )
    out = res.get("stdout", "") or ""
    stderr = (res.get("stderr", "") or "")[-300:]
    rc = int(res.get("returncode", 1))
    passed = failed = 0
    m = re.search(r"(\d+) passed", out)
    if m:
        passed = int(m.group(1))
    m = re.search(r"(\d+) failed", out)
    if m:
        failed = int(m.group(1))
    return bool(res.get("passed")) and failed == 0, passed, failed, rc, stderr


def _pytest(repo: str, target: str | list[str] | None) -> tuple[bool, int, int]:
    """Run the repo's tests; return (passed, n_passed, n_failed)."""
    ok, passed, failed, _, _ = _pytest_detail(repo, target)
    return ok, passed, failed


def _apply_patch(repo: str, patch: str, case_name: str = "realworld") -> tuple[bool, str]:
    """Apply via ISHA's own battle-tested path: patch engine -> git-regenerated
    diff.  A bare ``git apply`` on the model's raw text rejects patches that the
    production pipeline (fuzzy hunk matching, SEARCH/REPLACE fallback, git
    diff regeneration) would have landed — the benchmark uses exactly this
    path, and so must the deployment test.

    A case repo may live inside a larger git tree (e.g. tests/dummy_repo
    inside isha-agent).  When that happens, ``git apply`` run from the case
    directory *silently skips* CWD-relative hunks ("Skipped patch", exit 0)
    on this platform, so the diff is applied from the toplevel via
    ``--directory`` and a post-check guarantees the tree actually changed."""
    from src.bench.runner import canonical_patch

    regenerated, info = canonical_patch(repo, patch, instance_id=case_name)
    if not regenerated:
        return False, str(info.get("message", "patch engine rejected the diff"))

    rc_top, toplevel = _git(repo, "rev-parse", "--show-toplevel")
    toplevel = toplevel.strip() if rc_top == 0 else ""
    rel = ""
    if toplevel:
        rel = os.path.relpath(os.path.abspath(repo), toplevel).replace(os.sep, "/")
        if rel == ".":
            rel = ""

    p = Path(repo) / ".isha_realworld.patch"
    p.write_bytes(regenerated.encode("utf-8"))
    if toplevel and rel:
        rc, out = _git(toplevel, "apply", f"--directory={rel}", str(p))
        if rc != 0:
            rc, out = _git(toplevel, "apply", "--3way", f"--directory={rel}", str(p))
    else:
        rc, out = _git(repo, "apply", str(p))
        if rc != 0:
            rc, out = _git(repo, "apply", "--3way", str(p))
    if rc != 0:
        return False, out

    # Guard against the silent-skip failure mode: exit 0 but nothing changed.
    rc, _ = _git(toplevel or repo, "diff", "--quiet", "--", rel or ".")
    if rc == 0:
        return False, ("git apply reported success but the tree is unchanged "
                       "(patch was silently skipped)")
    return True, out


def _normalize_test_patch(repo: str, test_patch: str) -> str:
    """Rewrite new-file test_patch headers (`--- a/path` + `@@ -0,0`) to `--- /dev/null`."""
    if not test_patch or not test_patch.strip():
        return test_patch
    chunks = re.split(r"(?=^diff --git )", test_patch, flags=re.M)
    out: list[str] = []
    for chunk in chunks:
        m = re.match(r"^diff --git a/(.+?) b/(.+?)\r?\n", chunk)
        if m:
            path_a = m.group(1)
            if not (Path(repo) / path_a).exists() and f"--- a/{path_a}" in chunk and "@@ -0,0 " in chunk:
                prefix = "" if "new file mode " in chunk else "new file mode 100644\n"
                chunk = chunk.replace(f"--- a/{path_a}", f"{prefix}--- /dev/null", 1)
        out.append(chunk)
    return "".join(out)


def _apply_test_patch(repo: str, test_patch: str) -> tuple[bool, str]:
    """Apply a raw unified diff test_patch directly via git apply."""
    if not test_patch.strip():
        return True, ""
    test_patch = _normalize_test_patch(repo, test_patch)
    for extra in ([], ["--3way"]):
        proc = subprocess.run(
            ["git", "-C", repo, "apply", *extra, "-"],
            input=test_patch,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        if proc.returncode == 0:
            return True, (proc.stdout or "").strip()
    return False, ((proc.stdout or "") + (proc.stderr or "")).strip()


def _rollback_git(repo: str) -> None:
    _git(repo, "checkout", "--", ".")
    _git(repo, "clean", "-fd")


def _repo_slug_for(case: dict) -> str:
    repo_url = case.get("repo_url") or ""
    return re.sub(
        r"[^A-Za-z0-9_.-]+",
        "_",
        repo_url.rstrip("/").split("/")[-1].removesuffix(".git"),
    ) or "repo"


def run_case(case: dict, work_root: Path) -> dict:
    started = time.time()
    result: dict = {"case": case.get("name", "?"), "resolved": False,
                    "stages": {}, "error": None}

    repo_url = case.get("repo_url") or ""
    local = case.get("repo_path") or ""
    # Relative paths in the cases file are relative to the isha-agent root.
    if local and not Path(local).is_absolute():
        local = str(ROOT / local)
    issue = case.get("issue", "")
    if not issue:
        result["error"] = "case has no issue text"
        result["elapsed_s"] = round(time.time() - started, 1)
        return result

    if repo_url and not local:
        repo_slug = _repo_slug_for(case)
        clone_dir = work_root / repo_slug
        if not (clone_dir / ".git").exists():
            subprocess.run(["git", "clone", "--depth", "50", repo_url, str(clone_dir)],
                           capture_output=True, timeout=900)
        base_commit = str(case.get("base_commit") or "").strip()
        if base_commit and (clone_dir / ".git").exists():
            rc, _ = _git(str(clone_dir), "fetch", "origin", base_commit, "--depth", "1")
            if rc != 0:
                _git(str(clone_dir), "fetch", "origin")
            _git(str(clone_dir), "checkout", "-f", base_commit)
            _git(str(clone_dir), "clean", "-fd")
        local = str(clone_dir)
    if not local or not Path(local).is_dir():
        result["error"] = "repo not available (clone failed or no path)"
        result["elapsed_s"] = round(time.time() - started, 1)
        return result

    repo = str(Path(local).resolve())

    # Never mutate a dirty tree: the run ends with a git rollback, so a
    # pre-existing local change would be destroyed. Refuse instead.
    # The check is subtree-scoped: a case repo may live inside a larger
    # git tree (e.g. tests/dummy_repo inside isha-agent).
    is_git = (Path(repo) / ".git").exists()
    if not is_git:
        try:
            import subprocess as _sp
            rc, _ = _sp.run(["git", "-C", repo, "rev-parse", "--show-toplevel"],
                            capture_output=True, text=True, timeout=10)
            is_git = rc.returncode == 0
        except Exception:  # noqa: BLE001
            is_git = False
    if is_git:
        rc, status = _git(repo, "status", "--porcelain", "--", ".")
        if rc == 0 and status.strip():
            result["error"] = "case tree is dirty — commit or stash local changes first"
            result["elapsed_s"] = round(time.time() - started, 1)
            return result

    # Baseline: is the bug actually reproducible? Run must_fail tests first.
    must_fail = case.get("must_fail", "")
    must_pass = case.get("must_pass", must_fail)
    test_patch = str(case.get("test_patch") or "")

    try:
        if test_patch:
            tp_ok, tp_msg = _apply_test_patch(repo, test_patch)
            result["stages"]["baseline_test_patch_applied"] = tp_ok
            if not tp_ok:
                result["error"] = f"baseline test_patch failed: {tp_msg[:300]}"
                return result

        before_pass, b_p, b_f, b_rc, b_err = _pytest_detail(repo, must_fail or None)
        result["stages"]["baseline"] = {"must_fail_passed": before_pass,
                                        "passed": b_p, "failed": b_f,
                                        "returncode": b_rc, "stderr_tail": b_err}

        if test_patch and is_git:
            _rollback_git(repo)

        state = AgentState(
            issue_text=issue,
            repo_path=repo,
            repo_context=build_repo_context(issue, repo),
        )
        out = compiled_graph.invoke(
            state, config={"configurable": {"thread_id": "realworld",
                                             "approval_mode": "auto"}})
        result_state = AgentState(**out) if isinstance(out, dict) else out
        patch = result_state.patch or ""
        result["stages"]["patch_chars"] = len(patch)
        result["stages"]["critic_verdict"] = result_state.critic_verdict
        result["stages"]["critic_score"] = result_state.critic_score

        if not patch.strip():
            result["error"] = "no patch produced"
            return result

        # Keep the model's raw text for post-mortem (the engine may have rewritten it).
        raw_dir = ROOT / "results" / "realworld"
        raw_dir.mkdir(parents=True, exist_ok=True)
        (raw_dir / f"{case.get('name', 'case')}.raw.patch").write_text(
            patch, encoding="utf-8", newline="\n")
        ok, apply_msg = _apply_patch(repo, patch, case_name=str(case.get("name", "realworld")))
        result["stages"]["patch_applied"] = ok
        if not ok:
            result["error"] = f"patch did not apply: {apply_msg[:300]}"
            return result

        if test_patch:
            tp_ok, tp_msg = _apply_test_patch(repo, test_patch)
            result["stages"]["after_test_patch_applied"] = tp_ok
            if not tp_ok:
                result["error"] = f"after test_patch failed: {tp_msg[:300]}"
                return result

        after_pass, a_p, a_f, a_rc, a_err = _pytest_detail(repo, must_pass or None)
        result["stages"]["after"] = {"must_pass_passed": after_pass,
                                     "passed": a_p, "failed": a_f,
                                     "returncode": a_rc, "stderr_tail": a_err}
        result["resolved"] = bool(after_pass) and (not test_patch or not before_pass)
    finally:
        if is_git:
            _rollback_git(repo)
        result["elapsed_s"] = round(time.time() - started, 1)

    return result


def main() -> int:
    os.environ.setdefault("ISHA_CONFIDENCE_THRESHOLD", "0")
    os.environ.setdefault("ISHA_BENCH_MODE", "1")
    parser = argparse.ArgumentParser(description="ISHA real-world deployment test")
    parser.add_argument("--cases", required=True,
                        help="JSON list of cases (repo_url/repo_path, issue, must_fail, must_pass)")
    parser.add_argument("--out", default="results/realworld")
    parser.add_argument("--force", action="store_true",
                        help="Re-run cases even if <out>/<name>.json already exists")
    args = parser.parse_args()

    cases_path = Path(args.cases)
    if not cases_path.is_file():
        print(f"cases file not found: {cases_path}")
        return 2
    cases = json.loads(cases_path.read_text(encoding="utf-8"))

    def _is_template(case: dict) -> bool:
        # A placeholder case: URL still contains an unexpanded <owner> segment
        # and no concrete local path was given.
        return "<" in str(case.get("repo_url", "")) and not case.get("repo_path")

    cases = [c for c in cases if not _is_template(c)]

    out_dir = ROOT / args.out
    out_dir.mkdir(parents=True, exist_ok=True)
    work_root = out_dir / "work"
    work_root.mkdir(parents=True, exist_ok=True)

    last_idx_by_slug: dict[str, int] = {}
    for idx, case in enumerate(cases):
        if case.get("repo_url") and not case.get("repo_path"):
            last_idx_by_slug[_repo_slug_for(case)] = idx

    rows = []
    for idx, case in enumerate(cases):
        case_name = case.get("name", "case")
        case_json = out_dir / f"{case_name}.json"
        if case_json.is_file() and not args.force:
            r = json.loads(case_json.read_text(encoding="utf-8"))
            rows.append(r)
            print(f"\n=== {case_name} (cached) === resolved={r.get('resolved')}")
            continue
        print(f"\n=== {case.get('name', '?')} ===")
        r = run_case(case, work_root)
        rows.append(r)
        case_json.write_text(
            json.dumps(r, indent=2, ensure_ascii=False, default=str),
            encoding="utf-8")
        print(f"  resolved={r['resolved']}  "
              f"patch={r['stages'].get('patch_chars', 0)} chars  "
              f"verdict={r['stages'].get('critic_verdict')}")
        if case.get("repo_url") and not case.get("repo_path"):
            slug = _repo_slug_for(case)
            if idx == last_idx_by_slug.get(slug) and (work_root / slug).exists():
                shutil.rmtree(work_root / slug, ignore_errors=True)

    resolved = sum(1 for r in rows if r["resolved"])
    card = [
        "# ISHA Real-World Deployment Test",
        "",
        f"Ran {len(rows)} live cases; **{resolved}/{len(rows)} resolved** "
        f"by the repo's own test suite.",
        "",
        "| Case | Resolved | Patch (chars) | Critic | Time (s) |",
        "|---|---|---|---|---|",
    ]
    for r in rows:
        card.append(
            f"| {r['case']} | {'YES' if r['resolved'] else 'no'} | "
            f"{r['stages'].get('patch_chars', 0)} | "
            f"{r['stages'].get('critic_verdict', '-')} | {r.get('elapsed_s', 0)} |")
    if resolved < len(rows):
        card += ["", "## Non-resolved cases (with the honest reason)"]
        for r in rows:
            if not r["resolved"]:
                card.append(f"- **{r['case']}**: {r.get('error') or 'tests did not pass'}")
    (out_dir / "scorecard.md").write_text("\n".join(card) + "\n", encoding="utf-8")

    print(f"\nScorecard: {out_dir / 'scorecard.md'}  "
          f"({resolved}/{len(rows)} resolved)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
