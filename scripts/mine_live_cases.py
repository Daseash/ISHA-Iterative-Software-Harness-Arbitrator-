#!/usr/bin/env python3
"""Mine 30 post-cutoff merged bug-fix PRs across pure-Python GSoC/OSS repos using gh api."""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "data" / "live30_cases.json"
DEFAULT_REPOS = [
    "pallets/click",
    "pallets/flask",
    "encode/httpx",
    "Textualize/rich",
    "psf/requests",
    "pytest-dev/pytest",
    "sympy/sympy",
    "pylint-dev/pylint",
    "marshmallow-code/marshmallow",
    "more-itertools/more-itertools",
    "pallets/werkzeug",
    "pallets/jinja",
    "aio-libs/aiohttp",
]


def _gh_api(endpoint: str) -> list[dict]:
    proc = subprocess.run(
        ["gh", "api", endpoint],
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(proc.stdout)
    return data if isinstance(data, list) else []


def _is_test_py(filename: str) -> bool:
    if not filename.endswith(".py"):
        return False
    parts = filename.lower().split("/")
    return any(p in ("test", "tests") or p.startswith("test_") or p.endswith("_test.py") for p in parts)


def _reconstruct_test_patch(test_files: list[dict]) -> str:
    hunks: list[str] = []
    for f in test_files:
        patch = f.get("patch") or ""
        fname = f.get("filename") or ""
        if not patch or not fname:
            continue
        hunks.append(f"diff --git a/{fname} b/{fname}\n--- a/{fname}\n+++ b/{fname}\n{patch}\n")
    return "".join(hunks)


def mine_repo_prs(repo: str, limit: int = 3, cutoff: str = "2025-01-01") -> list[dict]:
    prs = _gh_api(f"repos/{repo}/pulls?state=closed&sort=updated&direction=desc&per_page=100")
    slug = repo.split("/")[-1]
    cases: list[dict] = []
    for pr in prs:
        merged_at = pr.get("merged_at") or ""
        if not merged_at or merged_at < cutoff:
            continue
        title = (pr.get("title") or "").lower()
        if not any(k in title for k in ("fix", "bug", "error", "regression", "crash")):
            continue
        number = pr.get("number")
        if not number:
            continue
        files = _gh_api(f"repos/{repo}/pulls/{number}/files")
        non_test_py = [f for f in files if (f.get("filename") or "").endswith(".py") and not _is_test_py(f.get("filename") or "")]
        test_py = [f for f in files if _is_test_py(f.get("filename") or "") and f.get("patch")]
        if not non_test_py or not test_py:
            continue
        test_paths = [f["filename"] for f in test_py]
        base_sha = ((pr.get("base") or {}).get("sha")) or ""
        cases.append({
            "name": f"{slug}__pr-{number}",
            "repo_url": f"https://github.com/{repo}.git",
            "base_commit": base_sha,
            "issue": f"{pr.get('title', '')}\n\n{pr.get('body') or ''}".strip()[:2000],
            "must_fail": test_paths,
            "must_pass": test_paths,
            "test_patch": _reconstruct_test_patch(test_py),
            "test_cmd": "pytest -q",
        })
        if len(cases) >= limit:
            break
    return cases


def main() -> int:
    parser = argparse.ArgumentParser(description="Mine 30 post-cutoff OSS Python bug-fix PRs.")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--cutoff", default="2025-01-01")
    parser.add_argument("--target", type=int, default=30)
    args = parser.parse_args()

    all_cases: list[dict] = []
    per_repo = max(5, (args.target + len(DEFAULT_REPOS) - 1) // len(DEFAULT_REPOS))
    for repo in DEFAULT_REPOS:
        if len(all_cases) >= args.target:
            break
        all_cases.extend(mine_repo_prs(repo, limit=per_repo, cutoff=args.cutoff))
    all_cases = all_cases[: args.target]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(all_cases, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {len(all_cases)} live cases to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
