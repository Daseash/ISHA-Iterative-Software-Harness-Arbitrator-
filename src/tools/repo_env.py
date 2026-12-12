"""
ISHA Repo Environment & Test Runner — Auto-detect test runners, test directories,
and per-commit virtual environments for arbitrary Python repositories.
"""

from __future__ import annotations

import configparser
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

_SAFE_ENV_KEYS = {
    "PATH",
    "SYSTEMROOT",
    "TEMP",
    "TMP",
    "HOME",
    "USERPROFILE",
    "APPDATA",
    "LOCALAPPDATA",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "COMSPEC",
    "PATHEXT",
    "VIRTUAL_ENV",
    "PYTHONPATH",
    "PYTHONHOME",
}


def _safe_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k in _SAFE_ENV_KEYS}
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def _venv_python(env_dir: Path) -> Path:
    if os.name == "nt":
        return env_dir / "Scripts" / "python.exe"
    return env_dir / "bin" / "python"


def _read_pyproject(repo: Path) -> dict[str, Any]:
    pyproject = repo / "pyproject.toml"
    if not pyproject.is_file():
        return {}
    try:
        return tomllib.loads(pyproject.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _read_ini(path: Path) -> configparser.ConfigParser:
    cfg = configparser.ConfigParser()
    if path.is_file():
        try:
            cfg.read(path, encoding="utf-8")
        except Exception:
            pass
    return cfg


def _first_testpath(value: Any) -> str | None:
    if isinstance(value, list) and value:
        first = str(value[0]).strip()
    elif isinstance(value, str) and value.strip():
        first = value.strip().split()[0]
    else:
        return None
    if not first:
        return None
    return first.rstrip("/\\")


def detect_test_dir(repo_path: str | Path) -> str:
    """Detect the repository's primary test directory.

    Checks ``pyproject.toml``, ``setup.cfg``, and ``pytest.ini`` for configured
    ``testpaths``, then probes ``tests/``, ``testing/``, and ``test/``.
    Defaults to ``"tests"``.
    """
    repo = Path(repo_path)

    pyproject = _read_pyproject(repo)
    pytest_opts = pyproject.get("tool", {}).get("pytest", {}).get("ini_options", {})
    if isinstance(pytest_opts, dict) and "testpaths" in pytest_opts:
        tp = _first_testpath(pytest_opts["testpaths"])
        if tp and (repo / tp).is_dir():
            return tp

    setup_cfg = _read_ini(repo / "setup.cfg")
    if setup_cfg.has_option("tool:pytest", "testpaths"):
        tp = _first_testpath(setup_cfg.get("tool:pytest", "testpaths"))
        if tp and (repo / tp).is_dir():
            return tp

    pytest_ini = _read_ini(repo / "pytest.ini")
    if pytest_ini.has_option("pytest", "testpaths"):
        tp = _first_testpath(pytest_ini.get("pytest", "testpaths"))
        if tp and (repo / tp).is_dir():
            return tp

    for candidate in ("tests", "testing", "test"):
        if (repo / candidate).is_dir():
            return candidate

    return "tests"


def detect_test_runner(repo_path: str | Path) -> dict[str, Any]:
    """Detect the test runner and command for ``repo_path``.

    Returns ``{"runner": "pytest"|"unittest"|"tox"|"django", "cmd": list[str], "test_dir": str}``.
    """
    repo = Path(repo_path)
    test_dir = detect_test_dir(repo)

    # 1. Django's tests/runtests.py or runtests.py
    if (repo / "tests" / "runtests.py").is_file():
        return {
            "runner": "django",
            "cmd": [sys.executable, "tests/runtests.py"],
            "test_dir": test_dir,
        }
    if (repo / "runtests.py").is_file():
        return {
            "runner": "django",
            "cmd": [sys.executable, "runtests.py"],
            "test_dir": test_dir,
        }

    # 2. pytest signals
    pyproject = _read_pyproject(repo)
    has_pytest_pyproject = bool(
        pyproject.get("tool", {}).get("pytest", {}).get("ini_options")
    )
    setup_cfg = _read_ini(repo / "setup.cfg")
    has_pytest_setup = setup_cfg.has_section("tool:pytest")

    if (
        (repo / "pytest.ini").is_file()
        or (repo / "conftest.py").is_file()
        or (repo / test_dir / "conftest.py").is_file()
        or has_pytest_pyproject
        or has_pytest_setup
    ):
        return {
            "runner": "pytest",
            "cmd": [sys.executable, "-m", "pytest", "-q", "--tb=short", "-p", "no:cacheprovider"],
            "test_dir": test_dir,
        }

    # 3. tox
    if (repo / "tox.ini").is_file():
        return {
            "runner": "tox",
            "cmd": [sys.executable, "-m", "tox"],
            "test_dir": test_dir,
        }

    # 4. unittest fallback
    cmd = [sys.executable, "-m", "unittest", "discover"]
    if (repo / test_dir).is_dir():
        cmd.extend(["-s", test_dir])
    return {
        "runner": "unittest",
        "cmd": cmd,
        "test_dir": test_dir,
    }


def _git_short_head(repo: Path) -> str:
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
    except Exception:
        pass
    return "nogit"


def ensure_repo_env(
    repo_path: str | Path, cache_root: str | Path | None = None
) -> Path:
    """Build or reuse a per-commit ``uv`` virtual environment for ``repo_path``.

    Gracefully falls back to ``Path(sys.executable)`` when offline
    (``ISHA_FORCE_OFFLINE=1``), when ``uv`` is unavailable, or if environment
    creation/dependency installation fails.
    """
    if os.environ.get("ISHA_FORCE_OFFLINE", "").strip() == "1":
        return Path(sys.executable)

    uv_bin = shutil.which("uv")
    if not uv_bin:
        return Path(sys.executable)

    repo = Path(repo_path).resolve()
    commit = _git_short_head(repo)
    base_cache = Path(cache_root) if cache_root else Path.home() / ".cache" / "isha" / "envs"
    env_dir = base_cache / f"{repo.name}-{commit}"
    py_bin = _venv_python(env_dir)
    sentinel = env_dir / ".isha_pytest_ok"

    if py_bin.is_file() and sentinel.is_file():
        return py_bin

    try:
        env_dir.parent.mkdir(parents=True, exist_ok=True)
        if not py_bin.is_file():
            proc = subprocess.run(
                [uv_bin, "venv", str(env_dir)],
                capture_output=True,
                text=True,
                timeout=120,
            )
            if proc.returncode != 0 or not py_bin.is_file():
                return Path(sys.executable)

        # Install dependencies if manifests exist
        req_files = sorted(repo.glob("requirements*.txt"))
        for req in req_files:
            subprocess.run(
                [uv_bin, "pip", "install", "--python", str(py_bin), "-r", str(req)],
                cwd=str(repo),
                capture_output=True,
                text=True,
                timeout=300,
            )

        if (repo / "pyproject.toml").is_file() or (repo / "setup.cfg").is_file():
            for target_spec in (".[test]", ".[tests]", ".[dev]", "."):
                inst = subprocess.run(
                    [uv_bin, "pip", "install", "--python", str(py_bin), "-e", target_spec],
                    cwd=str(repo),
                    capture_output=True,
                    text=True,
                    timeout=300,
                )
                if inst.returncode == 0:
                    break

        dep_groups = _read_pyproject(repo).get("dependency-groups", {})
        if isinstance(dep_groups, dict):
            group_deps = [
                d
                for g in ("tests", "test", "dev", "testing")
                if isinstance(dep_groups.get(g), list)
                for d in dep_groups[g]
                if isinstance(d, str) and d.strip()
            ]
            if group_deps:
                subprocess.run(
                    [uv_bin, "pip", "install", "--python", str(py_bin), *group_deps],
                    cwd=str(repo),
                    capture_output=True,
                    text=True,
                    timeout=300,
                )

        subprocess.run(
            [uv_bin, "pip", "install", "--python", str(py_bin), "pytest"],
            cwd=str(repo),
            capture_output=True,
            text=True,
            timeout=120,
        )
        chk = subprocess.run(
            [str(py_bin), "-m", "pytest", "--version"],
            cwd=str(repo),
            capture_output=True,
            text=True,
            timeout=30,
        )
        if chk.returncode == 0:
            sentinel.write_text("ok\n", encoding="utf-8")
            return py_bin
        return Path(sys.executable)
    except Exception:
        return Path(sys.executable)


def run_repo_tests(
    repo_path: str | Path,
    test_targets: list[str] | None = None,
    timeout: int = 120,
    use_venv: bool = True,
    targets: list[str] | None = None,
) -> dict[str, Any]:
    """Run tests for ``repo_path`` using the auto-detected runner.

    Returns ``{"passed": bool, "returncode": int, "stdout": str, "stderr": str, "output": str, "runner": str, "cmd": list[str]}``.
    """
    if test_targets is None and targets is not None:
        test_targets = targets
    repo = Path(repo_path)
    if not repo.is_dir():
        return {
            "passed": False,
            "returncode": 1,
            "stdout": "",
            "stderr": f"Missing repository directory: {repo}",
            "output": f"Missing repository directory: {repo}",
            "runner": "unknown",
            "cmd": [],
        }

    detected = detect_test_runner(repo)
    runner = detected["runner"]
    cmd = list(detected["cmd"])

    if use_venv:
        py_bin = ensure_repo_env(repo)
        if cmd and cmd[0] == sys.executable:
            cmd[0] = str(py_bin)

    if test_targets:
        if runner == "unittest" and "discover" in cmd:
            # Replace discover with explicit test targets
            idx = cmd.index("discover")
            cmd = cmd[:idx] + list(test_targets)
        else:
            cmd.extend(test_targets)

    try:
        proc = subprocess.run(
            cmd,
            cwd=str(repo),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=_safe_env(),
        )
        out_s = proc.stdout or ""
        err_s = proc.stderr or ""
        return {
            "passed": proc.returncode == 0,
            "returncode": proc.returncode,
            "stdout": out_s,
            "stderr": err_s,
            "output": (out_s + "\n" + err_s).strip(),
            "runner": runner,
            "cmd": cmd,
        }
    except subprocess.TimeoutExpired:
        msg = f"FAILED: tests timed out after {timeout}s"
        return {
            "passed": False,
            "returncode": 124,
            "stdout": "",
            "stderr": msg,
            "output": msg,
            "runner": runner,
            "cmd": cmd,
        }
    except Exception as exc:
        msg = f"FAILED: {exc}"
        return {
            "passed": False,
            "returncode": 1,
            "stdout": "",
            "stderr": msg,
            "output": msg,
            "runner": runner,
            "cmd": cmd,
        }
