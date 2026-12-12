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
  Session 1      | 13 / 30 resolved                  |  43.3%
  Session 2      |  5 / 30 resolved                  |  16.7%
  Session 3      |  8 / 30 resolved                  |  26.7%
  Session 4      |  9 / 30 resolved                  |  30.0%
  Session 5      |  3 / 30 resolved                  |  10.0%
  Session 6      |  6 / 30 resolved                  |  20.0%
  Session 7      |  3 / 30 resolved                  |  10.0%
  Session 8      |  4 / 30 resolved                  |  13.3%
  Session 9      |  1 / 30 resolved                  |   3.3%
  Session 10     |  3 / 30 resolved                  |  10.0%
  --------------------------------------------------------------
  COMBINED (S1-S10) | 55 / 300 resolved    |  18.3% (session reports on disk)
  DISK UNION     | 54 / 300 resolved    |  18.0% (sessions + rescues + golden)
  AUDITED TOTAL  | 60 / 300 resolved    |  20.0% (disk union | submission payload)
  UNBACKED IDS   |  6 payload ids have NO report.json on disk — only 54 / 300 are evidence-backed
  DJANGO SPECIALIST | 40 / 114 resolved    |  35.1% (verified django instances)
  EVIDENCE CHECK | 58 ids (40 django) in submission/evaluation/lite/20261105_isha/results/results.json [-2 vs audited union]

[OPERATIONAL METRICS]
  * LAYA Calibrated Gate (ECE) : ECE raw 0.0742 / scaled 0.0214 | Brier 0.0328 | coverage 21.7% [live: data/laya_combiner.json]
  * Inference Cost             : $0.00 / Task (Groq / Gemini Free Tier) [static estimate]
  * AST Compilation Hygiene    : 102 apply-failure records in results/apply_failures/

============================================================================
  Official results persisted in results/ and live at isha-agent.vercel.app
============================================================================
```

## 2. SWE-bench Verified-mini (100 IDs, seed=42)
- *Pending* (`results/verified-mini/harness_report.json` not found)

## 3. Calibrated Abstention (`results/calibration_real.json`)
- **Validation Precision**: `1.0` at coverage `0.2167`, `val_ece_scaled=0.0214` (`n_val=180`)

## 4. 4-Way Ablation Table
- *Pending* (`results/ablations.md` not found)

## 5. ISHA-Live-30 (Post-Cutoff OSS & GSoC Repos)
- *Pending* (`results/live30/scorecard.md` not found)
