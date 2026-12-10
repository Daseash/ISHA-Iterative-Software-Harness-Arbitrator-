"""TDD tests for non-Django localization, baseline gate, and PR formatter fixes."""

from __future__ import annotations

import json
from unittest.mock import patch

from src.agents.nodes import baseline_red_gate_node
from src.agents.state import AgentState
from src.review.pr_formatter import format_draft_pr
from src.tools.localizer import _llm_localize, _seed_score, parse_issue


def test_seed_score_does_not_flood_all_init_py():
    seeds = parse_issue("AttributeError when calling np.array or sklearn.utils")
    assert _seed_score("sklearn/__check_build/__init__.py", seeds) < 0.7
    assert _seed_score("sympy/plotting/__init__.py", seeds) < 0.7
    # Exact path match still gets 0.7
    assert _seed_score("sklearn/utils/__init__.py", seeds) == 0.7


def test_llm_localize_includes_source_files_past_alphabetical_500(tmp_path):
    # Create 550 test files starting with 'a_' so alphabetical [:500] hides 'sympy/solvers/ode.py'
    chunks = [
        {"file_path": f"tests/a_test_{i:04d}.py", "name": f"t_{i}", "code": "def t(): pass"}
        for i in range(550)
    ]
    chunks.append({"file_path": "sympy/solvers/ode.py", "name": "dsolve", "code": "def dsolve(): pass"})

    captured_prompts: list[str] = []

    def fake_planner(prompt: str, temperature: float = 0.0) -> str:
        captured_prompts.append(prompt)
        return json.dumps(["sympy/solvers/ode.py"])

    with patch("src.config.OFFLINE_MODE", False), \
         patch("src.config.call_planner", side_effect=fake_planner):
        scores = _llm_localize("dsolve fails on ode", str(tmp_path), chunks)

    assert captured_prompts
    assert "sympy/solvers/ode.py" in captured_prompts[0]
    assert scores.get("sympy/solvers/ode.py") == 1.0


def test_baseline_red_gate_clears_collection_error_repro(tmp_path):
    (tmp_path / "app.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    state = AgentState(
        issue_text="add fails",
        repo_path=str(tmp_path),
        regression_test="from calculator import Calculator\n\ndef test_sub():\n    assert Calculator().subtract(2, 1) == 1\n",
    )

    with patch("src.agents.nodes.make_sandbox", return_value=str(tmp_path)), \
         patch("src.agents.nodes.cleanup_sandbox"), \
         patch("src.agents.nodes.run_tests", return_value="ERROR collecting tests/test_isha_generated_repro.py\nModuleNotFoundError: No module named 'calculator'\n1 error in 0.12s"):
        out = baseline_red_gate_node(state)

    assert out.repro_ok is False
    assert out.repro_valid is False
    # sandbox_node must NOT write/execute an invalid repro test
    from src.agents.nodes import sandbox_node

    out.patch = "--- a/app.py\n+++ b/app.py\n@@ -1,2 +1,2 @@\n def add(a, b):\n-    return a + b\n+    return a + b\n"
    with patch("src.agents.nodes._bench_mode", return_value=False), \
         patch("src.agents.nodes.make_sandbox", return_value=str(tmp_path)), \
         patch("src.agents.nodes.cleanup_sandbox"), \
         patch("src.agents.nodes.apply_patch", return_value=(True, "ok")), \
         patch("src.bench.gates.compile_gate") as mock_gate, \
         patch("src.agents.nodes.run_tests", return_value="1 passed in 0.05s") as mock_rt:
        mock_gate.return_value = type("G", (), {"ok": True, "errors": []})()
        sandbox_node(out)
        assert mock_rt.call_args.kwargs.get("test_file") is None


def test_pr_formatter_warns_when_patch_has_no_hunks_or_apply_failed():
    state = AgentState(
        issue_text="Unused submodule import left",
        repo_path=".",
        patch="if alias.asname is None:\n    name = alias.name.split('.')[0]\n",
        test_output="FAILED: patch could not be applied — No hunks applied",
        planner_confidence=0.85,
    )
    doc = format_draft_pr(state, candidate={"patch": state.patch, "combined_score": 0.85})
    assert "No confident fix produced." in doc
    assert "Automated Candidate Fix" not in doc


def test_critic_node_rejects_coder_error_patch(monkeypatch):
    import src.review.laya_judge as lj
    from src.review.critic import critic_node

    class FakeJudge:
        def check_dangers(self, patch):
            return {"flagged": False, "secrets_or_danger": 0.0, "logic_drift": 0.0}

        def score_patch(self, *args, **kwargs):
            return {"composite": 0.76}

    monkeypatch.setattr(lj, "get_judge", lambda: FakeJudge())
    state = AgentState(
        issue_text="fix bug",
        repo_path=".",
        patch="[CODER ERROR] offline coder exhausted candidate edits",
    )
    out = critic_node(state)
    assert out.critic_verdict == "rejected"
    assert out.critic_score == 0.0


def test_arbitration_prefers_real_diff_over_coder_error(monkeypatch):
    from src.review import arbitration as arb

    class FakeJudge:
        def check_dangers(self, patch):
            return {"flagged": False, "secrets_or_danger": 0.0, "logic_drift": 0.0}

        def score_patch(self, *args, **kwargs):
            return {"composite": 0.75}

    monkeypatch.setattr(arb, "get_judge", lambda: FakeJudge())
    rows = [
        {
            "strategy": "minimal_diff",
            "patch": "[CODER ERROR] offline coder exhausted candidate edits",
            "test_output": "PASSED",
            "critic_score": 0.76,
            "retry_count": 0,
        },
        {
            "strategy": "call_site_aware",
            "patch": "--- a/app.py\n+++ b/app.py\n@@ -1,1 +1,1 @@\n-x = 1\n+x = 2\n",
            "test_output": "PASSED",
            "critic_score": 0.65,
            "retry_count": 0,
        },
    ]
    winner = arb.arbitration_node(rows)
    assert winner["strategy"] == "call_site_aware"


def test_git_diff_preserves_crlf_line_endings(tmp_path):
    import subprocess
    from src.bench.runner import _git_diff

    f = tmp_path / "sample.py"
    f.write_bytes(b"a = 1\r\nb = 2\r\n")
    subprocess.run(["git", "init", "-q"], cwd=str(tmp_path), check=True)
    subprocess.run(["git", "config", "core.autocrlf", "false"], cwd=str(tmp_path), check=True)
    subprocess.run(["git", "config", "user.email", "t@e.com"], cwd=str(tmp_path), check=True)
    subprocess.run(["git", "config", "user.name", "T"], cwd=str(tmp_path), check=True)
    subprocess.run(["git", "add", "sample.py"], cwd=str(tmp_path), check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=str(tmp_path), check=True)
    f.write_bytes(b"a = 1\r\nb = 3\r\n")

    diff = _git_diff(str(tmp_path))
    assert "-b = 2\r\n" in diff
    assert "+b = 3\r\n" in diff


def test_canonical_patch_regenerates_after_git_apply_3way(tmp_path):
    import shutil
    import subprocess
    from src.bench.runner import canonical_patch

    repo = tmp_path / "repo"
    repo.mkdir()
    target = repo / "mod.py"
    # CRLF + offset hunk matches the realworld markdown failure: git apply --3way stages `M  mod.py` into index.
    body = "".join(f"x_{i} = {i}\r\n" for i in range(1, 25))
    body += "def f():\r\n    a = 1\r\n    b = 2\r\n    c = 3\r\n    return a + b + c\r\n"
    target.write_bytes(body.encode("utf-8"))
    subprocess.run(["git", "init", "-q"], cwd=str(repo), check=True)
    subprocess.run(["git", "config", "core.autocrlf", "false"], cwd=str(repo), check=True)
    subprocess.run(["git", "config", "user.email", "t@e.com"], cwd=str(repo), check=True)
    subprocess.run(["git", "config", "user.name", "T"], cwd=str(repo), check=True)
    subprocess.run(["git", "add", "mod.py"], cwd=str(repo), check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=str(repo), check=True)

    # LF patch with wrong hunk offset + context against CRLF repo -> `--3way` stages into index.
    raw = (
        "--- a/mod.py\n"
        "+++ b/mod.py\n"
        "@@ -20,3 +20,3 @@\n"
        "     a = 1\n"
        "-    b = 2\n"
        "+    b = 20\n"
        "     c = 3\n"
    )
    fresh = tmp_path / "fresh"
    shutil.copytree(repo, fresh)
    regen, info = canonical_patch(str(repo), raw, "t_3way")
    assert info["applied"] is True
    assert info["regenerated"] is True
    assert "@@ -24,6 +24,6 @@" in regen
    p = tmp_path / "out.patch"
    p.write_bytes(regen.encode("utf-8"))
    gp = subprocess.run(["git", "-C", str(fresh), "apply", str(p)], capture_output=True)
    assert gp.returncode == 0, gp.stderr


def test_compile_gate_rejects_diff_without_changed_files(tmp_path):
    from src.bench.gates import compile_gate

    res = compile_gate(str(tmp_path), "just some prose, not a unified diff\n")
    assert res.ok is False
    assert any("no diff" in e.lower() or "changed files" in e.lower() for e in res.errors)


def test_api_metrics_and_adaptive_pace_delay():
    import src.config as cfg
    from src.bench.runner import _compute_pace_delay

    cfg.reset_api_metrics()
    cfg._record_api_event("groq", "ok", 1.2)
    cfg._record_api_event("gemini", "rate_limit", 0.4)
    snap = cfg.get_api_metrics()
    assert snap["requests"] == 2
    assert snap["ok"] == 1
    assert snap["rate_limits"] == 1
    assert snap["avg_latency_s"] > 0.0

    # Healthy instance -> minimal base pause; rate-limited / offline instance -> adaptive cooldown
    assert _compute_pace_delay({"offline_calls": 0}, {"rate_limits": 0, "timeouts": 0}, base_s=0.0) == 0.0
    assert _compute_pace_delay({"offline_calls": 1}, {"rate_limits": 2, "timeouts": 0}, base_s=2.0) >= 8.0



