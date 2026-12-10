"""CI log, stack trace, and GitHub PR failure/comment bridge for ISHA."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_GHA_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z\s*", re.M)
_GHA_CMD_RE = re.compile(r"^##\[(?:group|endgroup|error|warning|notice|command)\]\s*", re.M)

_CI_PREFIX_RES = (
    re.compile(r"^(?:/home/runner/work/[^/]+/[^/]+/|[A-Za-z]:[/\\]a[/\\][^/\\]+[/\\][^/\\]+[/\\])"),
    re.compile(r"^(?:/github/workspace/|/testbed/|/workspace/|/app/)"),
)

_FAILED_TEST_RE = re.compile(r"^(?:FAILED|ERROR)\s+([^\s]+(?:::[^\s]+)*)", re.M)
_TRACE_FRAME_RE = re.compile(
    r'File ["\']([^"\']+)["\'], line (\d+)(?:, in ([A-Za-z_][\w.]*))?'
)
_PYTEST_LOC_RE = re.compile(r"^([^\s:]+\.py):(\d+):\s*([A-Z]\w*(?:Error|Exception|Warning)?.*)$", re.M)
_ERROR_LINE_RE = re.compile(
    r"^(?:E\s+.+|[A-Z][A-Za-z0-9_]*(?:Error|Exception|Fault|Failure|Warning):.*)$",
    re.M,
)
_PR_URL_RE = re.compile(r"^https?://github\.com/([^/]+)/([^/]+)/pull/(\d+)(?:/.*)?$")
_RUN_ID_RE = re.compile(r"/actions/runs/(\d+)")


@dataclass
class CIParseResult:
    """Structured failure signals extracted from a raw CI log or stack trace."""

    cleaned_log: str
    failing_tests: list[str] = field(default_factory=list)
    frames: list[tuple[str, int, str]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    issue_text: str = ""


@dataclass
class PRFailureContext:
    """Combined GitHub PR metadata and parsed CI failure context."""

    pr_url: str
    repo_url: str
    title: str
    body: str
    head_branch: str
    base_branch: str
    changed_files: list[str] = field(default_factory=list)
    ci_log: str = ""
    ci_result: CIParseResult = field(default_factory=lambda: CIParseResult(cleaned_log=""))
    issue_text: str = ""


def strip_ci_noise(text: str) -> str:
    """Remove ANSI escape codes, GitHub Actions timestamps, and workflow markers."""
    cleaned = _ANSI_RE.sub("", text or "")
    cleaned = _GHA_TS_RE.sub("", cleaned)
    cleaned = _GHA_CMD_RE.sub("", cleaned)
    return cleaned


def normalize_ci_path(raw_path: str, repo_path: str = "") -> str:
    """Normalize CI runner or container paths into a repo-relative POSIX path."""
    norm = (raw_path or "").strip().replace("\\", "/")
    for rx in _CI_PREFIX_RES:
        norm = rx.sub("", norm)
    norm = norm.lstrip("./")

    if repo_path:
        root = Path(repo_path).resolve()
        parts = [p for p in norm.split("/") if p]
        for idx in range(len(parts)):
            candidate = "/".join(parts[idx:])
            if (root / candidate).exists():
                return candidate
    return norm


def _dedupe_append(items: list, value) -> None:
    if value and value not in items:
        items.append(value)


def parse_ci_log(raw_log: str, repo_path: str = "") -> CIParseResult:
    """Extract failing test IDs, normalized traceback frames, and errors from CI output."""
    cleaned = strip_ci_noise(raw_log)
    failing_tests: list[str] = []
    frames: list[tuple[str, int, str]] = []
    errors: list[str] = []

    for m in _FAILED_TEST_RE.finditer(cleaned):
        _dedupe_append(failing_tests, normalize_ci_path(m.group(1), repo_path))

    for m in _TRACE_FRAME_RE.finditer(cleaned):
        rel = normalize_ci_path(m.group(1), repo_path)
        _dedupe_append(frames, (rel, int(m.group(2)), m.group(3) or ""))

    for m in _PYTEST_LOC_RE.finditer(cleaned):
        rel = normalize_ci_path(m.group(1), repo_path)
        _dedupe_append(frames, (rel, int(m.group(2)), ""))
        _dedupe_append(errors, m.group(3).strip())

    for m in _ERROR_LINE_RE.finditer(cleaned):
        line = m.group(0).strip()
        if line.startswith("E "):
            line = line[2:].strip()
        _dedupe_append(errors, line)

    sections: list[str] = []
    if failing_tests:
        sections.append("Failing tests:\n" + "\n".join(f"- FAILED {t}" for t in failing_tests[:12]))
    if frames:
        frame_lines = [
            f'- File "{p}", line {ln}' + (f", in {fn}" if fn else "")
            for p, ln, fn in frames[-10:]
        ]
        sections.append("Traceback locations:\n" + "\n".join(frame_lines))
    if errors:
        sections.append("Errors:\n" + "\n".join(f"- {e}" for e in errors[:10]))

    if not sections:
        tail = "\n".join(cleaned.splitlines()[-40:]).strip()
        sections.append(tail)

    return CIParseResult(
        cleaned_log=cleaned,
        failing_tests=failing_tests,
        frames=frames,
        errors=errors,
        issue_text="\n\n".join(s for s in sections if s),
    )


def parse_pr_url(url: str) -> tuple[str, str, int] | None:
    """Parse ``https://github.com/<owner>/<repo>/pull/<number>``."""
    m = _PR_URL_RE.match((url or "").strip())
    if not m:
        return None
    return m.group(1), m.group(2), int(m.group(3))


def _gh_api_json(api_url: str) -> dict | list:
    headers = {"User-Agent": "ISHA-CI-Bridge", "Accept": "application/vnd.github+json"}
    token = os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(api_url, headers=headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_pr_failure_context(pr_url: str, max_log_chars: int = 8000) -> PRFailureContext:
    """Fetch PR metadata, changed files, and failing GitHub Actions logs for a PR."""
    parsed = parse_pr_url(pr_url)
    if not parsed:
        raise ValueError(f"Invalid GitHub PR URL: {pr_url}")
    owner, repo, num = parsed
    repo_url = f"https://github.com/{owner}/{repo}.git"

    title = ""
    body = ""
    head_branch = ""
    base_branch = ""
    changed_files: list[str] = []
    run_ids: list[str] = []

    if shutil.which("gh"):
        proc = subprocess.run(
            [
                "gh", "pr", "view", pr_url, "--json",
                "title,body,headRefName,baseRefName,files,statusCheckRollup",
            ],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            data = json.loads(proc.stdout)
            title = data.get("title", "") or ""
            body = data.get("body", "") or ""
            head_branch = data.get("headRefName", "") or ""
            base_branch = data.get("baseRefName", "") or ""
            changed_files = [
                f.get("path", "") for f in (data.get("files") or []) if f.get("path")
            ]
            for check in data.get("statusCheckRollup") or []:
                conclusion = str(check.get("conclusion") or "").upper()
                if conclusion in {"FAILURE", "TIMED_OUT", "ERROR", "STARTUP_FAILURE"}:
                    m = _RUN_ID_RE.search(str(check.get("detailsUrl") or ""))
                    if m:
                        _dedupe_append(run_ids, m.group(1))
    else:
        data = _gh_api_json(f"https://api.github.com/repos/{owner}/{repo}/pulls/{num}")
        if isinstance(data, dict):
            title = data.get("title", "") or ""
            body = data.get("body", "") or ""
            head_branch = (data.get("head") or {}).get("ref", "")
            base_branch = (data.get("base") or {}).get("ref", "")
        files_data = _gh_api_json(f"https://api.github.com/repos/{owner}/{repo}/pulls/{num}/files")
        if isinstance(files_data, list):
            changed_files = [f.get("filename", "") for f in files_data if f.get("filename")]

    log_chunks: list[str] = []
    if shutil.which("gh"):
        for run_id in run_ids[:2]:
            rproc = subprocess.run(
                ["gh", "run", "view", run_id, "--repo", f"{owner}/{repo}", "--log-failed"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=45,
            )
            if rproc.returncode == 0 and rproc.stdout.strip():
                log_chunks.append(rproc.stdout[-max_log_chars:])

    ci_log = "\n".join(log_chunks)
    ci_res = parse_ci_log(ci_log) if ci_log else CIParseResult(cleaned_log="")

    parts = [f"PR #{num}: {title}".strip()]
    if body.strip():
        parts.append(body.strip()[:1500])
    if changed_files:
        parts.append("Changed files in PR:\n" + "\n".join(f"- {p}" for p in changed_files[:20]))
    if ci_res.issue_text:
        parts.append(ci_res.issue_text)

    return PRFailureContext(
        pr_url=pr_url,
        repo_url=repo_url,
        title=title,
        body=body,
        head_branch=head_branch,
        base_branch=base_branch,
        changed_files=changed_files,
        ci_log=ci_log,
        ci_result=ci_res,
        issue_text="\n\n".join(parts),
    )


def post_pr_comment(pr_url: str, body: str) -> tuple[bool, str]:
    """Post a root-cause/fix comment to an existing GitHub Pull Request."""
    parsed = parse_pr_url(pr_url)
    if not parsed:
        return False, f"Invalid GitHub PR URL: {pr_url}"
    owner, repo, num = parsed

    if shutil.which("gh"):
        proc = subprocess.run(
            ["gh", "pr", "comment", pr_url, "--body", body],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
        )
        if proc.returncode == 0:
            return True, (proc.stdout or "").strip() or pr_url
        err = (proc.stderr or proc.stdout or "").strip()
    else:
        err = "gh CLI not installed"

    token = os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN")
    if not token:
        return False, f"Failed to post PR comment ({err})"

    req = urllib.request.Request(
        f"https://api.github.com/repos/{owner}/{repo}/issues/{num}/comments",
        data=json.dumps({"body": body}).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "ISHA-CI-Bridge",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            return True, payload.get("html_url", pr_url)
    except Exception as exc:
        return False, f"Failed to post PR comment: {exc}"
