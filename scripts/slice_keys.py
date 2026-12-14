"""Split GEMINI_API_KEYS and GROQ_API_KEYS into disjoint slices for parallel shards."""
from __future__ import annotations

import argparse
import os
from pathlib import Path


def slice_list(items: list[str], slot: int, slots: int) -> list[str]:
    if not items or slots <= 1:
        return items
    slot = slot % slots
    return [item for idx, item in enumerate(items) if idx % slots == slot]


def main() -> int:
    parser = argparse.ArgumentParser(description="Slice API keys disjointly across parallel slots")
    parser.add_argument("--slot", type=int, required=True)
    parser.add_argument("--slots", type=int, default=2)
    parser.add_argument("--github-env", action="store_true")
    args = parser.parse_args()

    gem = [k.strip() for k in (os.getenv("GEMINI_API_KEYS") or "").split(",") if k.strip()]
    grq = [k.strip() for k in (os.getenv("GROQ_API_KEYS") or "").split(",") if k.strip()]
    gem_s = slice_list(gem, args.slot, args.slots)
    grq_s = slice_list(grq, args.slot, args.slots)

    lines = []
    if gem_s:
        lines.append(f"GEMINI_API_KEYS={','.join(gem_s)}")
        lines.append(f"GOOGLE_API_KEY={gem_s[0]}")
    if grq_s:
        lines.append(f"GROQ_API_KEYS={','.join(grq_s)}")
        lines.append(f"GROQ_API_KEY={grq_s[0]}")

    payload = "\n".join(lines) + ("\n" if lines else "")
    if args.github_env and os.getenv("GITHUB_ENV"):
        with Path(os.environ["GITHUB_ENV"]).open("a", encoding="utf-8") as fh:
            fh.write(payload)
    else:
        print(f"slot={args.slot}/{args.slots} gemini={len(gem_s)} groq={len(grq_s)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
