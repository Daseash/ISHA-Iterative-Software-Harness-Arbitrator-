#!/usr/bin/env python3
"""Check that README.md and AGENTS.md numbers match scripts/score.py output."""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PARENT = ROOT.parent


def parse_score_output(text: str) -> dict[str, str]:
    patterns = {
        "disk_union": r"DISK UNION\s*\|\s*(\d+\s*/\s*\d+)",
        "audited_total": r"AUDITED TOTAL\s*\|\s*(\d+\s*/\s*\d+)",
        "unbacked_ids": r"UNBACKED IDS\s*\|\s*(\d+)",
        "django": r"DJANGO SPECIALIST\s*\|\s*(\d+\s*/\s*\d+)",
    }
    found: dict[str, str] = {}
    for key, pat in patterns.items():
        m = re.search(pat, text)
        if m:
            found[key] = re.sub(r"\s+", "", m.group(1))
    return found


def main() -> int:
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "score.py")],
        capture_output=True,
        text=True,
        cwd=str(ROOT),
    )
    if proc.returncode != 0:
        print(f"FAIL: score.py exited {proc.returncode}")
        return 1
    metrics = parse_score_output(proc.stdout)
    print(f"score.py metrics: {metrics}")
    docs = [ROOT / "README.md", PARENT / "AGENTS.md", ROOT / "AGENTS.md"]
    website_src = ROOT / "website" / "src"
    if website_src.is_dir():
        docs.extend(sorted(website_src.rglob("*.ts")))
        docs.extend(sorted(website_src.rglob("*.tsx")))
    stale_tokens = ("86 / 300", "86/300", "69 / 120", "69/120", "69 / 114", "69/114", "55 / 300", "55/300", "40 / 114", "40/114", "65 / 300", "65/300", "44 / 114", "44/114")
    errors = 0
    for doc in docs:
        if not doc.exists():
            continue
        content = doc.read_text(encoding="utf-8", errors="replace")
        for tok in stale_tokens:
            if tok in content and metrics.get("disk_union") not in (tok.replace(" ", ""),):
                print(f"WARN: {doc} cites stale '{tok}' while DISK UNION is {metrics.get('disk_union')}")
                errors += 1
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
