import json
import sqlite3
from types import SimpleNamespace

from src.agents import fix_history
from src.bench import runner
from src.memory import store


def test_is_memory_frozen_env(monkeypatch):
    monkeypatch.delenv("ISHA_MEMORY_FROZEN", raising=False)
    assert store.is_memory_frozen() is False

    monkeypatch.setenv("ISHA_MEMORY_FROZEN", "0")
    assert store.is_memory_frozen() is False

    monkeypatch.setenv("ISHA_MEMORY_FROZEN", "1")
    assert store.is_memory_frozen() is True


def test_store_blocks_all_writes_when_frozen(monkeypatch, tmp_path):
    db_file = tmp_path / "memory.db"
    # Pre-create schema while unfrozen so we can verify zero writes occur when frozen.
    monkeypatch.setenv("ISHA_MEMORY_FROZEN", "0")
    conn = store._connect(db_file)
    conn.execute("DELETE FROM episodic_invariants")
    conn.commit()
    conn.close()

    monkeypatch.setenv("ISHA_MEMORY_FROZEN", "1")
    assert store.record_attempt(
        instance_id="django__django-12345",
        repo="django/django",
        issue="bug",
        strategy="minimal_diff",
        model="test-model",
        patch="diff --git a/x.py b/x.py",
        critic_score=0.9,
        tests_passed=True,
        path=db_file,
    ) is False
    assert store.resolve("django__django-12345", resolved=True, path=db_file) is False
    assert store.record_episodic_invariant("django", "new rule", path=db_file) is False

    conn = sqlite3.connect(str(db_file))
    try:
        outcomes_count = conn.execute("SELECT COUNT(*) FROM outcomes").fetchone()[0]
        invariants_count = conn.execute("SELECT COUNT(*) FROM episodic_invariants").fetchone()[0]
        assert outcomes_count == 0
        assert invariants_count == 0
        assert store.reap_orphans(conn) == 0
    finally:
        conn.close()


def test_fix_history_blocks_writes_when_frozen(monkeypatch, tmp_path):
    ledger = tmp_path / "fix_history.jsonl"
    monkeypatch.setenv("ISHA_FIX_HISTORY_PATH", str(ledger))
    monkeypatch.setenv("ISHA_MEMORY_FROZEN", "1")

    state = SimpleNamespace(
        patch="diff --git a/a.py b/a.py\n+x = 1\n",
        issue_text="sample issue",
        test_output="1 passed",
        repo_path="django/django",
        instance_id="django__django-1",
        plan="plan",
        critic_verdict="PASS",
        critic_score=0.9,
        strategy="minimal_diff",
    )
    assert fix_history.record_fix(state) is False
    assert not ledger.exists()


def test_sync_resolved_to_memory_noop_when_frozen(monkeypatch, capsys):
    import scripts.sync_resolved_to_memory as sync_mod

    monkeypatch.setenv("ISHA_MEMORY_FROZEN", "1")
    sync_mod.sync_all()
    captured = capsys.readouterr()
    assert "ISHA_MEMORY_FROZEN=1" in captured.out


def test_runner_save_checkpoint_logs_memory_frozen(monkeypatch, tmp_path):
    monkeypatch.setenv("ISHA_MEMORY_FROZEN", "1")
    out_dir = tmp_path / "inst"
    runner.save_checkpoint(out_dir, {"instance_id": "django__django-1", "done": True})
    saved = json.loads((out_dir / "meta.json").read_text(encoding="utf-8"))
    assert saved["memory_frozen"] is True

    monkeypatch.setenv("ISHA_MEMORY_FROZEN", "0")
    runner.save_checkpoint(out_dir, {"instance_id": "django__django-1", "done": True})
    saved_unfrozen = json.loads((out_dir / "meta.json").read_text(encoding="utf-8"))
    assert saved_unfrozen["memory_frozen"] is False


def test_dataset_verified_does_not_overwrite_lite(monkeypatch, tmp_path):
    from src.bench import dataset

    monkeypatch.setattr(dataset, "DATA_DIR", tmp_path)
    lite_file = tmp_path / "swebench_lite.json"
    lite_file.write_text('[{"instance_id": "lite-1"}]', encoding="utf-8")

    verified_path = dataset._cache_path_for("princeton-nlp/SWE-bench_Verified")
    assert verified_path == tmp_path / "swebench_verified.json"
    verified_path.write_text('[{"instance_id": "verified-1"}]', encoding="utf-8")

    monkeypatch.setenv("ISHA_BENCH_DATASET", "princeton-nlp/SWE-bench_Verified")
    rows = dataset.load_records()
    assert len(rows) == 1
    assert rows[0]["instance_id"] == "verified-1"
    assert rows[0]["image"] == "swebench/sweb.eval.x86_64.verified-1:latest"
    assert json.loads(lite_file.read_text(encoding="utf-8")) == [{"instance_id": "lite-1"}]
