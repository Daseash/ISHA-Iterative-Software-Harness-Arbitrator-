"""Unit tests for deterministic SEARCH/REPLACE edit-block conversion."""

from src.agents.prompts import _extract_diff
from src.tools.search_replace import has_search_replace, search_replace_to_unified_diff


def test_single_file_search_replace_to_unified_diff(tmp_path):
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "calc.py").write_text("def div(a, b):\n    return a / b\n", encoding="utf-8")

    llm_out = (
        "File: pkg/calc.py\n"
        "<<<<<<< SEARCH\n"
        "def div(a, b):\n"
        "    return a / b\n"
        "=======\n"
        "def div(a, b):\n"
        "    if b == 0:\n"
        "        return 0\n"
        "    return a / b\n"
        ">>>>>>> REPLACE\n"
    )
    assert has_search_replace(llm_out) is True
    diff = search_replace_to_unified_diff(llm_out, tmp_path)
    assert "diff --git a/pkg/calc.py b/pkg/calc.py" in diff
    assert "+    if b == 0:" in diff
    assert _extract_diff(llm_out, repo_path=str(tmp_path)) == diff.strip()


def test_multi_file_and_whitespace_tolerant_search_replace(tmp_path):
    (tmp_path / "a.py").write_text("x = 1  \ny = 2\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("def f():\n    return False\n", encoding="utf-8")

    llm_out = (
        "**a.py**\n"
        "<<<<<<< SEARCH\n"
        "x = 1\n"
        "=======\n"
        "x = 10\n"
        ">>>>>>> REPLACE\n\n"
        "`b.py`\n"
        "<<<<<<< SEARCH\n"
        "    return False\n"
        "=======\n"
        "    return True\n"
        ">>>>>>> REPLACE\n"
    )
    diff = search_replace_to_unified_diff(llm_out, tmp_path)
    assert "diff --git a/a.py b/a.py" in diff
    assert "diff --git a/b.py b/b.py" in diff
    assert "+x = 10" in diff
    assert "+    return True" in diff


def test_extract_diff_preserves_raw_unified_diff(tmp_path):
    raw = "```diff\ndiff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-x = 1\n+x = 2\n```"
    out = _extract_diff(raw, repo_path=str(tmp_path))
    assert out.startswith("diff --git a/a.py b/a.py")
    assert "+x = 2" in out


def test_multi_hunk_under_single_file_header_and_fences(tmp_path):
    pkg = tmp_path / "django" / "dispatch"
    pkg.mkdir(parents=True)
    (pkg / "dispatcher.py").write_text(
        "import threading\n\ndef send_robust():\n    return 1\n",
        encoding="utf-8",
    )
    llm_out = (
        "File: django/dispatch/dispatcher.py\n\n"
        "```python\n"
        "<<<<<<< SEARCH\n"
        "import threading\n"
        "=======\n"
        "import logging\n"
        "import threading\n"
        ">>>>>>> REPLACE\n"
        "```\n\n"
        "<<<<<<< SEARCH\n"
        "    return 1\n"
        "=======\n"
        "    return 2\n"
        ">>>>>>> REPLACE\n"
    )
    diff = search_replace_to_unified_diff(llm_out, tmp_path)
    assert "diff --git a/django/dispatch/dispatcher.py b/django/dispatch/dispatcher.py" in diff
    assert "+import logging" in diff
    assert "+    return 2" in diff


def test_line_number_prefix_recovery_and_hint_files_fallback(tmp_path):
    (tmp_path / "mod.py").write_text("def f(x):\n    return x + 1\n", encoding="utf-8")
    (tmp_path / "other.py").write_text("def g():\n    return 0\n", encoding="utf-8")
    llm_out = (
        "<<<<<<< SEARCH\n"
        "   1: def f(x):\n"
        "   2:     return x + 1\n"
        "=======\n"
        "   1: def f(x):\n"
        "   2:     return x + 2\n"
        ">>>>>>> REPLACE\n"
    )
    diff = search_replace_to_unified_diff(llm_out, tmp_path, hint_files=["other.py", "mod.py"])
    assert "diff --git a/mod.py b/mod.py" in diff
    assert "+    return x + 2" in diff
