"""Unit tests for repo test injection and new-file test_patch normalization."""
from __future__ import annotations

import subprocess

from scripts.realworld import _apply_test_patch, _normalize_test_patch
from src.agents.prompts import _relevant_test_context


def test_relevant_test_context_extracts_matching_test_and_respects_budget(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "resolvers.py").write_text("class ResolverMatch:\n    pass\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_resolvers.py").write_text(
        "def test_other():\n    assert 1 == 1\n\n"
        "def test_resolver_match_repr():\n"
        "    assert 'ResolverMatch' in 'ResolverMatch(func=x)'\n",
        encoding="utf-8",
    )

    out = _relevant_test_context(
        str(tmp_path),
        [{"file": "pkg/resolvers.py", "symbol": "ResolverMatch"}],
        "ResolverMatch repr with functools.partial",
        max_chars=400,
    )
    assert "test_resolvers.py" in out
    assert "test_resolver_match_repr" in out
    assert len(out) <= 450


def test_normalize_test_patch_rewrites_new_file_and_keeps_existing(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "existing.py").write_text("x = 1\n", encoding="utf-8")

    new_patch = (
        "diff --git a/tests/new_reg.py b/tests/new_reg.py\n"
        "--- a/tests/new_reg.py\n"
        "+++ b/tests/new_reg.py\n"
        "@@ -0,0 +1,2 @@\n"
        "+def test_new():\n"
        "+    assert True\n"
    )
    norm_new = _normalize_test_patch(str(tmp_path), new_patch)
    assert "new file mode 100644\n--- /dev/null" in norm_new

    existing_patch = (
        "diff --git a/tests/existing.py b/tests/existing.py\n"
        "--- a/tests/existing.py\n"
        "+++ b/tests/existing.py\n"
        "@@ -1 +1 @@\n"
        "-x = 1\n"
        "+x = 2\n"
    )
    assert _normalize_test_patch(str(tmp_path), existing_patch) == existing_patch


def test_apply_test_patch_succeeds_on_new_file_header(tmp_path):
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    (tmp_path / "README.md").write_text("hi\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-m", "init"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
    )

    patch = (
        "diff --git a/tests/functional/reg_11945.py b/tests/functional/reg_11945.py\n"
        "--- a/tests/functional/reg_11945.py\n"
        "+++ b/tests/functional/reg_11945.py\n"
        "@@ -0,0 +1,2 @@\n"
        "+def test_reg():\n"
        "+    assert 1 == 1\n"
    )
    ok, msg = _apply_test_patch(str(tmp_path), patch)
    assert ok is True, msg
    assert (tmp_path / "tests" / "functional" / "reg_11945.py").is_file()
