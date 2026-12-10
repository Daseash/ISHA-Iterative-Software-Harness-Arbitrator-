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
