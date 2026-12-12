"""P0-09: runner fail-closed (corrupt regen, no_confident_fix, real model)."""

from src.bench.runner import _categorize_unsolved


def test_no_confident_fix_preserved():
    assert _categorize_unsolved({"escalation": "no confident fix"}, {"message": ""}) == "no_confident_fix"
    assert _categorize_unsolved({}, {"message": "no candidate survived verification"}) == "no_confident_fix"
    # timeout still wins
    assert _categorize_unsolved({"failure_category": "timeout"}, {"message": "no confident fix"}) == "timeout"


def test_write_predictions_real_model(tmp_path):
    import json

    from src.bench.runner import write_predictions

    inst = tmp_path / "a__b-1"
    inst.mkdir()
    (inst / "meta.json").write_text(json.dumps({
        "instance_id": "a__b-1",
        "status": "done",
        "model_patch": "diff",
        "model_log": [{"role": "coder", "model": "gemini-3.5-flash-lite"}],
    }), encoding="utf-8")
    out = write_predictions(tmp_path)
    preds = json.loads(out.read_text(encoding="utf-8"))
    assert preds[0]["model_name_or_path"] == "gemini-3.5-flash-lite"


def test_write_predictions_keeps_live_coder_when_only_repro_offline(tmp_path):
    import json
    from src.bench.runner import write_predictions

    # 1. Auxiliary repro fell back to offline, but coder was live -> MUST NOT be quarantined
    d1 = tmp_path / "inst_live_coder"
    d1.mkdir()
    (d1 / "meta.json").write_text(json.dumps({
        "instance_id": "django__django-11211",
        "status": "done",
        "offline_calls": 1,
        "model_patch": "diff --git a/django/db/models/fields/__init__.py b/django/db/models/fields/__init__.py\n--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n+b\n",
        "model_log": [
            {"role": "repro", "model": "offline_brain"},
            {"role": "coder", "model": "groq/qwen/qwen3.8-27b"},
        ],
    }), encoding="utf-8")

    # 2. Pure offline coder -> MUST be quarantined
    d2 = tmp_path / "inst_offline_coder"
    d2.mkdir()
    (d2 / "meta.json").write_text(json.dumps({
        "instance_id": "inst_off",
        "status": "done",
        "offline_calls": 1,
        "model_patch": "diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-a\n+b\n",
        "model_log": [{"role": "coder", "model": "offline_brain"}],
    }), encoding="utf-8")

    out = write_predictions(tmp_path)
    preds = json.loads(out.read_text(encoding="utf-8"))
    ids = [p["instance_id"] for p in preds]
    assert "django__django-11211" in ids
    assert "inst_off" not in ids
