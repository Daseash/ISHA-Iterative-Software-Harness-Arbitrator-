"""Unit tests for T1.1, T1.2, and T1.3 tournament verification, abstention split, and budgets."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from src.agents.nodes import _verify_candidates, candidate_node
from src.agents.state import AgentState


def _make_cand(index=1, patch_text="diff --git a/a.py b/a.py\n", gate_ok=True, score=0.7, worktree=None):
    cand = SimpleNamespace(
        index=index,
        patch=patch_text,
        valid=bool(patch_text and gate_ok),
        gate_ok=gate_ok,
        gate_errors=[],
        apply_ok=True,
        apply_message="",
        changed=["a.py"],
        added=1,
        removed=0,
        diff_size=1,
        rounds=1,
        worktree=worktree,
        strategy="minimal_diff",
        temperature=0.2,
        model="test-model",
        laya={"composite": score},
        laya_combined=score,
        repro={},
        regression_count=0,
        combined_score=score,
        rank_reason="test",
    )
    cand.as_dict = lambda: {"index": cand.index, "strategy": cand.strategy, "gate_ok": cand.gate_ok}
    return cand


def test_non_swebench_worktree_verification_records_repro(tmp_path):
    wt = tmp_path / "wt"
    wt.mkdir()
    cand = _make_cand(worktree=str(wt))
    state = AgentState(
        repo_path=str(tmp_path),
        issue_text="Fix bug in a.py",
        instance_id="custom-org__repo-123",
        regression_test="def test_repro():\n    assert True\n",
    )

    with (
        patch("src.bench.dataset.load_records", return_value=[]),
        patch("src.tools.repo_env.detect_test_dir", return_value="tests"),
        patch("src.tools.repo_env.run_repo_tests", return_value={"passed": True, "runner": "pytest", "output": "1 passed"}) as mock_run,
    ):
        _verify_candidates(state, [cand])

    assert cand.repro["available"] is True
    assert cand.repro["passed"] is True
    assert cand.repro["after_ok"] is True
    assert cand.repro["runner"] == "pytest"
    mock_run.assert_called_once()


def test_single_candidate_fallback_when_verify_disabled(monkeypatch, tmp_path):
    monkeypatch.setenv("ISHA_VERIFY", "0")
    monkeypatch.setenv("ISHA_CANDIDATES", "3")
    monkeypatch.setenv("ISHA_SINGLE_VERIFY", "0")

    state = AgentState(
        repo_path=str(tmp_path),
        issue_text="Fix bug in a.py",
        patch="diff --git a/a.py b/a.py\n+x = 1\n",
    )
    with patch("src.agents.candidates.generate_candidates") as mock_gen:
        out = candidate_node(state)

    mock_gen.assert_not_called()
    assert out.patch == state.patch


def test_bench_mode_abstention_split(monkeypatch, tmp_path):
    cand = _make_cand(index=1, patch_text="diff --git a/a.py b/a.py\n+x = 1\n", gate_ok=True, score=0.4)
    base_state = AgentState(
        repo_path=str(tmp_path),
        issue_text="Fix bug in a.py",
        instance_id="custom-org__repo-1",
        patch="diff --git a/a.py b/a.py\n+x = 1\n",
    )

    # Product mode (ISHA_BENCH_MODE=0): abstain when no survivors
    monkeypatch.setenv("ISHA_VERIFY", "1")
    monkeypatch.setenv("ISHA_CANDIDATES", "2")
    monkeypatch.setenv("ISHA_BENCH_MODE", "0")
    monkeypatch.setenv("ISHA_INSTANCE_BUDGET_S", "0")
    monkeypatch.setenv("ISHA_INSTANCE_MAX_CALLS", "0")

    with (
        patch("src.agents.candidates.generate_candidates", return_value=[cand]),
        patch("src.agents.candidates.rank_candidates", return_value=[cand]),
        patch("src.agents.candidates.is_survivor", return_value=False),
        patch("src.agents.candidates.cleanup_candidates"),
        patch("src.agents.nodes._verify_candidates"),
        patch("src.agents.nodes.call_coder", side_effect=RuntimeError("skip")),
        patch("src.review.calibration.load", return_value={}),
        patch("src.review.calibration.features_for", return_value={}),
        patch("src.review.calibration.combine", return_value={"score": 0.4, "mode": "test"}),
    ):
        prod_out = candidate_node(base_state.model_copy(deep=True))

    assert prod_out.patch == ""
    assert prod_out.escalation == "no confident fix"

    # Benchmark mode (ISHA_BENCH_MODE=1): keep best gated candidate with abstain_recommended=True
    monkeypatch.setenv("ISHA_BENCH_MODE", "1")
    with (
        patch("src.agents.candidates.generate_candidates", return_value=[cand]),
        patch("src.agents.candidates.rank_candidates", return_value=[cand]),
        patch("src.agents.candidates.is_survivor", return_value=False),
        patch("src.agents.candidates.cleanup_candidates"),
        patch("src.agents.nodes._verify_candidates"),
        patch("src.agents.nodes.call_coder", side_effect=RuntimeError("skip")),
        patch("src.review.calibration.load", return_value={}),
        patch("src.review.calibration.features_for", return_value={}),
        patch("src.review.calibration.combine", return_value={"score": 0.4, "mode": "test"}),
    ):
        bench_out = candidate_node(base_state.model_copy(deep=True))

    assert bench_out.patch == cand.patch
    assert bench_out.laya_scores.get("abstain_recommended") is True


def test_budget_exhaustion_skips_repair_and_preserves_best_gated(monkeypatch, tmp_path):
    cand = _make_cand(index=1, patch_text="diff --git a/a.py b/a.py\n+x = 1\n", gate_ok=True, score=0.4)
    state = AgentState(
        repo_path=str(tmp_path),
        issue_text="Fix bug in a.py",
        instance_id="custom-org__repo-2",
        patch="diff --git a/a.py b/a.py\n+x = 1\n",
    )

    monkeypatch.setenv("ISHA_VERIFY", "1")
    monkeypatch.setenv("ISHA_CANDIDATES", "2")
    monkeypatch.setenv("ISHA_BENCH_MODE", "0")
    monkeypatch.setenv("ISHA_INSTANCE_BUDGET_S", "0.001")
    monkeypatch.setenv("ISHA_PROVIDER_COOLDOWN_S", "5")

    with (
        patch("src.agents.candidates.generate_candidates", return_value=[cand]),
        patch("src.agents.candidates.rank_candidates", return_value=[cand]),
        patch("src.agents.candidates.is_survivor", return_value=False),
        patch("src.agents.candidates.cleanup_candidates"),
        patch("src.agents.nodes._verify_candidates"),
        patch("src.agents.nodes.call_coder") as mock_coder,
        patch("src.review.calibration.load", return_value={}),
        patch("src.review.calibration.features_for", return_value={}),
        patch("src.review.calibration.combine", return_value={"score": 0.4, "mode": "test"}),
    ):
        out = candidate_node(state)

    mock_coder.assert_not_called()
    assert out.patch == cand.patch
    assert out.laya_scores.get("abstain_recommended") is True
