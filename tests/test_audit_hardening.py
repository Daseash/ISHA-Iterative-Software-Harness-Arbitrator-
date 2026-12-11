"""Regression tests for the 2026-12-11 audit fixes."""

from unittest.mock import patch

from langgraph.checkpoint.memory import MemorySaver
from starlette.testclient import TestClient

from src import cli, main as main_mod, mcp_server, server
from src.agents.graph import get_checkpointer
from src.agents.state import AgentState


def test_checkpointer_defaults_to_memory_when_env_unset(monkeypatch):
    monkeypatch.delenv("ISHA_CHECKPOINTS_DB", raising=False)
    assert isinstance(get_checkpointer(), MemorySaver)


def test_mcp_localize_returns_real_file_path_not_repr(tmp_path):
    target = tmp_path / "billing.py"
    target.write_text("def compute_tax(amount):\n    return amount * 0.1\n", encoding="utf-8")
    res = mcp_server.isha_localize(str(tmp_path), "bug in compute_tax in billing.py", top_k=3)
    assert res["ranked_files"], "expected at least one ranked candidate"
    first = res["ranked_files"][0]
    assert "Candidate(" not in first["file_path"]
    assert first["file_path"].endswith("billing.py")


def test_mcp_verify_patch_cleans_sandbox_and_uses_verdict(tmp_path):
    f = tmp_path / "mod.py"
    f.write_text("def ok():\n    return 1\n", encoding="utf-8")
    t = tmp_path / "test_error_case.py"
    t.write_text("from mod import ok\n\ndef test_error_handling():\n    assert ok() == 2\n", encoding="utf-8")
    patch_diff = (
        "diff --git a/mod.py b/mod.py\n"
        "--- a/mod.py\n"
        "+++ b/mod.py\n"
        "@@ -1,2 +1,2 @@\n"
        " def ok():\n"
        "-    return 1\n"
        "+    return 2\n"
    )
    created = []
    from src.tools import sandbox as sbx_mod

    orig_make = sbx_mod.make_sandbox

    def track_make(*args, **kwargs):
        p = orig_make(*args, **kwargs)
        created.append(p)
        return p

    with (
        patch("src.tools.sandbox.make_sandbox", side_effect=track_make),
        patch("src.tools.docker_sandbox.docker_available", return_value=False),
    ):
        res = mcp_server.isha_verify_patch(str(tmp_path), patch_diff, test_file="test_error_case.py")

    assert res["applied"] is True
    assert res["gate_ok"] is True
    assert res["passed"] is True
    assert created and not (tmp_path.parent / created[0]).exists()


def test_server_api_fix_does_not_fabricate_score_or_misread_mixed_output(monkeypatch):
    monkeypatch.delenv("ISHA_API_TOKEN", raising=False)
    monkeypatch.setenv("ISHA_API_DEBUG", "1")
    client = TestClient(server.app, raise_server_exceptions=False)

    def fake_invoke(state, config=None):
        return AgentState(
            issue_text=state.issue_text,
            repo_path=state.repo_path,
            patch="diff --git a/a.py b/a.py\n",
            test_output="1 PASSED, 2 failed in 0.1s",
            local_sandbox_status="failed",
            critic_verdict="flagged",
            critic_score=0.0,
        )

    with (
        patch("src.agents.context.build_repo_context", return_value=""),
        patch("src.agents.graph.compiled_graph.invoke", side_effect=fake_invoke),
    ):
        res = client.post("/api/fix", json={"issue": "bug", "repo": "."})

    assert res.status_code == 200
    body = res.json()
    assert body["score"] == 0.0
    assert body["solved"] is False


def test_cli_routes_setup_init_and_parses_fix_candidates_and_no_improve():
    assert "setup" in main_mod._CLI_COMMANDS
    assert "init" in main_mod._CLI_COMMANDS
    parsed = cli._parser().parse_args(["fix", ".", "--issue", "x", "--candidates", "3", "--no-improve"])
    assert parsed.candidates == 3
    assert parsed.no_improve is True
