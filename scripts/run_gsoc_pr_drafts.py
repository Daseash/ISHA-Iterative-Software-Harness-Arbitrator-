"""Generate human-reviewable GSoC/OSS PR drafts using ISHA (never auto-opens PRs)."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def fetch_issue_text(repo: str, number: int) -> tuple[str, str]:
    """Fetch GitHub issue title and body via REST API."""
    url = f"https://api.github.com/repos/{repo}/issues/{number}"
    headers = {"Accept": "application/vnd.github+json"}
    token = os.getenv("GH_TOKEN") or os.getenv("GITHUB_TOKEN") or ""
    if token:
        headers["Authorization"] = f"Bearer {token}"
    resp = requests.get(url, headers=headers, timeout=20)
    resp.raise_for_status()
    data = resp.json()
    title = str(data.get("title") or "").strip()
    body = str(data.get("body") or "").strip()
    return title, f"{title}\n\n{body}".strip()


def render_pr_draft(entry: dict, title: str, patch: str, test_ok: bool, test_tail: str) -> str:
    """Render a transparent, human-reviewable PR_DRAFT.md (never auto-opens)."""
    repo = entry["repo"]
    issue = entry["issue"]
    slug = entry["slug"]
    policy = entry.get("policy", "Disclose AI assistance and review every line.")
    status = "PASS" if test_ok else "NEEDS_REVIEW"
    return (
        f"# PR Draft: {repo}#{issue} — {title}\n\n"
        f"Closes https://github.com/{repo}/issues/{issue}\n\n"
        f"## Policy & AI Disclosure\n"
        f"- **Repo Policy**: {policy}\n"
        f"- **Disclosure**: Generated with assistance from ISHA autonomous software engineering harness; "
        f"requires human line-by-line review before opening publicly.\n\n"
        f"## Local Test Verification\n"
        f"- **Status**: `{status}`\n"
        f"```text\n{(test_tail or '(no test output)')[-1500:]}\n```\n\n"
        f"## Canonical Patch\n"
        f"```diff\n{patch.strip()}\n```\n\n"
        f"## Manual PR Command (Run Only After Human Review)\n"
        f"```bash\n"
        f"# git apply results/gsoc_pr_drafts/{slug}/patch.diff\n"
        f"# gh pr create --repo {repo} --title \"fix: {title[:60]}\" --body-file results/gsoc_pr_drafts/{slug}/PR_DRAFT.md\n"
        f"```\n"
    )


def run_entry(entry: dict, out_dir: Path, work_root: Path) -> dict:
    from src.agents.context import build_repo_context
    from src.agents.graph import compiled_graph
    from src.agents.state import AgentState
    from src.bench.runner import canonical_patch
    from src.tools.repo_env import run_repo_tests

    started = time.time()
    slug = entry["slug"]
    repo_slug = entry["repo"]
    issue_num = int(entry["issue"])
    case_dir = out_dir / slug
    case_dir.mkdir(parents=True, exist_ok=True)
    clone_dir = work_root / slug
    res: dict = {"slug": slug, "repo": repo_slug, "issue": issue_num, "patch_chars": 0, "test_ok": False, "error": None}

    try:
        title, issue_text = fetch_issue_text(repo_slug, issue_num)
        res["title"] = title
        subprocess.run(
            ["git", "clone", "--depth", "1", f"https://github.com/{repo_slug}.git", str(clone_dir)],
            check=True, capture_output=True, timeout=300,
        )
        state = AgentState(
            issue_text=issue_text,
            repo_path=str(clone_dir),
            repo_context=build_repo_context(issue_text, str(clone_dir)),
        )
        out = compiled_graph.invoke(state, config={"configurable": {"thread_id": slug, "approval_mode": "auto"}})
        final_state = AgentState(**out) if isinstance(out, dict) else out
        raw_patch = final_state.patch or ""
        patch, _ = canonical_patch(str(clone_dir), raw_patch, instance_id=slug)
        res["patch_chars"] = len(patch)

        if not patch.strip():
            res["error"] = "no valid patch produced"
        else:
            (case_dir / "patch.diff").write_text(patch, encoding="utf-8", newline="\n")
            ap = subprocess.run(["git", "-C", str(clone_dir), "apply", str(case_dir / "patch.diff")], capture_output=True, text=True)
            if ap.returncode != 0:
                subprocess.run(["git", "-C", str(clone_dir), "apply", "--3way", str(case_dir / "patch.diff")], capture_output=True, text=True)
            hint = entry.get("test_hint") or ""
            targets = [hint] if (hint and (clone_dir / hint).exists()) else None
            test_res = run_repo_tests(str(clone_dir), test_targets=targets, timeout=300)
            test_ok = bool(test_res.get("passed"))
            test_tail = ((test_res.get("stdout") or "") + "\n" + (test_res.get("stderr") or "")).strip()[-1500:]
            res["test_ok"] = test_ok
            (case_dir / "PR_DRAFT.md").write_text(render_pr_draft(entry, title, patch, test_ok, test_tail), encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        res["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        shutil.rmtree(clone_dir, ignore_errors=True)
        res["elapsed_s"] = round(time.time() - started, 1)
        (case_dir / "result.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    return res


def main() -> int:
    os.environ.setdefault("ISHA_CONFIDENCE_THRESHOLD", "0")
    os.environ.setdefault("ISHA_BENCH_MODE", "1")
    parser = argparse.ArgumentParser(description="Generate Top-5 GSoC/OSS PR drafts")
    parser.add_argument("--cases", default="data/gsoc_top5_issues.json")
    parser.add_argument("--out", default="results/gsoc_pr_drafts")
    args = parser.parse_args()

    entries = json.loads((ROOT / args.cases).read_text(encoding="utf-8"))
    out_dir = ROOT / args.out
    out_dir.mkdir(parents=True, exist_ok=True)
    work_root = out_dir / "_work"
    work_root.mkdir(parents=True, exist_ok=True)

    rows = [run_entry(e, out_dir, work_root) for e in entries]
    lines = [
        "# ISHA Top-5 GSoC/OSS PR Drafts",
        "",
        "> Human-reviewed drafts only — no public PRs are opened automatically.",
        "",
        "| Issue | Patch (chars) | Tests | Draft |",
        "|---|---:|:---:|---|",
    ]
    for r in rows:
        st = "PASS" if r["test_ok"] else ("NO_PATCH" if r["patch_chars"] == 0 else "NEEDS_REVIEW")
        draft = f"[{r['slug']}/PR_DRAFT.md]({r['slug']}/PR_DRAFT.md)" if r["patch_chars"] > 0 else (r.get("error") or "-")
        lines.append(f"| {r['repo']}#{r['issue']} | {r['patch_chars']} | {st} | {draft} |")
    (out_dir / "SUMMARY.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
