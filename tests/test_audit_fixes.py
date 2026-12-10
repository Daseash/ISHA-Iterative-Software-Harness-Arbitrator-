"""TDD regression tests for non-Django S5-S10 audit fixes and rate-limit/timeout hardening."""

from __future__ import annotations

import json
import subprocess
import threading
import time
from concurrent.futures import Future
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest


# ── 1. gates.py & runner.py: headerless diffs, canonical_patch, resume ──────

def test_changed_files_handles_headerless_diffs_and_dev_null():
    from src.bench.gates import changed_files

    patch_text = (
        "--- sympy/printing/mathml.py\n"
        "+++ sympy/printing/mathml.py\n"
        "@@ -1,2 +1,2 @@\n"
        "-x = 1\n"
        "+x = 2\n"
    )
    assert changed_files(patch_text) == ["sympy/printing/mathml.py"]

    delete_patch = (
        "--- a/old_mod.py\n"
        "+++ /dev/null\n"
        "@@ -1 +0,0 @@\n"
        "-x = 1\n"
    )
    assert changed_files(delete_patch) == ["old_mod.py"]


def test_compile_gate_rejects_diff_missing_hunks(tmp_path):
    from src.bench.gates import compile_gate

    bad = "--- a/foo.py\n+++ b/foo.py\n+just stray plus without hunk\n"
    res = compile_gate(str(tmp_path), bad)
    assert res.ok is False
    assert any("hunk" in e.lower() or "changed files" in e.lower() for e in res.errors)


def test_canonical_patch_regenerates_before_compile_gate_for_headerless_diff(tmp_path):
    from src.bench.runner import canonical_patch

    repo = tmp_path / "repo"
    (repo / "pkg").mkdir(parents=True)
    target = repo / "pkg" / "mod.py"
    target.write_text("def f():\n    return 1\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=str(repo), check=True)
    subprocess.run(["git", "config", "core.autocrlf", "false"], cwd=str(repo), check=True)
    subprocess.run(["git", "config", "user.email", "t@e.com"], cwd=str(repo), check=True)
    subprocess.run(["git", "config", "user.name", "T"], cwd=str(repo), check=True)
    subprocess.run(["git", "add", "."], cwd=str(repo), check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=str(repo), check=True)

    # Headerless diff without trailing newline (like sympy__sympy-16106)
    raw = "--- pkg/mod.py\n+++ pkg/mod.py\n@@ -1,2 +1,2 @@\n def f():\n-    return 1\n+    return 2"
    regen, info = canonical_patch(str(repo), raw, "sympy__sympy-16106")
    assert info["applied"] is True
    assert info["regenerated"] is True
    assert info["gates"]["changed_files"] == ["pkg/mod.py"]
    assert regen.startswith("diff --git a/pkg/mod.py b/pkg/mod.py")
    assert regen.endswith("\n")


def test_run_bench_retry_failed_re_runs_timeout_and_offline_checkpoints(monkeypatch, tmp_path):
    from src.bench import runner

    results_dir = tmp_path / "results"
    run_dir = results_dir / "s10"
    (run_dir / "inst_ok").mkdir(parents=True)
    (run_dir / "inst_ok" / "meta.json").write_text(
        json.dumps({"instance_id": "inst_ok", "status": "done", "model_patch": "diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-a\n+b\n", "offline_calls": 0}),
        encoding="utf-8",
    )
    (run_dir / "inst_to").mkdir(parents=True)
    (run_dir / "inst_to" / "meta.json").write_text(
        json.dumps({"instance_id": "inst_to", "status": "done", "failure_category": "timeout", "model_patch": "", "offline_calls": 0}),
        encoding="utf-8",
    )
    (run_dir / "inst_off").mkdir(parents=True)
    (run_dir / "inst_off" / "meta.json").write_text(
        json.dumps({"instance_id": "inst_off", "status": "done", "model_patch": "diff", "offline_calls": 2}),
        encoding="utf-8",
    )

    records = [
        {"instance_id": "inst_ok", "repo": "sympy/sympy", "base_commit": "abc", "problem_statement": "ok"},
        {"instance_id": "inst_to", "repo": "sympy/sympy", "base_commit": "abc", "problem_statement": "to"},
        {"instance_id": "inst_off", "repo": "sympy/sympy", "base_commit": "abc", "problem_statement": "off"},
    ]
    ran: list[str] = []

    monkeypatch.setattr(runner, "apply_bench_env", lambda **kw: None)
    monkeypatch.setattr(runner, "RESULTS_DIR", results_dir)
    monkeypatch.setattr("src.bench.dataset.load_records", lambda: records)
    monkeypatch.setattr("src.bench.dataset.write_slice", lambda *a, **k: tmp_path / "slice.json")
    monkeypatch.setattr("src.bench.checkout.ensure_all", lambda recs: (len(recs), []))

    def fake_run_instance(record, path, **kwargs):
        ran.append(record["instance_id"])
        meta = {"instance_id": record["instance_id"], "status": "done", "model_patch": "", "offline_calls": 0, "model_log": [], "elapsed_s": 0.1}
        runner.save_checkpoint(path, meta)
        return meta

    monkeypatch.setattr(runner, "run_instance", fake_run_instance)

    runner.run_bench(run_id="s10", limit_instances=["inst_ok", "inst_to", "inst_off"], pre_filter=False, retry_failed=True)
    assert ran == ["inst_to", "inst_off"]


def test_run_bench_accepts_slice_file_json(monkeypatch, tmp_path):
    from src.bench import runner

    slice_file = tmp_path / "lite300-s10.json"
    slice_file.write_text(json.dumps(["sympy__sympy-18698"]), encoding="utf-8")
    records = [
        {"instance_id": "sympy__sympy-18698", "repo": "sympy/sympy", "base_commit": "abc", "problem_statement": "x"},
        {"instance_id": "other__repo-1", "repo": "other/repo", "base_commit": "abc", "problem_statement": "y"},
    ]
    ran: list[str] = []
    monkeypatch.setattr(runner, "apply_bench_env", lambda **kw: None)
    monkeypatch.setattr(runner, "RESULTS_DIR", tmp_path / "results")
    monkeypatch.setattr("src.bench.dataset.load_records", lambda: records)
    monkeypatch.setattr("src.bench.dataset.write_slice", lambda *a, **k: tmp_path / "s.json")
    monkeypatch.setattr("src.bench.checkout.ensure_all", lambda recs: (len(recs), []))
    monkeypatch.setattr(
        runner,
        "run_instance",
        lambda rec, path, **kw: ran.append(rec["instance_id"]) or {"instance_id": rec["instance_id"], "status": "done", "model_patch": "", "model_log": [], "elapsed_s": 0.1},
    )

    runner.run_bench(run_id="s10", slice_mode=str(slice_file), pre_filter=False)
    assert ran == ["sympy__sympy-18698"]


# ── 2. config.py & key_pools.py: ok_seen, cooldowns, _dead_models, reload ───

def test_live_completion_sets_ok_seen_and_dead_models_persist(monkeypatch, tmp_path):
    import src.config as cfg

    cfg.clear_dead_models()
    cfg.reset_provider_state()
    cfg.reset_call_events()
    cfg.clear_model_log()
    monkeypatch.setattr(cfg, "OFFLINE_MODE", False)
    monkeypatch.setattr(cfg, "LLM_CACHE_DIR", tmp_path / "cache")

    class FakeResp:
        class Choice:
            class Msg:
                content = "ok response"
            message = Msg()
        choices = [Choice()]

    monkeypatch.setattr(cfg.litellm, "completion", lambda **kw: FakeResp())
    cfg.set_attempt_deadline(10.0)
    out = cfg._call_chain(["groq/openai/gpt-oss-120b"], "planner", "hello")
    assert out == "ok response"
    assert getattr(cfg._events_tls, "ok_seen", False) is True
    assert cfg._attempt_deadline_hit() is False

    # _dead_models must NOT be cleared by reset_provider_state()
    cfg._dead_models.add("openai/isha-coder-7b-dpo")
    cfg.reset_provider_state()
    assert "openai/isha-coder-7b-dpo" in cfg._dead_models
    cfg.clear_dead_models()


def test_rate_cooldown_isolated_per_model_and_cleared_on_reset():
    import src.config as cfg

    cfg.reset_provider_state()
    cfg._note_rate_limit("gemini", 30.0, model="gemini/gemini-3.8-flash")
    assert cfg._cooldown_remaining("gemini", "gemini/gemini-3.8-flash") > 20.0
    assert cfg._cooldown_remaining("gemini", "gemini/gemini-3.5-flash-lite") == 0.0
    cfg.reset_provider_state()
    assert cfg._cooldown_remaining("gemini", "gemini/gemini-3.8-flash") == 0.0


def test_key_pools_reload_groq_and_openrouter(monkeypatch, tmp_path):
    import src.key_pools as kp

    env_file = tmp_path / ".env"
    env_file.write_text("GROQ_API_KEYS=gsk_new_1,gsk_new_2\nOPENROUTER_API_KEYS=or_new_1\n", encoding="utf-8")
    monkeypatch.setattr(kp, "ROOT", tmp_path)
    monkeypatch.setattr(kp, "_env_last_mtime", 0.0)
    orig_groq = list(kp._groq_key_pool)
    orig_or = list(kp._openrouter_key_pool)
    try:
        kp._check_and_reload_keys_from_env()
        assert kp._groq_key_pool == ["gsk_new_1", "gsk_new_2"]
        assert kp._openrouter_key_pool == ["or_new_1"]
    finally:
        kp._groq_key_pool[:] = orig_groq
        kp._openrouter_key_pool[:] = orig_or


# ── 3. localizer.py, dependency_graph.py, reranker.py ───────────────────────

def test_caller_scores_matches_camelcase_and_nested_methods(tmp_path):
    from src.tools.localizer import _caller_scores, parse_issue

    (tmp_path / "matrix.py").write_text("class Matrix:\n    def det(self):\n        return 1\n", encoding="utf-8")
    (tmp_path / "solver.py").write_text("from matrix import Matrix\n\ndef solve():\n    return Matrix().det()\n", encoding="utf-8")
    (tmp_path / "runner.py").write_text("from solver import solve\n\ndef entry():\n    return solve()\n", encoding="utf-8")

    seeds = parse_issue("Bug in `Matrix`")
    scores = _caller_scores(str(tmp_path), seeds)
    assert "solver.py" in scores

    seeds2 = parse_issue("Bug in `det`")
    scores2 = _caller_scores(str(tmp_path), seeds2)
    assert "solver.py" in scores2
    assert "runner.py" in scores2


def test_bm25_and_def_scores_match_identifiers_and_class_methods(tmp_path):
    from src.ingestion.parser import RepoParser
    from src.tools.localizer import _bm25_scores, _def_scores, parse_issue

    (tmp_path / "mod.py").write_text(
        "class Printer:\n"
        "    def _print_Indexed(self, expr):\n"
        "        return str(expr)\n",
        encoding="utf-8",
    )
    chunks = RepoParser().parse(str(tmp_path))
    bm25 = _bm25_scores({"_print_indexed", "printer"}, chunks)
    assert bm25.get("mod.py", 0.0) > 0.0

    seeds = parse_issue("AttributeError in `_print_Indexed` on Printer")
    defs = _def_scores(chunks, seeds)
    assert defs.get("mod.py", 0.0) == 1.0


def test_testing_dir_classified_as_test_and_src_pytest_as_source(tmp_path):
    from src.tools.dependency_graph import DependencyGraph
    from src.tools.localizer import _detect_file_kind
    from src.tools.reranker import _TEST_FILES_CACHE, find_test_files

    assert _detect_file_kind("testing/test_assert.py") == "test"
    assert _detect_file_kind("testing/acceptance_test.py") == "test"
    assert _detect_file_kind("src/_pytest/assertion/rewrite.py") == "source"

    (tmp_path / "src" / "_pytest").mkdir(parents=True)
    (tmp_path / "testing").mkdir()
    (tmp_path / "src" / "_pytest" / "runner.py").write_text("def runtest():\n    return 1\n", encoding="utf-8")
    (tmp_path / "testing" / "test_runner.py").write_text("from _pytest.runner import runtest\n\ndef test_r():\n    assert runtest() == 1\n", encoding="utf-8")

    _TEST_FILES_CACHE.clear()
    tests = find_test_files(str(tmp_path), ["src/_pytest/runner.py"], top_k=3)
    assert any(p == "testing/test_runner.py" for p, _ in tests)

    dg = DependencyGraph(str(tmp_path))
    impact = dg.analyze_impact(["src/_pytest/runner.py"])
    assert "src/_pytest/runner.py" not in impact.impacted_test_files
    assert "testing/test_runner.py" in impact.impacted_test_files


def test_parser_and_dep_graph_cache_reuses_and_invalidates_on_edit(tmp_path):
    from src.ingestion.parser import RepoParser
    from src.tools.dependency_graph import DependencyGraph, clear_dep_graph_cache

    (tmp_path / "a.py").write_text("def alpha():\n    return 1\n", encoding="utf-8")
    clear_dep_graph_cache()
    dg1 = DependencyGraph(str(tmp_path))
    dg2 = DependencyGraph(str(tmp_path))
    assert dg1.definitions is dg2.definitions

    # Modifying file content/size invalidates the fingerprint cache
    time.sleep(0.02)
    (tmp_path / "a.py").write_text("def alpha():\n    return 1\n\ndef beta():\n    return 2\n", encoding="utf-8")
    dg3 = DependencyGraph(str(tmp_path))
    assert any(s.name == "beta" for s in dg3.definitions)


# ── 4. candidates.py, nodes.py, verify.py, patch_engine.py ──────────────────

def test_generate_candidates_harvests_survivors_without_blocking_on_stalled_future(monkeypatch, tmp_path):
    import src.agents.candidates as cands
    from src.agents.state import AgentState

    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    state = AgentState(issue_text="fix x", repo_path=str(tmp_path))

    slow_release = threading.Event()

    def fake_build(index, name, temp, notes, use_seed, seed_patch, st, iid, pref, seed_model="", log=None):
        if index == 1:
            slow_release.wait(timeout=4.0)
            return cands.Candidate(index=1, strategy=name, temperature=temp)
        c = cands.Candidate(index=index, strategy=name, temperature=temp, patch="--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-x = 1\n+x = 2\n", apply_ok=True, gate_ok=True)
        c.model_log = [{"role": "coder", "model": "offline-brain", "position": "offline"}]
        return c

    monkeypatch.setenv("ISHA_CANDIDATE_TIMEOUT", "0.25")
    monkeypatch.setenv("ISHA_CANDIDATES_PARALLEL", "1")
    monkeypatch.setattr(cands, "_build_candidate", fake_build)

    from src.config import clear_model_log, get_model_log

    clear_model_log()
    t0 = time.monotonic()
    try:
        out = cands.generate_candidates(state, n=2, instance_id="t1")
        elapsed = time.monotonic() - t0
    finally:
        slow_release.set()

    assert elapsed < 1.5
    assert len(out) == 1
    assert out[0].index == 2
    # Propagated worker model_log into parent thread
    assert any(e.get("position") == "offline" for e in get_model_log())


def test_verify_test_command_disables_addopts_and_touched_includes_testing(tmp_path):
    from src.bench.verify import test_command, touched_targets

    cmd = test_command({"repo": "sympy/sympy"}, ["test_isha_repro.py"])
    assert '-o addopts=""' in cmd

    (tmp_path / "testing").mkdir()
    (tmp_path / "testing" / "test_foo.py").write_text("def test_x(): pass\n", encoding="utf-8")
    assert touched_targets({"repo": "pytest-dev/pytest"}, ["testing/test_foo.py"], str(tmp_path)) == ["testing/test_foo.py"]


def test_patch_engine_normalize_and_apply_body_fixes(tmp_path):
    from src.tools.patch_engine import _apply_body, _normalize

    # _normalize should pick the diff block over longer prose, and keep earlier --- a/ files before diff --git
    raw = (
        "```python\n" + ("# very long prose explanation\n" * 10) + "```\n"
        "```diff\n"
        "--- a/first.py\n+++ b/first.py\n@@ -1 +1 @@\n-a = 1\n+a = 2\n"
        "diff --git a/second.py b/second.py\n--- a/second.py\n+++ b/second.py\n@@ -1 +1 @@\n-b = 1\n+b = 2\n"
        "```"
    )
    norm = _normalize(raw)
    assert "--- a/first.py" in norm
    assert "diff --git a/second.py b/second.py" in norm

    # _apply_body must allow top-of-file insert (pos == 0) and reject unmatched replace without mutating lines
    lines = ["x = 1\n", "y = 2\n"]
    assert _apply_body(lines, ["+import os", " x = 1"], start=0) is True
    assert lines[0] == "import os\n"

    orig = ["a = 1\n", "b = 2\n"]
    snapshot = list(orig)
    ok = _apply_body(orig, ["+top = 0", "-does_not_exist", "+replacement"], start=0)
    assert ok is False
    assert orig == snapshot


def test_bench_mode_skips_local_baseline_gate_and_verify_zero_skips_repro(monkeypatch, tmp_path):
    import src.agents.nodes as nodes
    from src.agents.state import AgentState

    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")
    monkeypatch.setenv("ISHA_BENCH_MODE", "1")
    monkeypatch.setenv("ISHA_VERIFY", "0")
    monkeypatch.setenv("ISHA_BENCH_TEST_FEEDBACK", "0")
    monkeypatch.setenv("ISHA_LOCAL_BASELINE_GATE", "0")
    monkeypatch.setattr(nodes, "call_repro", lambda *a, **k: (_ for _ in ()).throw(AssertionError("should not call_repro")))
    st = AgentState(issue_text="bug", repo_path=str(tmp_path))
    out = nodes.regression_test_node(st)
    assert out.regression_test == ""
    assert out.repro_ok is None

    monkeypatch.setattr(nodes, "run_tests", lambda *a, **k: (_ for _ in ()).throw(AssertionError("should not run host pytest")))
    st2 = AgentState(issue_text="bug", repo_path=str(tmp_path), regression_test="def test_x(): assert False")
    out2 = nodes.baseline_red_gate_node(st2)
    assert out2.repro_ok is None


def test_config_404_marks_model_dead_and_skips_subsequent_calls(monkeypatch, tmp_path):
    import src.config as cfg

    cfg.clear_dead_models()
    cfg.reset_provider_state()
    cfg.reset_call_events()
    monkeypatch.setattr(cfg, "ISHA_MODE", "hybrid")
    monkeypatch.setattr(cfg, "OFFLINE_MODE", False)
    monkeypatch.setattr(cfg, "LLM_CACHE_DIR", tmp_path / "cache")

    calls: list[str] = []

    def fake_completion(**kw):
        calls.append(kw["model"])
        if kw["model"] == "openai/isha-coder-7b-dpo":
            raise RuntimeError("404 page not found")
        class Resp:
            class Choice:
                class Msg:
                    content = "ok"
                message = Msg()
            choices = [Choice()]
        return Resp()

    monkeypatch.setattr(cfg.litellm, "completion", fake_completion)
    try:
        out1 = cfg._call_chain(["openai/isha-coder-7b-dpo", "groq/qwen/qwen3.8-27b"], "coder", "p1")
        out2 = cfg._call_chain(["openai/isha-coder-7b-dpo", "groq/qwen/qwen3.8-27b"], "coder", "p2")
        assert out1 == "ok" and out2 == "ok"
        assert calls.count("openai/isha-coder-7b-dpo") == 1
        assert "openai/isha-coder-7b-dpo" in cfg._dead_models
    finally:
        cfg.clear_dead_models()
