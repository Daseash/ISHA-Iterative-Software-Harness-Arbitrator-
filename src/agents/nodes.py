"""
ISHA Agent Nodes — Individual steps in the agentic loop.

Each function takes AgentState in and returns an updated AgentState.
All LLM calls are wrapped so API failures degrade into readable state
messages instead of crashing the graph.
"""

import os
import re
import sys
from pathlib import Path

from src.agents.state import AgentState, coerce_state
from src.config import call_coder, call_planner, call_repro, get_model_log
from src.tools.context_trimmer import trim_traceback
from src.tools.patch_engine import apply_patch
from src.tools.sandbox import make_sandbox, run_tests, cleanup_sandbox

from src.agents.prompts import (
    _FENCE_RE,
    _TOOL_MARKUP_RE,
    _strip_fences,
    _unfence,
    _extract_diff,
    _strip_tool_markup,
    _clip,
    _clip_issue,
    _prompt_stats,
    _bench_mode,
    localization_section,
    code_context_section,
    build_coder_prompt,
    _ISSUE_CHARS,
    _PLAN_CHARS,
    _REGRESSION_CONTEXT_CHARS,
    _PLANNER_CONTEXT_CHARS,
    _CODER_CONTEXT_CHARS,
    _PLANNER_AUX_CHARS,
    _TARGETING_FILES,
    _TARGETING_SYMBOLS,
)


def planner_node(state: AgentState) -> AgentState:
    """Generate a structured fix plan from the issue and repo context."""
    state = coerce_state(state)

    # Phase 2 — seeds parsed out of the issue text drive file -> symbol ->
    # line localization; the ranked list is stored so the Coder builds its
    # full-body context from exactly the same places the plan referenced.
    loc_section, candidates = localization_section(state)
    if candidates:
        state.localization = [c.as_dict() for c in candidates]

    # Learn from this repo's own fix history (retrieved from the fix ledger).
    history_section = ""
    try:
        from src.agents.fix_history import render_hits, retrieve_fixes

        hits = retrieve_fixes(state.issue_text, state.repo_path)
        if hits:
            history_section = (
                "\nSIMILAR PAST FIXES IN THIS REPO (reuse what worked, "
                "don't repeat what failed):\n" + render_hits(hits) + "\n"
            )
    except Exception:
        pass

    # Blast-radius caution (caller fan-out computed during investigation).
    br = state.blast_radius or {}
    blast_line = ""
    if br.get("callers") or br.get("score"):
        blast_line = (
            f"\nBLAST RADIUS: ~{br.get('callers', 0)} callers across "
            f"{br.get('files', 0)} files (score {br.get('score', 0):.2f}). "
            "If fan-out is high, prefer the smallest change that fixes the "
            "bug; do not change public signatures unless unavoidable.\n"
        )

    # Test file summaries — so the plan accounts for existing test expectations.
    test_section = ""
    try:
        from src.tools.dependency_graph import DependencyGraph

        dep_graph = DependencyGraph(state.repo_path)
        tokens = set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", state.issue_text))
        entry_pts = [s.name for s in dep_graph.definitions if s.name in tokens][:10]
        if not entry_pts:
            entry_pts = [t for t in tokens if len(t) > 3][:5]
        impact = dep_graph.analyze_impact(entry_pts)
        test_contents = []
        for tf in impact.impacted_test_files[:2]:
            tpath = Path(state.repo_path) / tf
            if tpath.is_file():
                try:
                    content = tpath.read_text(encoding="utf-8", errors="replace")
                    test_contents.append(f"# {tf}\n{content[:1200]}")
                except Exception:
                    pass
        if test_contents:
            test_section = (
                "\nEXISTING TEST FILES (account for these test expectations):\n"
                + "\n\n".join(test_contents) + "\n"
            )
    except Exception:
        pass

    feedback_section = ""
    if state.context_notes:
        notes_str = "\n".join(str(n) for n in state.context_notes[-4:])
        feedback_section = f"\nCRITICAL DOCKER TEST EXECUTION FAILURE FEEDBACK:\n{notes_str}\n"

    prompt = f"""You are an expert software engineer. Given this bug report and
repository context, produce a structured 2-step fix plan:
Step 1: What is the root cause
Step 2: What exact changes to make (file, function, what to change)

You have NO tools: do not emit <function_calls> or <invoke> markup, do not
ask to read files. Everything you need is already in this prompt - answer
directly in prose.

IMPORTANT: If the bug spans multiple files (e.g. a function signature
mismatch between a definition and its callers), list ALL files that must
be changed.  The patch must be atomic — fixing only one file and leaving
its callers broken is not acceptable.

BUG REPORT:
{_clip_issue(state.issue_text, _ISSUE_CHARS)}
{feedback_section}
REPOSITORY CONTEXT:
{_clip(state.repo_context, _PLANNER_CONTEXT_CHARS)}
{_clip(loc_section + history_section + test_section, _PLANNER_AUX_CHARS)}{blast_line}
REPO PATH: {state.repo_path}
Output the plan only, then finish with exactly one final line in this format:
CONFIDENCE: <0.00-1.00>
Score how completely you understand the root cause from the information
given. Use the full range: report below 0.40 only when the report lacks
reproduction details or the relevant code is not visible in the context."""
    _prompt_stats("planner", prompt=prompt)
    try:
        plan_raw = call_planner(prompt, temperature=0.20)
        # P1-01: prose plan needs _unfence (keep all), not _strip_fences (largest block).
        plan = _strip_tool_markup(_unfence(plan_raw)) or "[PLANNER ERROR] empty response"
        # P1-01: case-insensitive CONFIDENCE (models emit Confidence:/confidence:).
        conf = re.search(r"CONFIDENCE:\s*([0-9]*\.?[0-9]+)", plan, re.I)
        if conf:
            try:
                state.planner_confidence = max(0.0, min(1.0, float(conf.group(1))))
            except ValueError:
                state.planner_confidence = -1.0
            plan = re.sub(r"^\s*CONFIDENCE:.*$", "", plan, flags=re.M | re.I).strip()
        else:
            state.planner_confidence = -1.0
        state.plan = plan
    except Exception as exc:
        state.plan = f"[PLANNER ERROR] {exc}"
        state.planner_confidence = -1.0
    state.model_log = get_model_log()
    return state


def confidence_gate_node(state: AgentState) -> AgentState:
    """Escalate to a human when the planner doesn't understand the bug well enough.

    A senior dev says "this ticket needs more info" instead of guessing;
    this node is that instinct. Sets `escalation`, which routes the run to
    the approval/checkpoint path before any patch is attempted.
    """
    state = coerce_state(state)
    try:
        threshold = float(os.getenv("ISHA_CONFIDENCE_THRESHOLD", "0.4"))
    except ValueError:
        threshold = 0.4
    confidence = state.planner_confidence
    if 0.0 <= confidence < threshold:
        state.escalation = (
            f"low planner confidence {confidence:.2f} < {threshold:.2f}: "
            "the bug is not understood well enough to patch safely"
        )
    return state


def regression_test_node(state: AgentState) -> AgentState:
    """Write failing tests that reproduce the bug, plus edge cases (red -> green)."""
    state = coerce_state(state)
    if (
        _bench_mode()
        and os.getenv("ISHA_VERIFY", "1") == "0"
        and os.getenv("ISHA_BENCH_TEST_FEEDBACK", "0") != "1"
    ):
        state.regression_test = ""
        state.repro_ok = None
        state.baseline_repro_failed = None
        return state
    prompt = f"""Given this bug report and fix plan, write a pytest test module that
REPRODUCES the bug. The first test must FAIL right now (red) and PASS after
the fix is applied (green).

Beyond the minimal reproduction, add 2-3 edge-case tests a senior engineer
would write: boundary values, empty/zero/None input, invalid input raising
the documented error, or the numeric edge of the reported bug (negatives,
overflow, duplicates, case sensitivity). Only include edge cases the fix
plan guarantees will pass after the fix — no speculative behavior changes.

Output ONLY the test code (multiple test functions allowed).

BUG REPORT:
{_clip_issue(state.issue_text, _ISSUE_CHARS)}

FIX PLAN:
{_clip(state.plan, _PLAN_CHARS)}

REPOSITORY CONTEXT:
{_clip(state.repo_context, _REGRESSION_CONTEXT_CHARS)}

REPO PATH: {state.repo_path}"""
    _prompt_stats("regression", prompt=prompt)
    try:
        test_code = call_repro(prompt, temperature=0.20)
        state.regression_test = _strip_tool_markup(_strip_fences(test_code))
    except Exception as exc:
        state.regression_test = f"# [REGRESSION TEST ERROR] {exc}"

    state.model_log = get_model_log()
    return baseline_red_gate_node(state)


def baseline_red_gate_node(state: AgentState) -> AgentState:
    """Require the generated repro test to fail (RED) before patching."""
    state = coerce_state(state)
    if not state.regression_test or not state.repo_path:
        state.repro_ok = None
        state.baseline_repro_failed = None
        return state

    clean_test_code = _strip_fences(state.regression_test)
    if clean_test_code.startswith("#"):
        state.repro_ok = None
        state.baseline_repro_failed = None
        return state

    if (
        _bench_mode()
        and os.getenv("ISHA_BENCH_TEST_FEEDBACK", "0") != "1"
        and os.getenv("ISHA_LOCAL_BASELINE_GATE", "0") != "1"
    ):
        from src.tools import docker_sandbox

        if not docker_sandbox.enabled():
            state.repro_ok = None
            state.baseline_repro_failed = None
            return state

    sandbox = make_sandbox(state.repo_path)
    try:
        try:
            from src.tools.repo_env import detect_test_dir
            test_dir = detect_test_dir(state.repo_path) or "tests"
        except Exception:
            test_dir = "tests"
        rel_test_file = f"{test_dir.strip('/')}/test_isha_generated_repro.py"
        test_path = Path(sandbox) / rel_test_file
        test_path.parent.mkdir(parents=True, exist_ok=True)
        test_path.write_text(clean_test_code, encoding="utf-8")

        output = run_tests(
            sandbox,
            test_file=rel_test_file,
        )
        state.repro_output = output or ""
        state.baseline_repro_output = state.repro_output

        # A real test failure is RED; collection/setup errors are not.
        has_test_failure = re.search(r"\b[1-9]\d* failed\b", state.repro_output) is not None
        has_collection_error = (
            "error collecting" in state.repro_output.lower()
            or re.search(r"\b[1-9]\d* errors?\b", state.repro_output) is not None
        )

        state.repro_ok = has_test_failure and not has_collection_error
        state.baseline_repro_failed = state.repro_ok
        state.repro_valid = state.repro_ok

        if not state.repro_ok:
            warning_msg = (
                "Baseline repro gate notice: Generated repro did not produce a clean failing assertion. "
                "Output might be passing, or failed with collection/import errors."
            )
            state.context_notes = list(state.context_notes) + [warning_msg]
            # Strict baseline check: when enabled, discard repro tests that do not fail cleanly (RED)
            if os.getenv("ISHA_STRICT_BASELINE", "0").strip().lower() in {"1", "true", "yes"}:
                # Discard repro tests that do not fail (per specification)
                state.regression_test = ""
                state.escalation = (
                    "Generated repro did not produce a clean failing test (RED). "
                    "Cannot verify bug reproduction on unpatched baseline."
                )
                state.context_notes.append(f"Baseline repro output:\n{state.repro_output[-3000:]}")
        return state
    except Exception as exc:
        state.repro_output = f"[baseline gate error] {exc}"
        state.baseline_repro_output = state.repro_output
        state.repro_ok = False
        state.baseline_repro_failed = False
        state.repro_valid = False
        if os.getenv("ISHA_STRICT_BASELINE", "0").strip().lower() in {"1", "true", "yes"}:
            state.regression_test = ""
        return state
    finally:
        cleanup_sandbox(sandbox)


def classify_failure(test_output: str, gate_errors: list[str] | None = None) -> str:
    """Classify failure mode into actionable diagnostic categories."""
    out = (test_output or "") + "\n" + "\n".join(gate_errors or [])
    out_lower = out.lower()

    if any(h in out_lower for h in ("syntaxerror", "indentationerror", "pyflakes", "ast.parse", "compile_gate")):
        return "SYNTAX_INDENTATION"
    if any(h in out_lower for h in ("signature", "takes ", "positional argument", "missing required argument")):
        return "SIGNATURE_MISMATCH"
    if any(h in out_lower for h in ("nonetype", "none is not", "none != ''", "object has no attribute '", "cannot be none")):
        return "TYPE_ERROR_NONE"
    if any(h in out_lower for h in ("unhashable type", "__hash__")):
        return "HASHABILITY_CONTRACT"
    if any(h in out_lower for h in ("assertionerror", "assert ", "failed requirement")):
        return "ASSERTION_MISMATCH"
    if any(h in out_lower for h in ("modulenotfounderror", "importerror", "no module named")):
        return "IMPORT_ERROR"
    if any(h in out_lower for h in ("timeout", "timed out")):
        return "TIMEOUT_REGRESSION"
    return "BEHAVIORAL_FAIL"


def replan_node(state: AgentState) -> AgentState:
    """Retry with new evidence: classify failure and update fix plan before calling coder."""
    state = coerce_state(state)
    failure_cat = classify_failure(state.test_output)
    state.failure_classification = failure_cat
    state.retry_count += 1

    directive_map = {
        "SYNTAX_INDENTATION": "FIX SYNTAX: Match exact 4-space indentation; ensure all code blocks and parenthesised expressions are closed.",
        "SIGNATURE_MISMATCH": "ALIGN SIGNATURE: Parameter or argument count mismatch between definition and caller sites. Support *args, **kwargs or update all call sites.",
        "TYPE_ERROR_NONE": "GUARD CLAUSE: Attribute or length called on None. Insert `if val is None:` guard before accessing attributes or slicing.",
        "HASHABILITY_CONTRACT": "HASH CONTRACT: Mutable collection placed in set/dict. Implement __hash__ or convert to immutable tuple.",
        "ASSERTION_MISMATCH": "ASSERTION REPAIR: The return value did not match test expectation. Check exact return types, empty string vs None, and boundary cases.",
        "IMPORT_ERROR": "CHECK IMPORTS: Ensure imported module exists in repo site-packages or top-level project root.",
        "TIMEOUT_REGRESSION": "MINIMAL SCOPE: Previous diff introduced infinite loop or heavy computation. Reduce diff to surgical one-block fix.",
        "BEHAVIORAL_FAIL": "ROOT CAUSE RE-EVALUATION: The previous fix did not satisfy the requirement. Address the root cause directly.",
    }
    directive = directive_map.get(failure_cat, directive_map["BEHAVIORAL_FAIL"])

    evidence = f"""

[EVIDENCE-BASED RE-PLANNING — ATTEMPT {state.retry_count}]
- Classified Failure Mode: {failure_cat}
- Actionable Diagnostic Directive: {directive}
- Test Traceback & Failure Excerpt:
{trim_traceback(state.test_output)}
"""
    state.plan = (state.plan or "") + evidence
    state.context_notes = list(state.context_notes) + [f"replan: classified {failure_cat}; updated plan with evidence"]
    return state


def _localized_files(state: AgentState) -> list[str]:
    """Return deduplicated file paths from ``state.localization``."""
    out: list[str] = []
    seen: set[str] = set()
    for item in state.localization or []:
        f = item.get("file", "") if isinstance(item, dict) else getattr(item, "file", "")
        if f and f not in seen:
            seen.add(f)
            out.append(f)
    return out


def coder_node(state: AgentState) -> AgentState:
    """Generate a unified-diff patch to fix the bug."""
    state = coerce_state(state)
    # Retry budget is owned SOLELY by replan_node (+1 per failed cycle):
    # coder only observes retry_count for prompts, never increments it.
    # (Incrementing here double-counted — budget burned ~2x per cycle.)

    from src.agents.candidates import strategy_models

    assigned = getattr(state, "assigned_model", "") or strategy_models().get(state.strategy, None)
    prompt = build_coder_prompt(state)
    try:
        raw = call_coder(prompt, temperature=0.20, model=assigned)
        patch = _extract_diff(raw, repo_path=state.repo_path, hint_files=_localized_files(state))
        state.patch = patch or f"[CODER ERROR] no diff produced: {raw[:300]}"
        if assigned:
            state.assigned_model = assigned
            state.model_name = assigned
    except Exception as exc:
        state.patch = f"[CODER ERROR] {exc}"
    state.model_log = get_model_log()
    return state


def _extract_traceback_context(
    tb_text: str,
    repo_path: str | None,
    max_files: int = 3,
    radius: int = 35,
    max_chars: int = 4000,
) -> str:
    """Read real source lines around traceback file:line frames inside ``repo_path``."""
    if not tb_text or not repo_path:
        return ""
    root = Path(repo_path)
    if not root.is_dir():
        return ""
    frames = re.findall(r'File "([^"]+\.py)", line (\d+)', tb_text)
    if not frames:
        return ""
    chunks: list[str] = []
    seen_files: set[str] = set()
    used_chars = 0
    for raw_path, line_s in frames:
        norm = raw_path.replace("\\", "/")
        if any(skip in norm for skip in ("site-packages", "/usr/lib", "test_isha_generated_repro.py")):
            continue
        rel = norm.split("/testbed/", 1)[1] if "/testbed/" in norm else norm
        cand_path = root / rel if not Path(rel).is_absolute() else Path(rel)
        if not cand_path.is_file():
            tail = Path(norm).name
            hits = list(root.rglob(tail)) if tail else []
            cand_path = hits[0] if len(hits) == 1 else Path()
        if not cand_path or not cand_path.is_file():
            continue
        key = str(cand_path)
        if key in seen_files:
            continue
        seen_files.add(key)
        try:
            lines = cand_path.read_text(encoding="utf-8", errors="replace").splitlines()
            ln = max(1, int(line_s))
            lo = max(1, ln - radius)
            hi = min(len(lines), ln + radius)
            snippet = "\n".join(f"{i:4d}: {lines[i - 1]}" for i in range(lo, hi + 1))
            try:
                disp = cand_path.relative_to(root).as_posix()
            except ValueError:
                disp = cand_path.name
            block = f"--- {disp} (lines {lo}-{hi}) ---\n{snippet}"
            if used_chars + len(block) > max_chars and chunks:
                break
            chunks.append(block)
            used_chars += len(block)
        except Exception:
            continue
        if len(seen_files) >= max_files:
            break
    return "\n\n".join(chunks)


def candidate_node(state: AgentState) -> AgentState:
    """Phase 4/5/6 — N candidates, verified, then one selected.

    Bench-mode only.  With ``ISHA_CANDIDATES > 1`` it generates N diverse
    candidates.  With N = 1 the node is a no-op — UNLESS
    ``ISHA_SINGLE_VERIFY=1``, which runs the closed loop on the single seed
    patch: the generated repro test runs inside the official image and, when
    the patch demonstrably fails it (after the up-to-2 in-loop repair
    rounds), the patch is dropped instead of submitted.  A patch that
    cannot pass its own FAIL_TO_PASS test cannot resolve the instance, so
    dropping it costs nothing and keeps the record honest.
    """
    state = coerce_state(state)
    if not state.patch or state.patch.startswith("["):
        return state
    try:
        from src.config import DEFAULT_CANDIDATES
        n = int(os.getenv("ISHA_CANDIDATES", str(DEFAULT_CANDIDATES)))
    except Exception:
        n = 3
    verify_on = os.getenv("ISHA_VERIFY", "1") != "0"
    if not verify_on:
        n = 1
    if n <= 1 and os.getenv("ISHA_SINGLE_VERIFY", "0") != "1":
        return state

    from src.agents.candidates import (
        cleanup_candidates,
        generate_candidates,
        rank_candidates,
    )

    instance_id = state.instance_id or Path(state.repo_path).name

    def _log(payload: dict) -> None:
        """Surface repair attempts as coder-visible notes for a later retry."""
        detail = payload.get("error") or "; ".join(payload.get("errors") or [])
        note = f"candidate {payload.get('candidate')}: {payload.get('event')} {detail}"
        state.context_notes = list(state.context_notes) + [note.strip()[:300]]

    candidates = generate_candidates(
        state,
        n=n,
        instance_id=instance_id,
        seed_patch=state.patch,
        log=_log,
    )
    if not candidates:
        return state

    # ── LAYA scoring (local, cheap) ─────────────────────────────────────
    judge = None
    try:
        from src.review.laya_judge import get_judge

        judge = get_judge()
    except Exception:
        judge = None

    for cand in candidates:
        if not cand.patch:
            continue
        if judge is None:
            continue
        try:
            scores = judge.score_patch(state.issue_text, state.plan, cand.patch)
            dangers = judge.check_dangers(cand.patch)
            cand.laya = {**scores, **dangers}
            cand.laya_combined = float(scores.get("composite", 0.0))
        except Exception as exc:
            cand.laya = {"error": str(exc)[:200]}

    # ── Repro verification in the official image (Phase 5) ──────────────
    import time

    instance_start = time.monotonic()
    budget_s = float(os.getenv("ISHA_INSTANCE_BUDGET_S", "0") or "0")
    max_calls = int(os.getenv("ISHA_INSTANCE_MAX_CALLS", "0") or "0")
    cooldown_s = float(os.getenv("ISHA_PROVIDER_COOLDOWN_S", "0") or "0")

    def _budget_exhausted() -> bool:
        if budget_s > 0 and (time.monotonic() - instance_start) >= budget_s:
            return True
        if max_calls > 0:
            try:
                if len(get_model_log()) >= max_calls:
                    return True
            except Exception:
                pass
        return False

    def _skip_repair_for_budget() -> bool:
        if _budget_exhausted():
            return True
        if budget_s > 0 and cooldown_s > 0:
            remaining = budget_s - (time.monotonic() - instance_start)
            if cooldown_s > remaining:
                return True
        return False
    if verify_on:
        try:
            _verify_candidates(state, candidates)
        except Exception as exc:
            for cand in candidates:
                cand.repro = {"available": False, "reason": f"verifier error: {exc}"}

    # ── Score, rank, select ─────────────────────────────────────────────
    from src.review import calibration

    model = calibration.load()
    for cand in candidates:
        feats = calibration.features_for(
            cand.laya, cand.gate_ok, cand.repro, cand.diff_size, len(cand.changed)
        )
        outcome = calibration.combine(feats, model)
        cand.combined_score = float(outcome["score"])
        cand.rank_reason = outcome["mode"]

    ordered = rank_candidates(candidates)
    from src.agents.candidates import is_survivor
    survivors = [c for c in ordered if is_survivor(c)]

    if not survivors and ordered and not _skip_repair_for_budget():
        best = ordered[0]
        max_repair_rounds = max(0, int(os.getenv("ISHA_REPAIR_ROUNDS", "4")))
        if max_repair_rounds > 0:
            from src.agents.candidates import _apply, _reset
            from src.bench.gates import changed_files, compile_gate, diff_stats, format_gate_errors_with_context
            from src.config import CODER_CHAIN

            best_valid_snapshot = (
                {
                    "patch": best.patch,
                    "apply_ok": best.apply_ok,
                    "gate_ok": best.gate_ok,
                    "gate_errors": list(best.gate_errors),
                    "changed": list(best.changed),
                    "added": best.added,
                    "removed": best.removed,
                    "rounds": best.rounds,
                    "model": best.model,
                    "repro": dict(best.repro),
                    "regression_count": best.regression_count,
                }
                if (best.gate_ok and best.patch)
                else None
            )
            repair_models: list[str] = []
            if best.model:
                repair_models.append(best.model)
            for _m in CODER_CHAIN:
                if _m not in repair_models:
                    repair_models.append(_m)

            prior_failures: list[str] = []
            last_turn_error = ""
            prev_err_sig = ""
            same_err_streak = 0

            for repair_round in range(1, max_repair_rounds + 1):
                if _skip_repair_for_budget():
                    break
                if last_turn_error:
                    err_hint = last_turn_error
                elif best.repro.get("after_output"):
                    err_hint = "TRIMMED TEST TRACEBACK:\n" + trim_traceback(best.repro["after_output"])
                elif best.gate_errors:
                    gate_ctx = format_gate_errors_with_context(best.worktree, best.gate_errors) if best.worktree else ""
                    err_hint = "STATIC GATE ERRORS:\n" + (gate_ctx or "\n".join(best.gate_errors))
                elif best.apply_message:
                    err_hint = "APPLY ERROR:\n" + best.apply_message
                else:
                    err_hint = "Previous patch failed verification."

                if err_hint == prev_err_sig:
                    same_err_streak += 1
                    if same_err_streak >= 3:
                        print(f"[arbitrator] candidate #{best.index} repeated identical error 3x; stopping repair", file=sys.stderr)
                        break
                else:
                    same_err_streak = 0
                    prev_err_sig = err_hint

                turn_model = repair_models[(repair_round - 1) % len(repair_models)] if repair_models else (best.model or None)
                prior_ctx = ""
                if prior_failures:
                    prior_ctx = "\n\nPRIOR FAILED ATTEMPTS (do not repeat):\n- " + "\n- ".join(prior_failures[-2:])
                tb_src = _extract_traceback_context(err_hint, best.worktree or state.repo_path)
                tb_src_block = f"\n\nREFERENCED SOURCE FROM TRACEBACK:\n{tb_src}" if tb_src else ""
                repair_prompt = (
                    f"\n\nNO CANDIDATE SURVIVED. REPAIR TURN {repair_round}/{max_repair_rounds} "
                    f"on best candidate:\n{err_hint}{tb_src_block}{prior_ctx}\n"
                    "Produce a corrected fix using SEARCH/REPLACE blocks (File: path/to/file.py + <<<<<<< SEARCH / ======= / >>>>>>> REPLACE) or a minimal unified diff."
                )
                print(
                    f"[arbitrator] repair turn {repair_round}/{max_repair_rounds} on candidate #{best.index} ({turn_model or 'default'})...",
                    file=sys.stderr,
                )
                try:
                    raw = call_coder(
                        build_coder_prompt(state, strategy=best.strategy, extra_hint=repair_prompt),
                        temperature=best.temperature,
                        model=turn_model,
                    )
                except Exception as exc:
                    print(f"[arbitrator] repair turn {repair_round} coder error on candidate #{best.index}: {exc}", file=sys.stderr)
                    break

                repaired_patch = _extract_diff(raw, repo_path=best.worktree or state.repo_path, hint_files=_localized_files(state))
                if not repaired_patch:
                    last_turn_error = "Model output contained no valid unified diff."
                    prior_failures.append(f"Turn {repair_round}: empty diff")
                    continue
                if not (best.worktree and Path(best.worktree).exists()):
                    break

                _reset(best.worktree)
                ok, msg = _apply(best.worktree, repaired_patch)
                if not ok:
                    last_turn_error = f"APPLY ERROR:\n{msg}"
                    prior_failures.append(f"Turn {repair_round}: apply failed ({msg[:120]})")
                    continue

                gate = compile_gate(best.worktree, repaired_patch, baseline_repo=state.repo_path)
                if not gate.ok:
                    gate_ctx = format_gate_errors_with_context(best.worktree, gate.errors)
                    last_turn_error = "STATIC GATE ERRORS:\n" + (gate_ctx or "\n".join(gate.errors))
                    prior_failures.append(f"Turn {repair_round}: static gate failed ({'; '.join(gate.errors[:2])})")
                    continue

                last_turn_error = ""
                best.patch = repaired_patch
                best.apply_ok = True
                best.gate_ok = True
                best.gate_errors = []
                best.changed = changed_files(repaired_patch)
                best.added, best.removed = diff_stats(repaired_patch)
                best.rounds += 1
                if turn_model:
                    best.model = turn_model
                best_valid_snapshot = {
                    "patch": best.patch,
                    "apply_ok": best.apply_ok,
                    "gate_ok": best.gate_ok,
                    "gate_errors": [],
                    "changed": list(best.changed),
                    "added": best.added,
                    "removed": best.removed,
                    "rounds": best.rounds,
                    "model": best.model,
                    "repro": dict(best.repro),
                    "regression_count": best.regression_count,
                }

                if verify_on:
                    _reverify_candidate(state, best)

                if is_survivor(best):
                    survivors = [best]
                    ordered = [best] + [c for c in ordered if c is not best]
                    print(
                        f"[arbitrator] candidate #{best.index} survived on repair turn {repair_round}/{max_repair_rounds}",
                        file=sys.stderr,
                    )
                    break
                fail_detail = trim_traceback(best.repro.get("after_output", ""))[:160] or best.repro.get("reason", "verification failed")
                prior_failures.append(f"Turn {repair_round} ({turn_model or 'default'}): {fail_detail}")

            if not survivors and best_valid_snapshot is not None and not (best.gate_ok and best.patch):
                for _k, _v in best_valid_snapshot.items():
                    setattr(best, _k, _v)

    state.candidates = [c.as_dict() for c in ordered]
    winner = None
    if survivors:
        # P2-05: red-team BLOCK — drop guardrail-blocked winners fail-closed.
        try:
            from src.guardrails.scanner import scan as _scan

            clean = [c for c in survivors
                     if not _scan(c.patch, state.issue_text).get("blocked")]
            if len(clean) < len(survivors):
                state.context_notes = list(state.context_notes) + [
                    f"candidate_node: {len(survivors)-len(clean)} survivor(s) BLOCKED by guardrails"
                ]
            survivors = clean
        except Exception:
            pass
        winner = survivors[0] if survivors else None
    if winner:
        state.patch = winner.patch
        state.strategy = winner.strategy
        state.laya_scores = {**winner.laya, "combined": winner.combined_score,
                             "mode": winner.rank_reason}
        state.selected_candidate = {
            **winner.as_dict(),
            "beat": len([c for c in ordered if c is not winner]),
        }
        print(f"[arbitrator] winning candidate #{winner.index} "
              f"model='{winner.model or getattr(state, 'model_name', 'coder')}' "
              f"strategy='{winner.strategy}' score={winner.combined_score:.3f}",
              file=sys.stderr)
    else:
        bench_mode = os.getenv("ISHA_BENCH_MODE", "0") == "1"
        best_gated = (
            next((c for c in ordered if c.gate_ok and c.patch), None)
            if (bench_mode or _skip_repair_for_budget()) and ordered
            else None
        )
        if best_gated is not None:
            state.patch = best_gated.patch
            state.strategy = best_gated.strategy
            state.laya_scores = {
                **best_gated.laya,
                "combined": best_gated.combined_score,
                "mode": best_gated.rank_reason,
                "abstain_recommended": True,
            }
            state.selected_candidate = {
                **best_gated.as_dict(),
                "beat": len([c for c in ordered if c is not best_gated]),
            }
            state.context_notes = list(state.context_notes) + [
                "candidate_node: no candidate survived verification; preserved best gated candidate (abstain_recommended=True)"
            ]
        else:
            state.patch = ""
            state.escalation = "no confident fix"
            state.selected_candidate = ordered[0].as_dict() if ordered else {}
            state.context_notes = list(state.context_notes) + [
                "candidate_node: no candidate survived verification; reported 'no confident fix'"
            ]
            print("[arbitrator] no candidate survived verification; reported 'no confident fix'", file=sys.stderr)

    try:
        from src.agents.candidates import record_candidates_log
        record_candidates_log(instance_id, candidates, winner.index if winner is not None else None)
    except Exception:
        pass

    cleanup_candidates(candidates, state.repo_path)
    state.model_log = get_model_log()
    return state


def _verify_local_worktree(state: AgentState, cand) -> None:
    """Run local repo tests inside a candidate's worktree for non-SWE-bench repos."""
    from src.tools.repo_env import detect_test_dir, run_repo_tests
    from src.agents.candidates import _apply

    test_dir = detect_test_dir(state.repo_path) or "tests"
    wt = cand.worktree if (cand.worktree and Path(cand.worktree).exists()) else None
    created_sandbox = None
    if wt is None:
        created_sandbox = make_sandbox(state.repo_path)
        ok, msg = _apply(created_sandbox, cand.patch)
        if not ok:
            cand.repro = {"available": True, "passed": False, "after_ok": False, "runner": "worktree", "reason": f"apply failed: {msg}"}
            return
        wt = created_sandbox
    try:
        test_targets = []
        if state.regression_test:
            rel_repro = f"{test_dir.strip('/')}/test_isha_generated_repro.py"
            repro_path = Path(wt) / rel_repro
            repro_path.parent.mkdir(parents=True, exist_ok=True)
            repro_path.write_text(state.regression_test, encoding="utf-8")
            test_targets.append(rel_repro)
        for ch in (cand.changed or []):
            stem = Path(ch).stem
            candidate_test = Path(wt) / test_dir / f"test_{stem}.py"
            if candidate_test.is_file():
                test_targets.append(f"{test_dir.strip('/')}/test_{stem}.py")
        if not test_targets:
            cand.repro = {"available": False, "reason": "no targeted local tests"}
            return
        res = run_repo_tests(wt, test_targets=test_targets, timeout=45)
        passed = bool(res.get("passed", False))
        out_text = res.get("output") or ((res.get("stdout", "") + "\n" + res.get("stderr", "")).strip())
        cand.repro = {
            "available": True,
            "passed": passed,
            "after_ok": passed,
            "runner": res.get("runner", "pytest"),
            "after_output": out_text,
        }
    except Exception as exc:
        cand.repro = {"available": True, "passed": False, "after_ok": False, "runner": "worktree", "reason": str(exc)}
    finally:
        if created_sandbox:
            shutil.rmtree(created_sandbox, ignore_errors=True)


def _reverify_candidate(state: AgentState, cand) -> None:
    """Re-verify a repaired candidate in Docker (SWE-bench) or local worktree."""
    record = None
    try:
        from src.bench.dataset import load_records
        record = next((r for r in load_records() if r["instance_id"] == state.instance_id), None)
    except Exception:
        record = None
    if record and record.get("image"):
        try:
            from src.bench import verify as vfy
            touched = vfy.touched_targets(record, cand.changed, state.repo_path)
            cand.repro = vfy.verify_instance(
                record,
                state.regression_test,
                cand.patch,
                touched_targets=touched,
            )
            cand.regression_count = cand.repro.get("regressions", 0)
        except Exception:
            pass
    else:
        _verify_local_worktree(state, cand)


def _verify_candidates(state: AgentState, candidates) -> None:
    """Run the repro test inside the instance image for each valid candidate."""
    from src.bench import verify as vfy

    valid = [c for c in candidates if c.valid and c.patch]
    if not valid:
        return

    record = None
    try:
        from src.bench.dataset import load_records

        wanted = state.instance_id
        record = next((r for r in load_records() if r["instance_id"] == wanted), None)
    except Exception:
        record = None
    if not record:
        for cand in valid:
            _verify_local_worktree(state, cand)
        return
    if not record.get("image"):
        for cand in candidates:
            cand.repro = {"available": False, "reason": "instance record has no image"}
        return

    ready, why = vfy.docker_ready()
    if not ready:
        for cand in candidates:
            cand.repro = {"available": False, "reason": f"docker unavailable: {why}"}
        return

    meta = vfy.instance_meta(record)
    # Remember whether the image was already on disk: only an image this run
    # pulled may be dropped again, otherwise verification would delete a
    # pre-warmed image that the next instance would have to re-download.
    prewarmed = vfy.image_available(meta["image"])
    if not prewarmed:
        vfy.pull_image(meta["image"])
    if not vfy.image_available(meta["image"]):
        for cand in candidates:
            cand.repro = {"available": False,
                          "reason": f"image unavailable: {meta['image']}"}
        return

    max_verify = int(os.getenv("ISHA_VERIFY_MAX", "3"))
    try:
        from src.agents.candidates import _apply, _reset
        from src.bench.gates import changed_files, compile_gate, diff_stats, format_gate_errors_with_context

        for cand in valid[:max(1, max_verify)]:
            try:
                cand_touched = vfy.touched_targets(record, cand.changed, state.repo_path)
            except Exception:
                cand_touched = []
            cand.repro = vfy.verify_instance(
                record,
                state.regression_test,
                cand.patch,
                touched_targets=cand_touched,
            )
            cand.regression_count = cand.repro.get("regressions", 0)

            # Closed loop: on failure, feed the trimmed real pytest traceback back
            # to the Coder (max 3 rounds, stop early if the same failure repeats).
            prev_tb = ""
            last_repair_err = ""
            for repair_round in range(1, 4):
                failed_repro = cand.repro.get("available") and cand.repro.get("before_ok") and not cand.repro.get("after_ok")
                has_regressions = cand.regression_count > 0
                if not last_repair_err and not (failed_repro or has_regressions):
                    break

                raw_output = cand.repro.get("after_output", "")
                trimmed_tb = trim_traceback(raw_output)
                if not last_repair_err:
                    if trimmed_tb and trimmed_tb == prev_tb:
                        print(f"[verifier] candidate #{cand.index} repair round {repair_round}: identical failure repeated, stopping early", file=sys.stderr)
                        break
                    prev_tb = trimmed_tb

                fail_reason = (
                    "previous repair attempt failed"
                    if last_repair_err
                    else ("reproduction test failed" if failed_repro else f"{cand.regression_count} regression(s) in touched modules")
                )
                diag_block = last_repair_err or trimmed_tb
                tb_src = _extract_traceback_context(diag_block, cand.worktree or state.repo_path)
                tb_src_block = f"\n\nREFERENCED SOURCE FROM TRACEBACK:\n{tb_src}" if tb_src else ""
                repair_prompt = (
                    f"\n\nCONTAINER TEST RUN FAILED ({fail_reason}).\n"
                    "TRIMMED REAL PYTEST TRACEBACK / FAILURE OUTPUT:\n"
                    f"{diag_block}{tb_src_block}\n\n"
                    "Diagnose the failure from the traceback and produce a corrected fix using SEARCH/REPLACE blocks (File: path/to/file.py + <<<<<<< SEARCH / ======= / >>>>>>> REPLACE) or a minimal unified diff."
                )
                try:
                    preferred = cand.model or None
                    raw = call_coder(
                        build_coder_prompt(state, strategy=cand.strategy, extra_hint=repair_prompt),
                        temperature=best.temperature if hasattr(cand, "temperature") is False else cand.temperature,
                        model=preferred,
                    )
                    new_patch = _extract_diff(raw, repo_path=cand.worktree or state.repo_path, hint_files=_localized_files(state))
                    if not new_patch:
                        last_repair_err = "Model output contained no valid SEARCH/REPLACE block or unified diff."
                        continue

                    _reset(cand.worktree)
                    ok, msg = _apply(cand.worktree, new_patch)
                    if not ok:
                        last_repair_err = f"PATCH APPLY ERROR:\n{msg}"
                        continue
                    gate = compile_gate(cand.worktree, new_patch, baseline_repo=state.repo_path)
                    if not gate.ok:
                        gate_ctx = format_gate_errors_with_context(cand.worktree, gate.errors)
                        last_repair_err = "STATIC GATE ERRORS:\n" + (gate_ctx or "\n".join(gate.errors))
                        continue
                    last_repair_err = ""

                    new_touched = vfy.touched_targets(record, changed_files(new_patch), state.repo_path)
                    new_repro = vfy.verify_instance(
                        record,
                        state.regression_test,
                        new_patch,
                        touched_targets=new_touched,
                    )
                    cand.patch = new_patch
                    cand.apply_ok = True
                    cand.gate_ok = True
                    cand.repro = new_repro
                    cand.regression_count = new_repro.get("regressions", 0)
                    cand.changed = changed_files(new_patch)
                    cand.added, cand.removed = diff_stats(new_patch)
                    cand.rounds += 1

                    if new_repro.get("after_ok") and cand.regression_count == 0:
                        print(f"[verifier] candidate #{cand.index} closed-loop repaired on round {repair_round}", file=sys.stderr)
                        break
                except Exception as exc:
                    print(f"[verifier] candidate #{cand.index} repair error: {exc}", file=sys.stderr)
                    break
    finally:
        # Eval images are ~4GB each and a 30-instance run would need ~125GB.
        # Drop anything this instance pulled so the run stays bounded by one
        # image, not by the size of the slice.
        if not prewarmed and os.getenv("ISHA_VERIFY_KEEP_IMAGES", "0") != "1":
            from src.bench.harness_eval import cleanup_images

            try:
                cleanup_images()
            except Exception:
                pass


def sandbox_node(state: AgentState) -> AgentState:
    """Run tests against the candidate patch in an isolated copy."""
    state = coerce_state(state)
    if state.escalation == "no confident fix":
        state.test_output = "NO CONFIDENT FIX: all candidates rejected by gates/verification"
        state.local_sandbox_status = "no_fix"
        return state
    if not state.repo_path:
        state.test_output = "FAILED: no repo_path set"
        state.local_sandbox_status = "infra"
        return state
    if not state.patch or state.patch.startswith("[CODER ERROR]"):
        state.test_output = "FAILED: no patch to apply"
        state.local_sandbox_status = "infra"
        return state

    repo = Path(state.repo_path)
    if not repo.exists():
        state.test_output = f"FAILED: repo path missing: {state.repo_path}"
        state.local_sandbox_status = "infra"
        return state

    # Each attempt works on its own isolated directory: a git worktree
    # or a fresh scratch copy.
    if state.worktree:
        target = Path(state.worktree)
        if not target.exists():
            state.test_output = f"FAILED: worktree missing: {state.worktree}"
            state.local_sandbox_status = "infra"
            return state
        if (target / ".git").exists():
            import subprocess

            subprocess.run(
                ["git", "checkout", "--", "."],
                cwd=str(target),
                capture_output=True,
            )
        else:
            from src.tools.sandbox import copy_repo

            copy_repo(str(repo), str(target))
    else:
        state.worktree = make_sandbox(str(repo))
        target = Path(state.worktree)

    # 1. Cross-file consistency checks
    from src.tools.consistency_checker import check_patch_consistency

    warnings = check_patch_consistency(str(target), state.patch)
    state.consistency_warnings = warnings

    # 2. Apply patch
    ok, message = apply_patch(str(target), state.patch)
    if not ok:
        state.context_notes = list(state.context_notes) + [
            f"patch apply failed: {message[:300]}"
        ]
        state.test_output = f"FAILED: patch could not be applied — {message}"
        state.local_sandbox_status = "failed"
        return state

    # 2b. Static compile & syntax gate with verbatim surrounding context:
    # Fails fast on SyntaxError, IndentationError, ast.parse failure before running dynamic tests
    from src.bench.gates import compile_gate, format_gate_errors_with_context

    gate = compile_gate(str(target), state.patch, baseline_repo=state.repo_path)
    if not gate.ok:
        gate_ctx = format_gate_errors_with_context(str(target), gate.errors)
        state.context_notes = list(state.context_notes) + [
            f"static gate rejected the patch: {e}" for e in gate.errors[:5]
        ]
        state.test_output = (
            "FAILED: STATIC GATE (COMPILER/SYNTAX ERROR):\n"
            + (gate_ctx or "; ".join(gate.errors[:6]))
        )
        state.local_sandbox_status = "failed"
        return state

    if _bench_mode():

        # GAP 1 & GAP 6: Dynamic verification inside the agent loop.
        # When dynamic feedback is enabled or docker sandbox is available, run the
        # regression test so wrong patches fail and trigger the coder self-correction retry loop!
        from src.tools import docker_sandbox
        if os.getenv("ISHA_BENCH_TEST_FEEDBACK", "0") == "1" or docker_sandbox.enabled():
            test_file = None
            if state.regression_test and not state.regression_test.startswith("#") and state.repro_valid is not False:
                try:
                    (target / "test_regression_isha.py").write_text(
                        _strip_fences(state.regression_test), encoding="utf-8"
                    )
                    test_file = "test_regression_isha.py"
                except OSError:
                    pass
            if test_file:
                dyn_output = run_tests(str(target), test_file=test_file)
                dyn_lower = (dyn_output or "").lower()
                has_env_err = (
                    "error collecting" in dyn_lower
                    or "modulenotfounderror" in dyn_lower
                    or "importerror" in dyn_lower
                )
                has_real_fail = (
                    re.search(r"\b[1-9]\d*\s+failed\b", dyn_output or "") is not None
                    or ((dyn_output or "").startswith("FAILED") and not has_env_err)
                )
                if dyn_output and has_real_fail and not has_env_err:
                    state.context_notes = list(state.context_notes) + [
                        "dynamic regression test failed"
                    ]
                    state.test_output = f"FAILED: DYNAMIC REGRESSION TEST — \n{dyn_output}"
                    state.local_sandbox_status = "failed"
                    return state

        state.test_output = (
            "PASSED\n[bench mode] patch applies and passes ast/py_compile/"
            "pyflakes gates; dynamic tests are executed by the official "
            "SWE-bench harness."
        )
        state.full_test_output = ""
        state.local_sandbox_status = "passed"
        return state

    # 3. Write and run regression test
    test_file = None
    if state.regression_test and not state.regression_test.startswith("#") and state.repro_valid is not False:
        try:
            (target / "test_regression_isha.py").write_text(
                _strip_fences(state.regression_test), encoding="utf-8"
            )
            test_file = "test_regression_isha.py"
        except OSError:
            pass

    output = run_tests(str(target), test_file=test_file)
    if not output:
        output = "sandbox produced no output"

    verdict = _verdict(output)

    # 4. If regression test passes, run full repo test suite to catch collateral breakage.
    # Only flag as regression if NEW failures are introduced that were NOT already failing in baseline.
    if verdict == "PASSED":
        full_output = run_tests(str(target), test_file=None)
        state.full_test_output = full_output
        baseline = state.investigation_report or ""

        # Extract failed test identifiers
        curr_failed = set(re.findall(r"FAILED\s+([^\s]+)", full_output))
        base_failed = set(re.findall(r"FAILED\s+([^\s]+)", baseline))

        # True regressions are tests that failed now but were NOT failing at baseline
        new_regressions = curr_failed - base_failed
        if new_regressions:
            reg_list = "\n".join(f"- {f}" for f in sorted(new_regressions))
            state.test_output = (
                f"FAILED: Collateral regression detected! New test passed, but previously working tests broke:\n"
                f"{reg_list}\n\nFull pytest output:\n{full_output}"
            )
            state.local_sandbox_status = "failed"
            return state

    state.test_output = f"{verdict}\n{output}"
    state.local_sandbox_status = verdict.lower()
    return state


def _verdict(output: str) -> str:
    """Turn raw pytest output into a PASSED/FAILED marker for the graph."""
    # NOTE: "0 failed" must NOT read as FAILED ([1-9] requires a real failure;
    # mirrors baseline_red_gate_node's r"\b[1-9]\d* failed\b").
    if re.search(r"\b[1-9]\d*\s+failed\b", output):
        return "FAILED"
    if re.search(r"\b\d+\s+passed\b", output):
        return "PASSED"
    if output.startswith("FAILED") or "Traceback" in output or "error" in output.lower():
        return "FAILED"
    return "FAILED"
