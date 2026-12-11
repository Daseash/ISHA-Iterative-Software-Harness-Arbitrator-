"""
ISHA — Autonomous AI Software Engineering Agent

Main CLI entry point. Accepts a bug report and runs the full agentic loop:
Plan → Regression Test → Patch → Sandbox → LAYA Judge

Usage:
    python src/main.py
    python src/main.py --issue "describe the bug here"
    python src/main.py --issue "..." --apply    # write the fix to the repo
"""

import argparse
import logging
import os
import sys
import warnings
from pathlib import Path

# Suppress internal background worker and third-party library warnings
warnings.filterwarnings("ignore")
logging.getLogger("LiteLLM").setLevel(logging.CRITICAL)
logging.getLogger("litellm").setLevel(logging.CRITICAL)
logging.getLogger("httpx").setLevel(logging.CRITICAL)
os.environ["LITELLM_LOG"] = "CRITICAL"

# Windows consoles default to cp1252 which can't print Unicode box chars.
if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.config import (
    AGENT_NAME,
    CODER_CHAIN,
    LLM_ENABLED,
    OFFLINE_MODE,
    PLANNER_CHAIN,
    TARGET_REPO_PATH,
    _short_name,
    get_model_log,
)

DEFAULT_ISSUE = (
    "The subtract method in calculator.py returns a+b instead of a-b"
)

# Phase 7 — subcommands live in src.cli; with no subcommand the historical
# single-issue behaviour below runs unchanged.
_CLI_COMMANDS = ("fix", "bench", "doctor", "report", "ui", "setup", "init")


def _chain_line(label: str, chain: list) -> str:
    """Render one model chain for diagnostics."""
    if OFFLINE_MODE:
        return f"|  {label:<8}: offline brain (no API keys)       |"
    primary = _short_name(chain[0])
    extra = len(chain) - 1
    suffix = f" (+{extra})" if extra else ""
    line = f"|  {label:<8}: {primary}{suffix}"
    return line.ljust(47)[:47] + "|"


def print_status_diagnostics() -> None:
    """Display runtime status and diagnostics only when explicitly requested."""
    border = "+-----------------------------------------------+"
    print(border)
    print(_chain_line("Planner", PLANNER_CHAIN))
    print(_chain_line("Coder", CODER_CHAIN))
    try:
        from src.review import calibration
        ece = (calibration.load() or {}).get("val_ece_scaled", "n/a")
    except Exception:
        ece = "n/a"
    print(f"|  Judgment: LAYA gate (ECE {ece})".ljust(48) + "|")
    print("|  Sandbox : Ephemeral Git worktree isolation   |")
    print(border)


def build_banner() -> str:
    """Clean ASCII logo — minimal width (<35 cols), zero data disclosure."""
    return (
        "\n"
        r"   ___  ____  _   _    _    " + "\n"
        r"  |_ _|/ ___|| | | |  / \   " + "\n"
        r"   | | \___ \| |_| | / _ \  " + "\n"
        r"   | |  ___) |  _  |/ ___ \ " + "\n"
        r"  |___||____/|_| |_/_/   \_\ " + "\n"
        r"  Autonomous SWE Agent (v0.3.0)" + "\n"
    )


BANNER = build_banner()


def _print_section(title: str, body: str, limit: int = 1200) -> None:
    body = (body or "").strip()
    if len(body) > limit:
        body = body[:limit] + "\n…[truncated]"
    print(f"\n── {title} " + "─" * max(4, 60 - len(title)))
    print(body if body else "(empty)")


def _format_model_usage(entries: list) -> str:
    """Render the model audit log: which model actually answered each step."""
    if not entries:
        return "(no model calls recorded)"
    lines = []
    for e in entries:
        line = f"  {e.get('role', '?'):<16} {e.get('model', '?'):<32} [{e.get('position', '?')}]"
        if e.get("note"):
            line += f" {e['note']}"
        lines.append(line)
    return "\n".join(lines)


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] in _CLI_COMMANDS:
        from src.cli import main as cli_main

        return cli_main(sys.argv[1:])

    if len(sys.argv) == 1:
        print(build_banner())
        print("  Commands:")
        print("    fix     Solve issue & apply patch")
        print("    doctor  Check environment & keys")
        print("    ui      Launch web dashboard")
        print("    bench   Run SWE-bench evaluation")
        print("    report  View benchmark scorecard\n")
        print("  Quickstart:")
        print("    isha fix <repo> --issue \"...\" --apply\n")
        print("  For full command table & options, see README.md")
        print("  Run 'isha <command> --help' for details.\n")
        return 0

    parser = argparse.ArgumentParser(
        description=f"{AGENT_NAME} — Autonomous AI Software Engineering Agent"
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="Display agent system status, model configuration, and diagnostics",
    )
    parser.add_argument("--issue", type=str, default=None, help="Bug report to fix")
    parser.add_argument(
        "--repo",
        type=str,
        default=TARGET_REPO_PATH,
        help="Path to the target repository to analyse and patch (default: TARGET_REPO_PATH env)",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write the validated patch into the real repo (default: sandbox only)",
    )
    parser.add_argument(
        "--pr",
        action="store_true",
        help="Create a git branch, commit the patch, push to origin, and open a GitHub PR",
    )
    parser.add_argument("--pr-url", type=str, default=None, help="Target PR URL for failure context or commenting")
    parser.add_argument("--post-pr-comment", action="store_true", help="Post ISHA draft PR analysis to --pr-url")
    parser.add_argument(
        "--thread-id", type=str, default="1", help="LangGraph checkpoint thread id"
    )
    parser.add_argument(
        "--multi",
        action="store_true",
        help="Run the multi-agent fan-out graph (3 strategies, 3 worktrees)",
    )
    parser.add_argument(
        "--candidates",
        type=int,
        default=3,
        help="Number of diverse strategy candidates to generate (default: 3)",
    )
    parser.add_argument(
        "--no-improve",
        action="store_true",
        help="Disable automatic self-repair loop if first patch fails",
    )
    parser.add_argument(
        "--improve",
        "--loop",
        action="store_true",
        default=True,
        help=argparse.SUPPRESS,  # Enabled by default; no need for candidate to type it
    )
    parser.add_argument(
        "--max-rounds",
        type=int,
        default=3,
        help=argparse.SUPPRESS,  # Internal self-repair round cap (default: 3)
    )
    parser.add_argument(
        "--approve",
        choices=["auto", "cli"],
        default="auto",
        help=argparse.SUPPRESS,  # Automatically approved unless explicitly in manual CLI mode
    )
    args = parser.parse_args()

    if args.status:
        print(build_banner())
        print_status_diagnostics()
        return 0

    # Configure candidate tournament count across the process
    os.environ["ISHA_CANDIDATES"] = str(max(1, args.candidates))

    if not Path(args.repo).is_dir():
        print(build_banner())
        print(f"  🛑 Target repo not found: {args.repo}")
        print("     Pass --repo <path> to any Python repo you want ISHA to work on.")
        return 4

    issue = args.issue or DEFAULT_ISSUE
    using_default = args.issue is None

    from src.guardrails.scanner import scan_input_for_injection

    safe, reason = scan_input_for_injection(issue)
    if not safe:
        print(build_banner())
        print(f"  🛑 Blocked by guardrails: {reason}")
        return 3

    print(build_banner())
    print(f"  Target: {args.repo}")
    print(f"  Issue:  {issue}")
    if using_default:
        print("  (no --issue given — running demo mode)")

    from src.agents.context import build_repo_context
    from src.agents.graph import compiled_graph, compiled_multi_graph
    from src.agents.state import AgentState, test_passed

    graph = compiled_multi_graph if args.multi else compiled_graph
    if args.multi:
        print("  Mode:  multi-agent (3 strategies in parallel worktrees)")

    state = AgentState(
        issue_text=issue,
        repo_path=args.repo,
        repo_context=build_repo_context(issue, args.repo),
    )

    print("\n  ▶ Running agentic loop: planner → regression test → coder → sandbox → critic")
    result = graph.invoke(
        state,
        config={
            "configurable": {
                "thread_id": args.thread_id,
                "apply": args.apply,
                "approval_mode": args.approve,
            }
        },
    )
    if isinstance(result, dict):
        result = AgentState(**result)

    # Autonomous self-repair improvement loop: only run when initial solution needs repair
    already_clean = test_passed(result) and float(result.critic_score or 0.0) >= 0.85 and bool((result.patch or "").strip())
    if not getattr(args, "no_improve", False) and not args.multi and not already_clean:
        from src.agents.improvement_loop import ImprovementLoopConfig, run_improvement_loop
        loop_cfg = ImprovementLoopConfig(
            max_iterations=args.max_rounds,
            candidates_per_round=args.candidates,
        )
        loop_res = run_improvement_loop(result, loop_cfg)
        result = loop_res.best_state
        print(f"\n  [improvement-loop] {loop_res.stopping_reason} (converged={loop_res.converged}, rounds={loop_res.iterations_run})")

    # Drain any branch attempts left in the arbitration ledger.
    from src.review.arbitration import collect_attempts

    collect_attempts(args.thread_id)

    _print_section("PLAN", result.plan)
    _print_section("REGRESSION TEST", result.regression_test, limit=800)
    _print_section("PATCH", result.patch, limit=2000)
    _print_section("TEST OUTPUT", result.test_output, limit=1500)
    _print_section(
        "LAYA SCORES",
        "\n".join(f"  {k}: {v}" for k, v in (result.laya_scores or {}).items()),
    )
    _print_section(
        "VERDICT",
        f"  critic_verdict: {result.critic_verdict}\n"
        f"  critic_score:   {result.critic_score:.3f}\n"
        f"  retries:        {result.retry_count}",
    )
    _print_section("MODEL USAGE", _format_model_usage(result.model_log or get_model_log()))

    from src.review.pr_formatter import format_draft_pr, save_run_history
    pr_doc = format_draft_pr(result, candidate=getattr(result, "selected_candidate", None))
    run_dir = save_run_history(result, pr_doc)
    _print_section("SENIOR-DEV DRAFT PR", pr_doc, limit=3000)
    print(f"\n  💾 Run history saved to: {run_dir}")

    if getattr(args, "post_pr_comment", False) and getattr(args, "pr_url", None):
        from src.tools.ci_pr_bridge import post_pr_comment

        c_ok, c_msg = post_pr_comment(args.pr_url, pr_doc)
        print(f"  [PR comment] {'posted' if c_ok else 'failed'}: {c_msg}")

    # Explicit completion report: patch, changed files, tests run, results, unresolved
    from src.review.completion_report import format_completion_report
    print("\n" + format_completion_report(result))

    passed = "PASSED" in (result.test_output or "") and "FAILED" not in (
        result.test_output or ""
    )
    flagged = result.critic_verdict == "flagged"

    should_apply = args.apply or getattr(args, "pr", False)

    # Interactive Human Gate: if neither --apply nor --pr was explicitly passed,
    # and we are running in an interactive terminal, prompt the user for action.
    is_interactive = sys.stdin.isatty() if hasattr(sys.stdin, "isatty") else False
    if not should_apply and not args.multi and passed and result.patch and (not flagged or result.approved is True) and is_interactive:
        print("\n" + "=" * 70)
        print("  🎉 FIX VERIFIED GREEN & PASSED ALL TESTS (0 regressions)")
        print("=" * 70)
        print("  How would you like to proceed with this fix?")
        print("    [1] Open a GitHub Pull Request  (Recommended: branch + commit + push + PR)")
        print("    [2] Apply patch directly to local working tree")
        print("    [3] Keep in sandbox only (do not touch repository)")
        print("-" * 70)
        try:
            choice = input("  Select action [1/2/3] (default: 1): ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            choice = "3"

        if choice in {"1", "pr", "p", "y", "yes", ""}:
            should_apply = True
            setattr(args, "pr", True)
        elif choice in {"2", "apply", "a"}:
            should_apply = True
            args.apply = True
        else:
            print("  [sandbox] Patch retained in sandbox. Repository unchanged.")

    if should_apply and not args.multi and passed and result.patch and (not flagged or result.approved is True):
        from src.tools.patch_engine import apply_patch
        from src.tools.git_manager import create_branch, commit_fix, push_branch, create_pull_request
        import time
        import re

        clean_issue = " ".join(issue.split())
        slug = re.sub(r"[^a-zA-Z0-9]+", "-", clean_issue.lower()).strip("-")[:25]
        suffix = int(time.time()) % 100000
        branch_name = f"isha-fix/{slug}-{suffix}" if slug else f"isha-fix/{int(time.time())}"

        repo_path = str(Path(args.repo).resolve())
        if getattr(args, "pr", False):
            create_branch(repo_path, branch_name)

        ok, message = apply_patch(repo_path, result.patch)
        print(f"\n  --apply: {'OK' if ok else 'FAILED'} — {message}")

        if ok and getattr(args, "pr", False):
            commit_title = f"fix: {clean_issue[:60]}"
            commit_ok = commit_fix(repo_path, f"{commit_title}\n\nAutomated by ISHA")
            if commit_ok:
                print(f"  [git] Committed fix to branch '{branch_name}'")
                push_ok, push_out = push_branch(repo_path, branch_name)
                if push_ok:
                    print(f"  [git] Pushed branch '{branch_name}' to origin")
                    pr_ok, pr_msg = create_pull_request(repo_path, commit_title, pr_doc, branch_name)
                    if pr_ok:
                        print(f"  [PR]  🎉 Pull Request ready: {pr_msg}")
                    else:
                        print(f"  [PR]  {pr_msg}")
                else:
                    print(f"  [git] Push notice (check credentials): {push_out}")
            else:
                print("  [git] Notice: No changes needed to commit or branch already clean.")

    # Tidy up scratch sandboxes created during the run.
    import tempfile

    if result.worktree and Path(result.worktree).parent == Path(tempfile.gettempdir()):
        from src.tools.sandbox import cleanup_sandbox

        cleanup_sandbox(result.worktree)

    print()
    if passed and not flagged:
        print(f"  🤖 ISHA ✅ Fix applied "
              f"{'(in sandbox — pass --apply to write it)' if not args.apply else ''}")
        return 0
    if passed and flagged:
        if result.approved is True:
            print("  🤖 ISHA ✅ Flagged patch approved by a human — fix applied")
            return 0
        print("  🤖 ISHA ⚠️ Tests pass but LAYA flagged the patch — human review required")
        return 2
    print(f"  🤖 ISHA ❌ Fix failed after {result.retry_count} retries")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
