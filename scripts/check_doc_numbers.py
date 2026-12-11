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
    errors = 0
    for doc in docs:
        if not doc.exists():
            continue
        content = doc.read_text(encoding="utf-8", errors="replace")
        if "86 / 300" in content or "86/300" in content:
            if metrics.get("disk_union") != "86/300":
                print(f"WARN: {doc} cites 86/300 while DISK UNION is {metrics.get('disk_union')}")
                errors += 1
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
