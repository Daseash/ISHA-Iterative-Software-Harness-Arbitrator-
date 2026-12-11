#!/usr/bin/env python3
"""Deterministic seed=42 100-instance SWE-bench Verified-mini slice generator."""
from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "data" / "slices" / "verified-mini.json"


def build_verified_mini(
    out_path: Path = DEFAULT_OUT,
    seed: int = 42,
    count: int = 100,
    dataset_name: str = "princeton-nlp/SWE-bench_Verified",
) -> list[str]:
    from datasets import load_dataset

    ds = load_dataset(dataset_name, split="test")
    all_ids = sorted(str(row["instance_id"]) for row in ds)
    rng = random.Random(seed)
    selected = sorted(rng.sample(all_ids, min(count, len(all_ids))))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(selected, indent=2) + "\n", encoding="utf-8")
    return selected


def main() -> int:
    parser = argparse.ArgumentParser(description="Build SWE-bench Verified-mini slice.")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--count", type=int, default=100)
    args = parser.parse_args()
    selected = build_verified_mini(out_path=args.out, seed=args.seed, count=args.count)
    print(f"Wrote {len(selected)} instance IDs to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
