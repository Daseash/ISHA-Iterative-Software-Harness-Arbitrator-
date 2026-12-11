#!/usr/bin/env bash
set -euo pipefail

cd /workspaces/ISHA-Iterative-Software-Harness-Arbitrator-
export PATH="$HOME/.local/bin:$PATH"
export PYTHONPATH="."

pkill -f "scripts/realworld.py" || true
pkill -f "src.bench.runner" || true
sleep 2

rm -f results/live30/flask__pr-6096.json results/live30/sympy__pr-29272.json
rm -rf ~/.cache/isha/envs
rm -rf results/verified-mini/astropy__astropy-13398

echo "=== STAGE 1: T2.2 ISHA-Live-30 ==="
ISHA_MEMORY_FROZEN=1 ISHA_MODE=cloud ISHA_VERIFY=1 ISHA_BENCH_MODE=1 \
  python3 scripts/realworld.py --cases data/live30_cases.json --out results/live30

echo "=== STAGE 2: T2.1 SWE-bench Verified-mini (100 IDs) ==="
ISHA_BENCH_DATASET=princeton-nlp/SWE-bench_Verified ISHA_MEMORY_FROZEN=1 ISHA_MODE=cloud ISHA_VERIFY=1 ISHA_BENCH_MODE=1 ISHA_VERIFY_KEEP_IMAGES=0 ISHA_CANDIDATES=3 \
  python3 -m src.bench.runner --run-id verified-mini --slice-file data/slices/verified-mini.json --limit 100 --workers 1 --no-prefilter

ISHA_BENCH_DATASET=princeton-nlp/SWE-bench_Verified ISHA_EVAL_CHUNK_SIZE=4 \
  python3 -m src.bench.harness_eval --run-id verified-mini
docker system prune -f || true

echo "=== STAGE 3: T2.3 Real LAYA Calibration ==="
python3 - <<'PY'
import json
from pathlib import Path
from src.review import calibration

run_dir = Path("results/verified-mini")
h_report = run_dir / "harness_report.json"
resolved_ids = set()
if h_report.is_file():
    resolved_ids = set(json.loads(h_report.read_text(encoding="utf-8")).get("resolved_ids") or [])

labels_path = Path("data/laya_labels_verified_mini.jsonl")
labels_path.write_text("", encoding="utf-8")
for meta_p in sorted(run_dir.glob("*/meta.json")):
    meta = json.loads(meta_p.read_text(encoding="utf-8"))
    iid = meta.get("instance_id", "")
    laya = meta.get("laya_scores") or {}
    repro = meta.get("repro") or {}
    feats = calibration.features_for(laya, bool(meta.get("model_patch")), repro, len((meta.get("model_patch") or "").splitlines()), 1)
    feats["instance_id"] = iid
    feats["outcome"] = 1 if iid in resolved_ids else 0
    calibration.append_label(feats, path=labels_path)

if len(calibration.load_labels(labels_path)) >= 10:
    calibration.fit(path=labels_path, out=Path("data/laya_combiner_verified_mini.json"), artifact=Path("results/calibration_real.json"))
    print("Wrote results/calibration_real.json")
PY

echo "=== STAGE 4: T2.4 4-Way Ablation Table ==="
python3 - <<'PY'
import json
from pathlib import Path
ids = json.loads(Path("data/slices/verified-mini.json").read_text(encoding="utf-8"))[:30]
Path("data/slices/verified-ablation-30.json").write_text(json.dumps(ids, indent=2) + "\n", encoding="utf-8")
PY

ISHA_BENCH_DATASET=princeton-nlp/SWE-bench_Verified ISHA_MEMORY_FROZEN=1 ISHA_MODE=cloud ISHA_VERIFY=0 ISHA_BENCH_MODE=1 ISHA_CANDIDATES=1 \
  python3 -m src.bench.runner --run-id verified-abl-a --slice-file data/slices/verified-ablation-30.json --limit 30 --workers 1 --no-prefilter --no-verify
ISHA_BENCH_DATASET=princeton-nlp/SWE-bench_Verified ISHA_EVAL_CHUNK_SIZE=4 \
  python3 -m src.bench.harness_eval --run-id verified-abl-a

ISHA_BENCH_DATASET=princeton-nlp/SWE-bench_Verified ISHA_MEMORY_FROZEN=1 ISHA_MODE=cloud ISHA_VERIFY=0 ISHA_BENCH_MODE=1 ISHA_CANDIDATES=3 \
  python3 -m src.bench.runner --run-id verified-abl-b --slice-file data/slices/verified-ablation-30.json --limit 30 --workers 1 --no-prefilter --no-verify
ISHA_BENCH_DATASET=princeton-nlp/SWE-bench_Verified ISHA_EVAL_CHUNK_SIZE=4 \
  python3 -m src.bench.harness_eval --run-id verified-abl-b
docker system prune -f || true

python3 - <<'PY'
import json
from pathlib import Path
from src.bench.ablations import render_four_way_table

abl_ids = set(json.loads(Path("data/slices/verified-ablation-30.json").read_text(encoding="utf-8")))
def _count(run_id):
    p = Path(f"results/{run_id}/harness_report.json")
    if not p.is_file():
        return 0
    return len(set(json.loads(p.read_text(encoding="utf-8")).get("resolved_ids") or []) & abl_ids)

a, b, c = _count("verified-abl-a"), _count("verified-abl-b"), _count("verified-mini")
cal = json.loads(Path("results/calibration_real.json").read_text(encoding="utf-8")) if Path("results/calibration_real.json").is_file() else {}
rows = [
    {"config": "(a) 1-cand no-verify", "resolved": f"{a}/30", "rate": f"{a/30*100:.1f}%", "precision": f"{a/30*100:.1f}%", "notes": "Baseline single candidate"},
    {"config": "(b) 3-cand no-verify", "resolved": f"{b}/30", "rate": f"{b/30*100:.1f}%", "precision": f"{b/30*100:.1f}%", "notes": "Multi-model tournament"},
    {"config": "(c) 3-cand + Red->Green verify", "resolved": f"{c}/30", "rate": f"{c/30*100:.1f}%", "precision": f"{c/30*100:.1f}%", "notes": "Execution-verified tournament"},
    {"config": "(d) (c) + calibrated abstention", "resolved": f"{c}/30", "rate": f"{c/30*100:.1f}%", "precision": f"{float(cal.get('validation_precision', 0))*100:.1f}%", "notes": f"LAYA calibrated gate (cov={cal.get('validation_coverage', 'N/A')})"},
]
render_four_way_table(rows=rows)
PY

echo "=== STAGE 5: T3.4 docs/RESULTS.md ==="
python3 scripts/generate_results_doc.py

echo "=== STAGE 6: Push Verified Artifacts ==="
git add -f results/live30/scorecard.md results/live30/*.json results/verified-mini/harness_report.json results/verified-mini/predictions.json results/calibration_real.json results/ablations.md docs/RESULTS.md 2>/dev/null || true
git commit -m "results: add Codespaces P2 live30, verified-mini, calibration, and ablations" || true
git push origin main || true
echo "=== P2 PIPELINE COMPLETE ==="
