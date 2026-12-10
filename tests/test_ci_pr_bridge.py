"""Tests for CI log, stack trace, and GitHub PR failure/comment integration (TDD)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from src.tools.ci_pr_bridge import (
    CIParseResult,
    PRFailureContext,
    fetch_pr_failure_context,
    normalize_ci_path,
    parse_ci_log,
    parse_pr_url,
    post_pr_comment,
    strip_ci_noise,
)
from src.tools.localizer import localize, parse_issue


SAMPLE_GH_ACTIONS_LOG = """\x1b[36;1m2026-12-10T11:00:01.1234567Z ##[group]Run pytest\x1b[0m
2026-12-10T11:00:02.0000000Z ============================= test session starts ==============================
2026-12-10T11:00:03.1111111Z collected 12 items
2026-12-10T11:00:04.2222222Z
2026-12-10T11:00:05.3333333Z _________________________________ test_subtract __________________________________
2026-12-10T11:00:05.4444444Z
2026-12-10T11:00:05.5555555Z     def test_subtract():
2026-12-10T11:00:05.6666666Z >       assert Calculator().subtract(5, 3) == 2
2026-12-10T11:00:05.7777777Z E       assert 8 == 2
2026-12-10T11:00:05.8888888Z
2026-12-10T11:00:05.9999999Z /home/runner/work/myproj/myproj/tests/test_calculator.py:14: AssertionError
2026-12-10T11:00:06.1000000Z Traceback (most recent call last):
2026-12-10T11:00:06.2000000Z   File "/home/runner/work/myproj/myproj/calculator.py", line 12, in subtract
2026-12-10T11:00:06.3000000Z     return a + b
2026-12-10T11:00:06.4000000Z AssertionError: expected 2
2026-12-10T11:00:06.5000000Z ##[error]Process completed with exit code 1.
2026-12-10T11:00:06.6000000Z FAILED test_calculator.py::TestSubtract::test_subtract - AssertionError: assert 8 == 2
"""


def test_strip_ci_noise_removes_ansi_timestamps_and_markers():
    cleaned = strip_ci_noise(SAMPLE_GH_ACTIONS_LOG)
    assert "\x1b[" not in cleaned
    assert "2026-12-10T11:00:" not in cleaned
    assert "##[group]" not in cleaned
    assert "##[error]" not in cleaned
    assert "FAILED test_calculator.py::TestSubtract::test_subtract" in cleaned


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("/home/runner/work/repo/repo/pkg/mod.py", "pkg/mod.py"),
        ("/testbed/sympy/core/expr.py", "sympy/core/expr.py"),
        (r"D:\a\myproj\myproj\src\app.py", "src/app.py"),
        ("./tests/test_calc.py", "tests/test_calc.py"),
    ],
)
def test_normalize_ci_path(raw: str, expected: str):
    assert normalize_ci_path(raw) == expected


def test_parse_ci_log_extracts_failing_tests_frames_and_errors():
    res = parse_ci_log(SAMPLE_GH_ACTIONS_LOG)
    assert isinstance(res, CIParseResult)
    assert "test_calculator.py::TestSubtract::test_subtract" in res.failing_tests
    assert any(path == "calculator.py" and line == 12 and fn == "subtract" for path, line, fn in res.frames)
    assert any("AssertionError" in err for err in res.errors)
    assert "calculator.py" in res.issue_text
    assert "FAILED" in res.issue_text


def test_localizer_parse_issue_extracts_ci_paths_and_failed_test_ids():
    parsed = parse_ci_log(SAMPLE_GH_ACTIONS_LOG)
    seeds = parse_issue(parsed.issue_text)
    assert "calculator.py" in seeds.strong_files
    assert "subtract" in seeds.symbols
    assert "AssertionError" in seeds.exceptions


def test_parse_ci_log_works_with_dummy_repo_localization():
    dummy_repo = str(Path(__file__).resolve().parent / "dummy_repo")
    parsed = parse_ci_log(SAMPLE_GH_ACTIONS_LOG, repo_path=dummy_repo)
    cands = localize(parsed.issue_text, dummy_repo, top_k=3)
    assert cands
    assert any(c.file.endswith("calculator.py") for c in cands)


def test_parse_pr_url_handles_valid_and_invalid_urls():
    assert parse_pr_url("https://github.com/Daseash/isha/pull/42") == ("Daseash", "isha", 42)
    assert parse_pr_url("https://github.com/Daseash/isha/issues/42") is None


def test_fetch_pr_failure_context_uses_gh_and_collects_failed_run_logs():
    pr_json = json.dumps({
        "title": "Fix division edge case",
        "body": "Handles zero cleanly",
        "headRefName": "fix/div",
        "baseRefName": "main",
        "files": [{"path": "calculator.py"}],
        "statusCheckRollup": [
            {
                "name": "pytest",
                "conclusion": "FAILURE",
                "detailsUrl": "https://github.com/Daseash/isha/actions/runs/998877/job/111",
            }
        ],
    })

    def fake_run(cmd, **kwargs):
        if cmd[:3] == ["gh", "pr", "view"]:
            return subprocess.CompletedProcess(cmd, 0, stdout=pr_json, stderr="")
        if cmd[:3] == ["gh", "run", "view"]:
            return subprocess.CompletedProcess(cmd, 0, stdout=SAMPLE_GH_ACTIONS_LOG, stderr="")
        raise AssertionError(f"Unexpected cmd: {cmd}")

    with patch("src.tools.ci_pr_bridge.shutil.which", return_value="gh"), \
         patch("src.tools.ci_pr_bridge.subprocess.run", side_effect=fake_run):
        ctx = fetch_pr_failure_context("https://github.com/Daseash/isha/pull/42")

    assert isinstance(ctx, PRFailureContext)
    assert ctx.repo_url == "https://github.com/Daseash/isha.git"
    assert ctx.head_branch == "fix/div"
    assert "calculator.py" in ctx.changed_files
    assert "test_calculator.py::TestSubtract::test_subtract" in ctx.ci_result.failing_tests
    assert "Fix division edge case" in ctx.issue_text
    assert "calculator.py" in ctx.issue_text


def test_post_pr_comment_invokes_gh_pr_comment():
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="https://github.com/Daseash/isha/pull/42#issuecomment-1", stderr="")

    with patch("src.tools.ci_pr_bridge.shutil.which", return_value="gh"), \
         patch("src.tools.ci_pr_bridge.subprocess.run", side_effect=fake_run):
        ok, url = post_pr_comment("https://github.com/Daseash/isha/pull/42", "Verified fix attached")

    assert ok is True
    assert "issuecomment-1" in url
    assert calls[0][:3] == ["gh", "pr", "comment"]


def test_cli_parser_supports_ci_log_pr_url_and_post_pr_comment():
    from src.cli import _parser

    args = _parser().parse_args([
        "fix", ".", "--ci-log", "ci.log",
        "--pr-url", "https://github.com/Daseash/isha/pull/7",
        "--post-pr-comment",
    ])
    assert args.ci_log == "ci.log"
    assert args.pr_url == "https://github.com/Daseash/isha/pull/7"
    assert args.post_pr_comment is True


def test_provider_fatal_short_circuits_missing_cred():
    from src.config import _provider_fatal, _retryable

    exc = RuntimeError("litellm.InternalServerError: OpenAIException - Missing cred")
    assert _provider_fatal(exc) is True
    assert _retryable(exc) is False


def test_specialist_head_tail_preserves_issue_and_diff_tail():
    from src.models.specialist_onnx import ISHASpecialistSuite

    class FakeTok:
        cls_token_id = 0
        sep_token_id = 2

        def encode(self, text, add_special_tokens=False):
            return [ord(c) for c in text]

    long_issue = "[ISSUE]: " + ("x" * 300) + "\n"
    long_diff = "[DIFF]:\n" + ("y" * 400) + "\nEND_TAIL"
    out = ISHASpecialistSuite._encode_issue_head_diff_tail(
        FakeTok(), long_issue + long_diff, max_len=512, issue_budget=160
    )
    ids = out["input_ids"][0].tolist()
    assert len(ids) == 512
    assert ids[0] == 0 and ids[-1] == 2
    decoded = "".join(chr(x) for x in ids[1:-1])
    assert decoded.startswith("[ISSUE]: ")
    assert decoded.endswith("END_TAIL")


def test_patch_engine_strips_nested_repo_prefix_in_sandbox(tmp_path):
    from src.tools.patch_engine import apply_patch

    (tmp_path / "calculator.py").write_text("def sub(a, b):\n    return a + b\n", encoding="utf-8")
    diff = (
        "--- a/tests/dummy_repo/calculator.py\n"
        "+++ b/tests/dummy_repo/calculator.py\n"
        "@@ -1,2 +1,2 @@\n"
        " def sub(a, b):\n"
        "-    return a + b\n"
        "+    return a - b\n"
    )
    ok, msg = apply_patch(str(tmp_path), diff)
    assert ok, msg
    assert "return a - b" in (tmp_path / "calculator.py").read_text(encoding="utf-8")



