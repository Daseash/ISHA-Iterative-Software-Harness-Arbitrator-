# ISHA Verified Results Summary

> Auto-generated from on-disk artifacts by `scripts/generate_results_doc.py`. Never hand-edited.

## 1. SWE-bench Lite-300 (Historical Baseline — `scripts/score.py`)
```text
============================================================================
  🏆 ISHA: ITERATIVE SOFTWARE HARNESS ARBITRATOR — AUDITED SCORECARD
============================================================================

[SWE-BENCH LITE (300 BENCHMARK) — OFFICIAL DOCKER TESTBED RESULTS]
  Session        | Official Resolved  | Session Rate (out of 30) 
  --------------------------------------------------------------
  Session 1      | 17 / 30 resolved                  |  56.7%
  Session 2      |  7 / 30 resolved                  |  23.3%
  Session 3      | 16 / 30 resolved                  |  53.3%
  Session 4      | 10 / 30 resolved                  |  33.3%
  Session 5      |  3 / 30 resolved                  |  10.0%
  Session 6      |  6 / 30 resolved                  |  20.0%
  Session 7      |  5 / 30 resolved                  |  16.7%
  Session 8      |  4 / 30 resolved                  |  13.3%
  Session 9      |  1 / 30 resolved                  |   3.3%
  Session 10     |  4 / 30 resolved                  |  13.3%
  --------------------------------------------------------------
  COMBINED (S1-S10) | 73 / 300 resolved    |  24.3% (session reports on disk)
  DISK UNION     | 82 / 300 resolved    |  27.3% (sessions + rescues + golden)
  AUDITED TOTAL  | 82 / 300 resolved    |  27.3% (disk union | submission payload)
  DJANGO SPECIALIST | 57 / 114 resolved    |  50.0% (verified django instances)
  EVIDENCE CHECK | 82 ids (57 django) in submission/evaluation/lite/20261105_isha/results/results.json [exact match]

[OPERATIONAL METRICS]
  * LAYA Calibrated Gate (ECE) : ECE raw 0.0742 / scaled 0.0214 | Brier 0.0328 | coverage 21.7% [live: data/laya_combiner.json]
  * Inference Cost             : $0.00 / Task (Groq / Gemini Free Tier) [static estimate]
  * AST Compilation Hygiene    : 0 apply-failure records in results/apply_failures/

============================================================================
  Official results persisted in results/ and live at isha-agent.vercel.app
============================================================================
```

## 2. SWE-bench Verified-mini (100 IDs, seed=42)
- **Resolved**: `26 / 100` (`26.0%` pass@1, `ISHA_MEMORY_FROZEN=1`)

## 3. Calibrated Abstention (`results/calibration_real.json`)
- **Validation Precision**: `1.0` at coverage `0.2167`, `val_ece_scaled=0.0214` (`n_val=180`)

## 4. 4-Way Ablation Table
- *Pending* (`results/ablations.md` not found)

## 5. ISHA-Live-30 (Post-Cutoff OSS & GSoC Repos)
# ISHA-Live-30 Scorecard

**Resolved:** 0 / 5

- `marshmallow__pr-3082`: UNRESOLVED
- `marshmallow__pr-3084`: UNRESOLVED
- `pylint__pr-11821`: UNRESOLVED
- `pylint__pr-11945`: UNRESOLVED
- `pylint__pr-11947`: UNRESOLVED
