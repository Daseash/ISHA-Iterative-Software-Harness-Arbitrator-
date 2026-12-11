"""Unit tests for src/tools/repo_env.py."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.tools.repo_env import (
    detect_test_dir,
    detect_test_runner,
    ensure_repo_env,
    run_repo_tests,
)


def test_detect_test_dir_layout(tmp_path: Path) -> None:
    assert detect_test_dir(tmp_path) == "tests"

    (tmp_path / "test").mkdir()
    assert detect_test_dir(tmp_path) == "test"

    (tmp_path / "testing").mkdir()
    assert detect_test_dir(tmp_path) == "testing"

    (tmp_path / "tests").mkdir()
    assert detect_test_dir(tmp_path) == "tests"


def test_detect_test_dir_from_pyproject_and_setup_cfg(tmp_path: Path) -> None:
    (tmp_path / "custom_tests").mkdir()
    (tmp_path / "pyproject.toml").write_text(
        '[tool.pytest.ini_options]\ntestpaths = ["custom_tests"]\n',
        encoding="utf-8",
    )
    assert detect_test_dir(tmp_path) == "custom_tests"

    (tmp_path / "pyproject.toml").unlink()
    (tmp_path / "cfg_tests").mkdir()
    (tmp_path / "setup.cfg").write_text(
        "[tool:pytest]\ntestpaths = cfg_tests\n",
        encoding="utf-8",
    )
    assert detect_test_dir(tmp_path) == "cfg_tests"


def test_detect_test_runner_django(tmp_path: Path) -> None:
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "runtests.py").write_text("# django", encoding="utf-8")
    info = detect_test_runner(tmp_path)
    assert info["runner"] == "django"
    assert info["cmd"] == [sys.executable, "tests/runtests.py"]
    assert info["test_dir"] == "tests"


def test_detect_test_runner_pytest(tmp_path: Path) -> None:
    (tmp_path / "tests").mkdir()
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    info = detect_test_runner(tmp_path)
    assert info["runner"] == "pytest"
    assert "-m" in info["cmd"] and "pytest" in info["cmd"]
    assert info["test_dir"] == "tests"


def test_detect_test_runner_tox(tmp_path: Path) -> None:
    (tmp_path / "tox.ini").write_text("[tox]\nenvlist = py311\n", encoding="utf-8")
    info = detect_test_runner(tmp_path)
    assert info["runner"] == "tox"
    assert info["cmd"] == [sys.executable, "-m", "tox"]


def test_detect_test_runner_unittest_fallback(tmp_path: Path) -> None:
    (tmp_path / "tests").mkdir()
    info = detect_test_runner(tmp_path)
    assert info["runner"] == "unittest"
    assert info["cmd"] == [sys.executable, "-m", "unittest", "discover", "-s", "tests"]


def test_ensure_repo_env_offline_fallback(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("ISHA_FORCE_OFFLINE", "1")
    assert ensure_repo_env(tmp_path, cache_root=tmp_path / "cache") == Path(sys.executable)


def test_ensure_repo_env_no_uv_fallback(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("ISHA_FORCE_OFFLINE", raising=False)
    with patch("src.tools.repo_env.shutil.which", return_value=None):
        assert ensure_repo_env(tmp_path, cache_root=tmp_path / "cache") == Path(sys.executable)


def test_ensure_repo_env_cache_hit(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("ISHA_FORCE_OFFLINE", raising=False)
    repo = tmp_path / "myrepo"
    repo.mkdir()
    cache = tmp_path / "cache"
    env_dir = cache / "myrepo-abc1234"
    py_bin = env_dir / ("Scripts" if os.name == "nt" else "bin") / (
        "python.exe" if os.name == "nt" else "python"
    )
    py_bin.parent.mkdir(parents=True)
    py_bin.write_text("", encoding="utf-8")
    (env_dir / ".isha_pytest_ok").write_text("ok\n", encoding="utf-8")

    with (
        patch("src.tools.repo_env.shutil.which", return_value="uv"),
        patch("src.tools.repo_env._git_short_head", return_value="abc1234"),
        patch("src.tools.repo_env.subprocess.run") as mock_run,
    ):
        result = ensure_repo_env(repo, cache_root=cache)
        assert result == py_bin
        mock_run.assert_not_called()


def test_run_repo_tests_missing_dir(tmp_path: Path) -> None:
    res = run_repo_tests(tmp_path / "does_not_exist", use_venv=False)
    assert res["passed"] is False
    assert res["returncode"] == 1
    assert res["runner"] == "unknown"


def test_run_repo_tests_dummy_repo(monkeypatch) -> None:
    monkeypatch.setenv("ISHA_FORCE_OFFLINE", "1")
    dummy_repo = Path(__file__).resolve().parent / "dummy_repo"
    res = run_repo_tests(
        dummy_repo, test_targets=["test_calculator.py"], timeout=60, use_venv=True
    )
    assert res["returncode"] in (0, 1, 5)
    assert res["runner"] in ("pytest", "unittest")
    assert isinstance(res["cmd"], list) and len(res["cmd"]) > 0


def test_realworld_resumable(tmp_path: Path, monkeypatch) -> None:
    import json
    from scripts import realworld

    cases_file = tmp_path / "cases.json"
    cases_file.write_text(
        json.dumps([{"name": "cached_case", "repo_path": str(tmp_path), "issue": "fix"}]),
        encoding="utf-8",
    )
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    (out_dir / "cached_case.json").write_text(
        json.dumps({"case": "cached_case", "resolved": True, "stages": {"patch_chars": 10}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(realworld, "ROOT", tmp_path)
    monkeypatch.setattr(
        realworld,
        "run_case",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("should not re-run cached case")),
    )
    monkeypatch.setattr(sys, "argv", ["realworld.py", "--cases", str(cases_file), "--out", "out"])
    assert realworld.main() == 0


def test_realworld_test_patch_non_leaking(tmp_path: Path, monkeypatch) -> None:
    import subprocess
    from scripts import realworld

    monkeypatch.setattr(realworld, "ROOT", tmp_path)
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.com"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "T"], cwd=repo, check=True, capture_output=True)
    (repo / "app.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    (repo / "test_app.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    (repo / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)

    test_patch = (
        "diff --git a/test_app.py b/test_app.py\n"
        "--- a/test_app.py\n"
        "+++ b/test_app.py\n"
        "@@ -1,2 +1,3 @@\n"
        "+from app import add\n"
        " def test_ok():\n"
        "-    assert True\n"
        "+    assert add(2, 3) == 5\n"
    )
    fix_patch = (
        "diff --git a/app.py b/app.py\n"
        "--- a/app.py\n"
        "+++ b/app.py\n"
        "@@ -1,2 +1,2 @@\n"
        " def add(a, b):\n"
        "-    return a - b\n"
        "+    return a + b\n"
    )

    seen_pristine = {}

    def fake_invoke(state, config=None):
        seen_pristine["test_app"] = (repo / "test_app.py").read_text(encoding="utf-8")
        return {
            "issue_text": state.issue_text,
            "repo_path": state.repo_path,
            "patch": fix_patch,
            "critic_verdict": "PASS",
            "critic_score": 1.0,
        }

    monkeypatch.setattr(realworld.compiled_graph, "invoke", fake_invoke)
    monkeypatch.setattr(realworld, "build_repo_context", lambda issue, r: "")
    monkeypatch.setattr(realworld, "_apply_patch", lambda r, p, case_name="": (
        subprocess.run(["git", "-C", r, "apply", "-"], input=p, text=True, check=True).returncode == 0,
        "",
    ))

    res = realworld.run_case(
        {
            "name": "tp_case",
            "repo_path": str(repo),
            "issue": "fix add",
            "must_fail": "test_app.py",
            "must_pass": "test_app.py",
            "test_patch": test_patch,
        },
        tmp_path / "work",
    )
    assert res.get("error") is None
    assert "assert True" in seen_pristine["test_app"]
    assert "add(2, 3)" not in seen_pristine["test_app"]
    assert res["stages"]["baseline"]["must_fail_passed"] is False
    assert res["stages"]["after"]["must_pass_passed"] is True
    assert res["resolved"] is True
    assert "assert True" in (repo / "test_app.py").read_text(encoding="utf-8")


def test_ensure_repo_env_installs_pytest(tmp_path, monkeypatch):
    from unittest.mock import patch
    import subprocess
    from src.tools import repo_env

    monkeypatch.delenv("ISHA_FORCE_OFFLINE", raising=False)
    repo = tmp_path / "sample_repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text('[project]\nname="sample"\n', encoding="utf-8")
    cache = tmp_path / "cache"
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        if len(cmd) >= 2 and cmd[1] == "venv":
            venv_dir = Path(cmd[2])
            py = repo_env._venv_python(venv_dir)
            py.parent.mkdir(parents=True, exist_ok=True)
            py.write_text("", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, stdout="pytest 8.0", stderr="")

    with patch("shutil.which", return_value="uv"), patch("subprocess.run", side_effect=fake_run):
        py_bin = repo_env.ensure_repo_env(repo, cache_root=cache)

    assert py_bin.name.startswith("python")
    assert (py_bin.parent.parent / ".isha_pytest_ok").is_file()
    assert any("pytest" in c for c in calls)
