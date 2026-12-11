#!/usr/bin/env python3
"""Generate docs/RESULTS.md strictly from verified on-disk benchmark artifacts."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _score_output() -> str:
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "score.py")],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    return (proc.stdout or "").strip()


def main() -> int:
    lines = [
        "# ISHA Verified Results Summary",
        "",
        "> Auto-generated from on-disk artifacts by `scripts/generate_results_doc.py`. Never hand-edited.",
        "",
        "## 1. SWE-bench Lite-300 (Historical Baseline — `scripts/score.py`)",
        "```text",
        _score_output(),
        "```",
        "",
    ]

    vm_report = ROOT / "results" / "verified-mini" / "harness_report.json"
    lines.append("## 2. SWE-bench Verified-mini (100 IDs, seed=42)")
    if vm_report.is_file():
        data = json.loads(vm_report.read_text(encoding="utf-8"))
        resolved = len(data.get("resolved_ids") or [])
        lines.append(f"- **Resolved**: `{resolved} / 100` (`{resolved:.1f}%` pass@1, `ISHA_MEMORY_FROZEN=1`)")
    else:
        lines.append("- *Pending* (`results/verified-mini/harness_report.json` not found)")
    lines.append("")

    cal_path = ROOT / "results" / "calibration_real.json"
    lines.append("## 3. Calibrated Abstention (`results/calibration_real.json`)")
    if cal_path.is_file():
        cal = json.loads(cal_path.read_text(encoding="utf-8"))
        lines.append(
            f"- **Validation Precision**: `{cal.get('validation_precision')}` at coverage `{cal.get('validation_coverage')}`, "
            f"`val_ece_scaled={cal.get('val_ece_scaled')}` (`n_val={cal.get('n_val')}`)"
        )
    else:
        lines.append("- *Pending* (`results/calibration_real.json` not found)")
    lines.append("")

    abl_path = ROOT / "results" / "ablations.md"
    lines.append("## 4. 4-Way Ablation Table")
    if abl_path.is_file():
        lines.append(abl_path.read_text(encoding="utf-8").strip())
    else:
        lines.append("- *Pending* (`results/ablations.md` not found)")
    lines.append("")

    live_path = ROOT / "results" / "live30" / "scorecard.md"
    lines.append("## 5. ISHA-Live-30 (Post-Cutoff OSS & GSoC Repos)")
    if live_path.is_file():
        lines.append(live_path.read_text(encoding="utf-8").strip())
    else:
        lines.append("- *Pending* (`results/live30/scorecard.md` not found)")
    lines.append("")

    out = ROOT / "docs" / "RESULTS.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
