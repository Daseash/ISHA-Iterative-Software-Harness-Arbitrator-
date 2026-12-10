"""
ISHA Configuration — Model routing with fallback chains, API setup, and observability.

Each role (planner, coder) has an ordered chain of models.  On each call,
the chain is tried in order: the first model that returns a valid response
wins.  Every attempt is logged transparently so the output always shows
which model actually produced the result.

Runtime modes:
  * live   — valid GOOGLE_API_KEY / GROQ_API_KEY in `.env`
  * offline — no keys, or all chain models fail: the deterministic brain in
    `src.tools.offline_brain` answers so the pipeline never hard-fails.
"""

import hashlib
import json
import logging
import os
import re
import sys
import threading
import time
import warnings
from collections import defaultdict

# Suppress internal background worker and third-party library warnings
warnings.filterwarnings("ignore")
logging.getLogger("LiteLLM").setLevel(logging.CRITICAL)
logging.getLogger("litellm").setLevel(logging.CRITICAL)
logging.getLogger("httpx").setLevel(logging.CRITICAL)
os.environ["LITELLM_LOG"] = "CRITICAL"

from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

# ── Agent Identity ──────────────────────────────────────────────────────────
AGENT_NAME = os.getenv("AGENT_NAME", "ISHA")

# Target repository — point at any real checkout via .env / environment.
# Every consumer (parser, indexer, sandbox, git manager) already takes the
# path as an argument; this is the single default they share.
TARGET_REPO_PATH = os.getenv("TARGET_REPO_PATH", ".")


# ── Runtime Mode ───────────────────────────────────────────────────────────
# cloud       : original behaviour, cloud providers only
# hybrid      : trained specialists + cloud LLM fallbacks (default)
# self-hosted : every LLM call goes to the Modal vLLM endpoint
ISHA_MODE = os.getenv("ISHA_MODE", "hybrid").strip().lower()
if ISHA_MODE not in {"hybrid", "self-hosted", "cloud"}:
    ISHA_MODE = "hybrid"

ISHA_MODAL_VLLM_URL = os.getenv(
    "ISHA_MODAL_VLLM_URL",
    "https://daseash--isha-coder-7b-serverless-serve-vllm.modal.run/v1",
)
ISHA_ENDPOINT_KEY = os.getenv("ISHA_ENDPOINT_KEY", "isha-serverless-token")


# ── Model Fallback Chains ──────────────────────────────────────────────────
# Each role has an ordered list: primary → fallback1 → fallback2 → ...
# The first model that answers successfully wins.

def _parse_chain(primary_env: str, primary_default: str,
                 fallbacks_env: str, fallbacks_default: str) -> list:
    """Build an ordered model chain from env vars."""
    primary = os.getenv(primary_env, primary_default)
    fallbacks = [
        m.strip() for m in
        os.getenv(fallbacks_env, fallbacks_default).split(",")
        if m.strip()
    ]
    return [primary] + fallbacks


PLANNER_CHAIN = _parse_chain(
    "ISHA_PLANNER_MODEL", "gemini/gemini-3.6-flash",
    "ISHA_PLANNER_FALLBACKS",
    "gemini/gemini-3.5-flash,groq/openai/gpt-oss-120b,gemini/gemini-3.5-flash-lite,groq/qwen/qwen3.8-27b",
)

CODER_CHAIN = _parse_chain(
    "ISHA_CODER_MODEL", "gemini/gemini-3.6-flash",
    "ISHA_CODER_FALLBACKS",
    "gemini/gemini-3.5-flash,groq/openai/gpt-oss-120b,groq/qwen/qwen3.8-27b,gemini/gemini-3.5-flash-lite",
)

LOCALIZER_CHAIN = _parse_chain(
    "ISHA_LOCALIZER_MODEL", "gemini/gemini-3.5-flash-lite",
    "ISHA_LOCALIZER_FALLBACKS",
    "gemini/gemini-3.6-flash,gemini/gemini-3.5-flash,groq/qwen/qwen3.8-27b",
)

CRITIC_CHAIN = _parse_chain(
    "ISHA_CRITIC_MODEL", "gemini/gemini-3.6-flash",
    "ISHA_CRITIC_FALLBACKS",
    "gemini/gemini-3.5-flash,groq/openai/gpt-oss-120b,groq/qwen/qwen3.8-27b",
)

REPRO_CHAIN = _parse_chain(
    "ISHA_REPRO_MODEL", "groq/openai/gpt-oss-120b",
    "ISHA_REPRO_FALLBACKS",
    "groq/qwen/qwen3.8-27b,gemini/gemini-3.5-flash",
)

# self-hosted: all roles resolve to the Modal-served ISHA-Coder-7B-DPO.
# LiteLLM's openai/ provider reads OPENAI_API_BASE, so point it at vLLM.
if ISHA_MODE == "self-hosted":
    _SELF_HOSTED_MODEL = "openai/isha-coder-7b-dpo"
    PLANNER_CHAIN = [_SELF_HOSTED_MODEL]
    CODER_CHAIN = [_SELF_HOSTED_MODEL]
    LOCALIZER_CHAIN = [_SELF_HOSTED_MODEL]
    CRITIC_CHAIN = [_SELF_HOSTED_MODEL]
    REPRO_CHAIN = [_SELF_HOSTED_MODEL]
    os.environ.setdefault("OPENAI_API_BASE", ISHA_MODAL_VLLM_URL)
    os.environ.setdefault("OPENAI_API_KEY", ISHA_ENDPOINT_KEY)

# Backward-compatible aliases
PLANNER_MODEL = PLANNER_CHAIN[0]
CODER_MODEL = CODER_CHAIN[0]
LOCALIZER_MODEL = LOCALIZER_CHAIN[0]
CRITIC_MODEL = CRITIC_CHAIN[0]
REPRO_MODEL = REPRO_CHAIN[0]
PLANNER_FALLBACKS = PLANNER_CHAIN[1:]
CODER_FALLBACKS = CODER_CHAIN[1:]
REPRO_FALLBACKS = REPRO_CHAIN[1:]

# Candidate models for Multi-Model Arbitration (Phase 4 / 3-Candidate Tournament)
# Candidate 1: Groq (high-speed AST reasoning / surgical diff)
# Candidate 2: Gemini (deep context & call-site propagation)
# Candidate 3: Our trained model (DPO specialist / container invariants)
CANDIDATE_1_MODEL = os.getenv("ISHA_CANDIDATE_1_MODEL", "groq/openai/gpt-oss-120b")
CANDIDATE_2_MODEL = os.getenv("ISHA_CANDIDATE_2_MODEL", "gemini/gemini-3.6-flash")
CANDIDATE_3_MODEL = os.getenv(
    "ISHA_CANDIDATE_3_MODEL",
    "groq/qwen/qwen3.8-27b" if ISHA_MODE == "cloud" else "openai/isha-coder-7b-dpo",
)

# Architecture defaults: 3 diverse tournament candidates by default
DEFAULT_CANDIDATES = int(os.getenv("ISHA_CANDIDATES", "3"))
DEFAULT_IMPROVE_ROUNDS = int(os.getenv("ISHA_IMPROVE_ROUNDS", "3"))
DEFAULT_CONVERGENCE_DELTA = float(os.getenv("ISHA_CONVERGENCE_DELTA", "0.0"))


# ── Key Pools & Model Availability (Extracted to src.key_pools) ────────────
from src.key_pools import (
    GOOGLE_API_KEY,
    GROQ_API_KEY,
    OPENROUTER_API_KEY,
    CEREBRAS_API_KEY,
    LLM_ENABLED,
    OFFLINE_MODE,
    _gemini_key_pool,
    _gemini_key_lock,
    _gemini_key_counter,
    _dead_gemini_keys,
    _dead_gemini_keys_by_model,
    _key_death_time,
    _groq_key_pool,
    _groq_key_lock,
    _groq_key_counter,
    _dead_groq_keys,
    _dead_groq_keys_by_model,
    _groq_key_death_time,
    _openrouter_key_pool,
    _openrouter_key_lock,
    _cerebras_key_pool,
    _cerebras_key_lock,
    get_next_gemini_key,
    mark_gemini_key_dead,
    get_next_groq_key,
    mark_groq_key_dead,
    get_next_openrouter_key,
    get_next_cerebras_key,
    _check_and_reload_keys_from_env,
    _rotate_gemini_key,
    _next_from_pool,
    reset_key_pools,
)


# ── LiteLLM Setup ──────────────────────────────────────────────────────────
try:
    import litellm

    litellm.suppress_debug_info = True
    litellm.set_verbose = False
    litellm.drop_params = True
    # Langfuse is traced explicitly from src/observability (Phase 9); the
    # litellm→langfuse callback bridge is version-sensitive and off by default.
    if os.getenv("ISHA_LITELLM_LANGFUSE", "0") == "1":
        litellm.success_callback = ["langfuse"]
        litellm.failure_callback = ["langfuse"]
except ImportError:
    litellm = None


# ── Transparent Model Usage Log ────────────────────────────────────────────
# Every call records which model actually answered so results are auditable.

# Per-thread by design: benchmark runs solve instances in parallel and the
# candidate tournament already calls models from worker threads.  A shared
# list would let one instance's ``clear_model_log()`` wipe another thread's
# audit trail mid-flight, so each thread keeps its own log.
_tls = threading.local()


def _model_log() -> list:
    log = getattr(_tls, "model_log", None)
    if log is None:
        log = []
        _tls.model_log = log
    return log


def get_model_log() -> list:
    """Return the ordered model-usage entries for this thread."""
    return list(_model_log())


def clear_model_log() -> None:
    """Reset this thread's model log for a new run."""
    _model_log().clear()


def extend_model_log(entries: list) -> None:
    """Merge model-usage entries from a worker thread into this thread's log."""
    if entries:
        _model_log().extend(entries)


def _short_name(model: str) -> str:
    """Extract the readable model name: 'gemini/gemini-3.8-flash' → 'gemini-3.8-flash'."""
    return model.rsplit("/", 1)[-1] if "/" in model else model


def _log_model(role: str, model: str, position: str, note: str = "") -> None:
    """Record that a model was used for a role."""
    entry = {
        "role": role,
        "model": _short_name(model),
        "model_full": model,
        "position": position,
        "note": note,
        # Candidates run in parallel threads; without this a candidate can
        # attribute another thread's answer to itself.
        "thread": threading.current_thread().name,
        "timestamp": time.time(),
    }
    _model_log().append(entry)
    # Live visibility on stderr
    label = f"{role}: {entry['model']} ({position})"
    if note:
        label += f" [{note}]"
    print(f"[model] {label}", file=sys.stderr)


# ── Offline Brain ──────────────────────────────────────────────────────────

def _offline(prompt: str) -> str:
    """Dispatch a prompt to the deterministic offline brain."""
    from src.tools import offline_brain

    if "pytest test that" in prompt or "REPRODUCES the bug" in prompt:
        return offline_brain.offline_regressor(prompt)
    if "unified diff patch" in prompt or "ONLY the diff" in prompt:
        return offline_brain.offline_coder(prompt)
    return offline_brain.offline_planner(prompt)


# ── Chain Callers ──────────────────────────────────────────────────────────

# Providers that answered with a session-fatal error (quota exhausted, bad
# key).  Remaining models from the same provider are skipped instead of
# re-paying the same 429/403 for every step of every retry.
_dead_providers: set = set()
# Models whose ACCOUNT QUOTA died (a 429 carrying "exceeded your current
# quota" / "plan and billing").  Gemini quotas are per-model: killing the
# whole provider would skip flash-lite, which has its own bucket and still
# works — so the last-resort fallback becomes unreachable exactly when it is
# needed.  Session-scoped (daily quotas do not recover mid-run), and unlike
# a provider death it is never cleared by ``reset_provider_state()``.
_dead_models: set = set()

_AUTH_FATAL_TYPES = {
    "AuthenticationError",    # bad/expired key
    "PermissionDeniedError",  # key has no access to this provider
}
_MODEL_FATAL_TYPES = {
    "NotFoundError",     # this model id is gone — other models may still work
    "BadRequestError",   # prompt/model mismatch — retrying changes nothing
}
# A 429 is only provider-fatal when it is account quota/billing; a per-minute
# rate limit clears itself, so it is backed off and retried instead.  Match
# exact phrases — Groq's TPM error embeds a console.groq.com/settings/billing
# URL, so a bare "billing" hint would wrongly kill a healthy provider.
_QUOTA_HINTS = (
    "exceeded your current quota", "quota exceeded", "insufficient_quota",
    "exceeded your quota", "out of credit", "insufficient credit",
    "credit balance", "plan and billing",
)
_RETRYABLE_HINTS = (
    "timed out", "timeout", "temporarily", "unavailable", "connection",
    "overloaded", "503", "502", "500", "internal",
    "rate limit", "rate_limit", "too many requests", "requests per",
    "tokens per", "429",
)
_MAX_ATTEMPTS = 3
_BACKOFF_SECONDS = 40  # Groq free-tier TPM windows are ~30-60s


def _call_budget() -> float:
    """Wall-clock seconds one chain call may spend before moving on."""
    try:
        return float(os.getenv("ISHA_CALL_BUDGET", "600"))
    except ValueError:
        return 600.0


def _provider(model: str) -> str:
    """'groq/openai/gpt-oss-20b' → 'groq'."""
    return model.split("/", 1)[0] if "/" in model else model


def _quota_fatal(exc: Exception) -> bool:
    """Account quota/billing exhausted for THIS model (not a transient RPM/TPM window)."""
    msg = str(exc).lower()
    # Gemini "check quota" or "resource has been exhausted" is standard 15-RPM burst limit, NOT account fatal
    if "check quota" in msg or "resource has been exhausted" in msg or "resource_exhausted" in msg:
        return False
    # If the error explicitly mentions per-minute or per-day sliding window or try again, it's transient
    if any(m in msg for m in ("per minute", "per_minute", "queries per minute", "requests per minute", "tpm", "rpm", "try again in")):
        return False
    return type(exc).__name__ == "RateLimitError" and any(
        h in msg for h in _QUOTA_HINTS
    )


def _provider_fatal(exc: Exception) -> bool:
    """Session-fatal for the whole provider (quota exhausted / bad key)."""
    name = type(exc).__name__
    if name in _AUTH_FATAL_TYPES:
        return True
    msg = str(exc).lower()
    if any(h in msg for h in ("missing cred", "no api key", "api key not found", "invalid api key")):
        return True
    return _quota_fatal(exc)


def _model_fatal(exc: Exception) -> bool:
    """This model is unusable — move to the next entry in the chain."""
    return type(exc).__name__ in _MODEL_FATAL_TYPES


def _retryable(exc: Exception) -> bool:
    """Transient error (rate limit, timeout, 5xx) — wait and try again."""
    if _provider_fatal(exc) or _model_fatal(exc):
        return False
    return any(h in str(exc).lower() for h in _RETRYABLE_HINTS)


_RATE_LIMIT_HINTS = (
    "rate limit", "rate_limit", "too many requests", "requests per",
    "tokens per", "429", "tokens per min", "tokens per day",
)


def _is_rate_limit(exc: Exception) -> bool:
    """True for a TPM/RPM limit (as opposed to a hard quota failure)."""
    if type(exc).__name__ != "RateLimitError":
        return False
    msg = str(exc).lower()
    if any(h in msg for h in _QUOTA_HINTS):
        return False
    return True


def _backoff_wait(exc: Exception, attempt: int) -> int:
    """Seconds to wait before retrying — honour the provider's own hint."""
    match = re.search(r"try again in ([0-9]+(?:\.[0-9]+)?)s", str(exc), re.I)
    if match:
        return int(float(match.group(1)) + 2)
    return min(15 * attempt, 45)


# A TPM window is shared by every model on a provider.  Recording it means a
# *later* call on the same provider sleeps out the remaining window instead
# of burning an attempt (and a chain position) rediscovering the same 429.
_RATE_COOLDOWN: dict = {}
_RATE_COOLDOWN_LOCK = threading.Lock()
_LAST_CALL_TS: dict[str, float] = {}
_LAST_CALL_LOCK = threading.Lock()


def _note_rate_limit(provider: str, wait: float, model: str = "") -> None:
    until = time.monotonic() + max(wait, 0.0)
    key = (provider, model or "")
    with _RATE_COOLDOWN_LOCK:
        if until > _RATE_COOLDOWN.get(key, 0.0):
            _RATE_COOLDOWN[key] = until


def _cooldown_remaining(provider: str, model: str = "") -> float:
    now = time.monotonic()
    with _RATE_COOLDOWN_LOCK:
        until = _RATE_COOLDOWN.get((provider, model or ""), 0.0)
        if not until and model:
            until = _RATE_COOLDOWN.get((provider, ""), 0.0)
    return max(0.0, until - now)


# P0-15: single ROOT (defined at top :33); LLM cache reuses it.
LLM_CACHE_DIR = ROOT / "data" / "cache" / "llm"


def _cache_key(model: str, prompt: str, temperature: float | None) -> str:
    temp_str = f"{temperature:.2f}" if temperature is not None else "default"
    return hashlib.sha256(f"{model}:{temp_str}:{prompt}".encode("utf-8")).hexdigest()


def _get_cached_llm(model: str, prompt: str, temperature: float | None) -> str | None:
    if os.getenv("ISHA_DISABLE_LLM_CACHE", "0") == "1":
        return None
    key = _cache_key(model, prompt, temperature)
    f = LLM_CACHE_DIR / f"{key}.json"
    if f.is_file():
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            return data.get("response")
        except Exception:
            return None
    return None


def _set_cached_llm(model: str, prompt: str, temperature: float | None, response: str) -> None:
    if os.getenv("ISHA_DISABLE_LLM_CACHE", "0") == "1" or not response:
        return
    LLM_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    key = _cache_key(model, prompt, temperature)
    f = LLM_CACHE_DIR / f"{key}.json"
    try:
        f.write_text(json.dumps({
            "model": model,
            "temperature": temperature,
            "response": response,
            "cached_at": time.time(),
        }, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def _advance_on_rate_limit() -> bool:
    """Should a 429 advance the chain instead of sleeping and retrying?"""
    # Default to FALSE (sleep and wait out short rate-limit windows so we produce valid patches instead of empty ones)
    if os.getenv("ISHA_RATE_LIMIT_WAIT", "1").strip().lower() in ("1", "true", "yes"):
        return False
    return True


# ── Per-call event stream (bench forensics, v2.1) ─────────────────────────
# Under 429 storms an attempt can burn its whole wall budget inside backoff
# sleeps with zero completed model calls, and the in-flight entries were
# previously lost when the attempt died (FutureTimeout discards the worker's
# model log).  Every meaningful chain step now emits an event; callers may
# attach a sink (the bench runner streams them to the instance's log.jsonl
# as they happen) and an attempt deadline that aborts a chain which has made
# no model progress for a fraction of the attempt budget.
_events_tls = threading.local()


def _call_event(role: str, model: str, position: str, outcome: str, note: str = "") -> None:
    ev = {
        "ts": time.time(),
        "role": role,
        "model": model,
        "position": position,
        "outcome": outcome,
        "note": (note or "")[:200],
    }
    store = getattr(_events_tls, "list", None)
    if store is None:
        store = _events_tls.list = []
    store.append(ev)
    sink = getattr(_events_tls, "sink", None)
    if sink is not None:
        try:
            sink(ev)
        except Exception:
            pass


def get_call_events() -> list:
    """Copy of the current thread's per-call event list."""
    store = getattr(_events_tls, "list", None)
    return list(store) if store else []


def reset_call_events() -> None:
    """Clear events/sink/deadline for the current thread (start of an attempt)."""
    _events_tls.list = []
    _events_tls.sink = None
    _events_tls.deadline = None
    _events_tls.deadline_start = None
    _events_tls.ok_seen = False
    _events_tls.cancel_event = None


def set_call_event_sink(fn) -> None:
    """Attach a per-event sink (must be fast and never raise)."""
    _events_tls.sink = fn


def get_call_event_sink():
    """Return the current thread's per-event sink, if any."""
    return getattr(_events_tls, "sink", None)


def set_cancel_event(ev: threading.Event | None) -> None:
    """Attach a cooperative cancellation event for this thread."""
    _events_tls.cancel_event = ev


def get_cancel_event() -> threading.Event | None:
    """Return the current thread's cancellation event, if any."""
    return getattr(_events_tls, "cancel_event", None)


def is_cancelled() -> bool:
    """True when the current attempt has been cancelled/timed out."""
    ev = getattr(_events_tls, "cancel_event", None)
    return bool(ev is not None and ev.is_set())


def _sleep_interruptible(seconds: float) -> bool:
    """Sleep up to *seconds*, waking early if cancelled. Returns True if cancelled."""
    if seconds <= 0:
        return is_cancelled()
    ev = get_cancel_event()
    if ev is not None:
        return ev.wait(timeout=seconds)
    time.sleep(seconds)
    return False


def _pace_provider(provider: str) -> bool:
    """Enforce ISHA_API_MIN_GAP_S per provider with slight jitter. Returns True if cancelled."""
    try:
        gap_s = min(float(os.getenv("ISHA_API_MIN_GAP_S", "0") or 0), 5.0)
    except ValueError:
        gap_s = 0.0
    if gap_s <= 0:
        return is_cancelled()
    import random
    jitter = random.uniform(0.0, 0.25 * gap_s)
    target_gap = gap_s + jitter
    with _LAST_CALL_LOCK:
        now = time.monotonic()
        last = _LAST_CALL_TS.get(provider, 0.0)
        wait_s = max(0.0, (last + target_gap) - now)
        _LAST_CALL_TS[provider] = now + wait_s
    return _sleep_interruptible(wait_s)


def set_attempt_deadline(seconds: float | None) -> None:
    """Per-thread attempt deadline (monotonic). None disables it."""
    if seconds:
        _events_tls.deadline = float(seconds)
        _events_tls.deadline_start = time.monotonic()
    else:
        _events_tls.deadline = None
        _events_tls.deadline_start = None


def _attempt_deadline_hit() -> bool:
    """True once the attempt spent frac*deadline with no successful model call."""
    deadline = getattr(_events_tls, "deadline", None)
    if not deadline:
        return False
    if getattr(_events_tls, "ok_seen", False):
        return False
    start = getattr(_events_tls, "deadline_start", None)
    if start is None:
        start = time.monotonic()
        _events_tls.deadline_start = start
    frac = float(os.getenv("ISHA_ATTEMPT_DEADLINE_FRAC", "0.6"))
    return (time.monotonic() - start) > frac * deadline


def _call_chain(chain: list, role: str, prompt: str, temperature: float | None = None) -> str:
    """Try each model in *chain*; first success wins.

    Provider-fatal errors (429 quota, bad key) poison-mark the provider so
    every later step skips it instead of re-paying the same error.  Model-
    fatal errors (unknown model id, bad request) just advance the chain.
    Only transient infrastructure errors are retried (max 3 attempts).
    If every model fails, the offline brain answers so the run never
    hard-fails.  Every attempt is logged.

    ``temperature`` is optional sampling control for candidate generation;
    it never changes which models are tried.
    """
    if OFFLINE_MODE or litellm is None:
        _log_model(role, "offline-brain", "offline",
                   "no API keys or forced offline")
        _call_event(role, "offline-brain", "offline", "offline",
                    "no API keys or forced offline")
        try:
            return _offline(prompt)
        except Exception as e:
            return f"[{role.upper()} ERROR] offline: {e}"

    errors: list = []
    call_started = time.monotonic()
    if os.getenv("ISHA_PROMPT_STATS", "0") == "1":
        print(
            f"[model] {role}: prompt={len(prompt)} chars "
            f"chain={len(chain)} budget={_call_budget():.0f}s",
            file=sys.stderr,
        )
    for i, model in enumerate(chain):
        if is_cancelled():
            errors.append("attempt cancelled")
            break
        if ISHA_MODE == "cloud" and model == "openai/isha-coder-7b-dpo":
            errors.append(f"{_short_name(model)}: skipped (cloud mode)")
            continue
        if _attempt_deadline_hit():
            # The attempt has burned most of its wall budget without a single
            # model answering (backoff-dominated storm).  Stop paying for more
            # chain positions and hand back the offline answer early — the
            # bench runner's retry logic then gets a fresh attempt sooner.
            errors.append("attempt deadline reached with no model progress")
            print(
                f"[model] {role}: attempt deadline reached with no model "
                f"progress — aborting chain early",
                file=sys.stderr,
            )
            _call_event(role, chain[i] if i < len(chain) else "?", "chain",
                        "deadline_aborted", "attempt_deadline_no_model_progress")
            break
        provider = _provider(model)
        if provider in _dead_providers:
            errors.append(f"{_short_name(model)}: skipped ({provider} unavailable)")
            print(
                f"[model] {role}: skipping {_short_name(model)} — "
                f"provider '{provider}' already marked unavailable",
                file=sys.stderr,
            )
            _call_event(role, _short_name(model), "skipped", "skipped",
                        f"provider '{provider}' unavailable")
            continue
        if model in _dead_models:
            errors.append(f"{_short_name(model)}: skipped (model quota exhausted)")
            print(
                f"[model] {role}: skipping {_short_name(model)} — "
                f"model quota exhausted for this session",
                file=sys.stderr,
            )
            _call_event(role, _short_name(model), "skipped", "skipped",
                        "model quota exhausted")
            continue

        position = "primary" if i == 0 else f"fallback {i}"
        cached = _get_cached_llm(model, prompt, temperature)
        if cached:
            _log_model(role, model, f"{position} [cached]")
            _events_tls.ok_seen = True
            _call_event(role, _short_name(model), f"{position} [cached]", "ok",
                        "cache hit")
            return cached

        attempts = 0
        tried_keys: set[str] = set()
        rate_sleeps = 0
        while True:
            if is_cancelled():
                errors.append("attempt cancelled")
                break
            attempts += 1
            # Sleep out a known-limited window before paying for a 429.
            cool = _cooldown_remaining(provider, model)
            if cool > 0:
                if _advance_on_rate_limit():
                    print(
                        f"[model] {role}: {_short_name(model)} provider "
                        f"'{provider}' in rate-limit cooldown {cool:.0f}s — advancing",
                        file=sys.stderr,
                    )
                    break
                spent = time.monotonic() - call_started
                if spent + cool <= _call_budget():
                    print(
                        f"[model] {role}: {_short_name(model)} provider "
                        f"'{provider}' in rate-limit cooldown {cool:.0f}s",
                        file=sys.stderr,
                    )
                    if _sleep_interruptible(cool):
                        break
                else:
                    print(
                        f"[model] {role}: {_short_name(model)} cooldown "
                        f"{cool:.0f}s exceeds remaining call budget — advancing",
                        file=sys.stderr,
                    )
                    break
            active_gemini_key = None
            _gkey = None
            _mkey = None
            if _pace_provider(provider):
                errors.append("attempt cancelled")
                break
            req_started = time.monotonic()
            try:
                req_timeout = int(os.getenv("ISHA_MODEL_TIMEOUT", "45"))
                kwargs = dict(
                    model=model,
                    messages=[{"role": "user", "content": prompt}],
                    num_retries=0,
                    timeout=req_timeout,
                    request_timeout=req_timeout,
                )
                if temperature is not None:
                    kwargs["temperature"] = temperature
                if provider == "gemini":
                    active_gemini_key = get_next_gemini_key(model)
                    if active_gemini_key:
                        if active_gemini_key in tried_keys:
                            break
                        tried_keys.add(active_gemini_key)
                        kwargs["api_key"] = active_gemini_key
                elif provider == "groq":
                    # P1-08: rotate Groq pool per call (was env single-key).
                    _gkey = get_next_groq_key(model)
                    if _gkey:
                        if _gkey in tried_keys:
                            break
                        tried_keys.add(_gkey)
                        kwargs["api_key"] = _gkey
                elif provider == "openrouter":
                    _okey = get_next_openrouter_key()
                    if _okey:
                        kwargs["api_key"] = _okey
                elif provider == "cerebras":
                    _ckey = get_next_cerebras_key()
                    if _ckey:
                        kwargs["api_key"] = _ckey
                    elif not os.getenv("CEREBRAS_API_KEY"):
                        errors.append(f"{_short_name(model)}: skipped (no CEREBRAS_API_KEY)")
                        break
                if "max_tokens" not in kwargs:
                    kwargs["max_tokens"] = int(os.getenv("ISHA_MAX_TOKENS", "4096"))
                resp = litellm.completion(**kwargs)
                content = resp.choices[0].message.content
                if not content or content.strip().startswith(
                    ("[PLANNER ERROR", "[CODER ERROR", "[REGRESSION")
                ):
                    raise ValueError("empty or error response")
                lat_s = time.monotonic() - req_started
                _log_model(role, model, position)
                _events_tls.ok_seen = True
                _call_event(role, _short_name(model), position, "ok", f"{lat_s:.2f}s")
                _record_api_event(provider, "ok", lat_s)
                _set_cached_llm(model, prompt, temperature, content)
                return content
            except Exception as e:
                lat_s = time.monotonic() - req_started
                err_name = type(e).__name__
                short_err = str(e)[:80].replace("\n", " ")
                if _is_rate_limit(e):
                    _record_api_event(provider, "rate_limit", lat_s)
                    _call_event(role, _short_name(model), position, "rate_limit", short_err)
                elif "timeout" in err_name.lower() or "timeout" in short_err.lower():
                    _record_api_event(provider, "timeout", lat_s)
                    _call_event(role, _short_name(model), position, "timeout", short_err)
                else:
                    _record_api_event(provider, "error", lat_s)
                    _call_event(role, _short_name(model), position, "error", short_err)
                errors.append(f"{_short_name(model)}: {err_name}")
                print(
                    f"[model] {role}: {_short_name(model)} ({position}) "
                    f"FAILED — {err_name}: {short_err}",
                    file=sys.stderr,
                )
                if _provider_fatal(e):
                    if _quota_fatal(e):
                        if provider == "gemini" and active_gemini_key:
                            if mark_gemini_key_dead(active_gemini_key, model):
                                # Successfully marked key dead for this model, other keys remain — retry call immediately
                                continue
                        if provider == "groq" and _gkey:
                            if mark_groq_key_dead(_gkey, model):
                                continue
                        # Per-model quota — kill the model, not the provider
                        _dead_models.add(model)
                        print(
                            f"[model] {_short_name(model)} quota exhausted — "
                            f"skipping it for the rest of this session "
                            f"({err_name})",
                            file=sys.stderr,
                        )
                    else:
                        _dead_providers.add(provider)
                        print(
                            f"[model] provider '{provider}' marked unavailable "
                            f"for this session ({err_name})",
                            file=sys.stderr,
                        )
                    break
                if _model_fatal(e) or "404" in short_err or "page not found" in short_err.lower():
                    _dead_models.add(model)
                    break  # this model is unusable — next chain entry

                # ── Priority 1: Key Rotation on Rate Limits & Transient Errors ──
                # Before checking retry counters or sleeping, immediately rotate
                # to any available fresh keys in the active pool!
                is_transient_overload = _is_rate_limit(e) or "503" in str(e) or "timeout" in str(e).lower()
                if is_transient_overload:
                    if provider == "gemini" and active_gemini_key:
                        if mark_gemini_key_dead(active_gemini_key, model):
                            print(
                                f"[config] Gemini key {active_gemini_key[:12]}... hit {err_name} "
                                f"— immediately rotating to next Gemini key without delay",
                                file=sys.stderr,
                            )
                            continue
                    if provider == "groq" and _gkey:
                        if mark_groq_key_dead(_gkey, model):
                            print(
                                f"[config] Groq key {_gkey[:12]}... hit {err_name} "
                                f"— immediately rotating to next Groq key without delay",
                                file=sys.stderr,
                            )
                            continue
                max_provider_attempts = max(
                    _MAX_ATTEMPTS,
                    len(_gemini_key_pool) if provider == "gemini" else (
                        len(_groq_key_pool) if provider == "groq" else _MAX_ATTEMPTS
                    )
                )
                if attempts >= max_provider_attempts or not _retryable(e):
                    break

                # ── Priority 2: Cooldown Backoff (Only when ALL keys exhausted) ──
                wait = _backoff_wait(e, attempts)
                if time.monotonic() - call_started > _call_budget():
                    print(
                        f"[model] {role}: {_short_name(model)} out of call budget "
                        f"({_call_budget():.0f}s) — advancing to next model",
                        file=sys.stderr,
                    )
                    break
                if _is_rate_limit(e):
                    # All keys in pool are exhausted for this model, note cooldown
                    wait = min(wait, 25)
                    _note_rate_limit(provider, wait, model=model)
                    if _advance_on_rate_limit() or rate_sleeps >= 1:
                        print(
                            f"[model] {role}: all keys for '{provider}' ({_short_name(model)}) rate limited — "
                            f"advancing to next model in chain",
                            file=sys.stderr,
                        )
                        break
                    rate_sleeps += 1
                    tried_keys.clear()
                    print(
                        f"[model] {role}: all keys rate limited — backoff {wait:.0f}s "
                        f"(attempt {attempts}/{_MAX_ATTEMPTS})",
                        file=sys.stderr,
                    )
                    if _sleep_interruptible(wait):
                        break
                    continue
                if wait > 60:
                    print(
                        f"[model] {role}: {_short_name(model)} wait {wait}s too long "
                        f"— advancing to next model in fallback chain",
                        file=sys.stderr,
                    )
                    break
                print(
                    f"[model] {role}: {_short_name(model)} transient — "
                    f"waiting {wait}s before retry {attempts + 1}/{_MAX_ATTEMPTS}",
                    file=sys.stderr,
                )
                if _sleep_interruptible(wait):
                    break

    # All chain models failed or were unavailable — offline brain is the net.
    note = f"chain exhausted ({len(chain)} models): {'; '.join(errors)}"
    _log_model(role, "offline-brain", "offline", note)
    try:
        return _offline(prompt)
    except Exception as offline_err:
        return f"[{role.upper()} ERROR] chain exhausted / offline: {offline_err}"


def call_planner(prompt: str, temperature: float | None = None) -> str:
    """Call the planner model chain for planning and reasoning."""
    return _call_chain(PLANNER_CHAIN, "planner", prompt, temperature)


def call_repro(prompt: str, temperature: float | None = None) -> str:
    """Call the regression test model chain (e.g. DeepSeek-R1 Distill Llama 70B on Groq)."""
    return _call_chain(REPRO_CHAIN, "repro", prompt, temperature)


STRATEGY_FALLBACK_MODELS: dict[str, list[str]] = {
    "gemini/gemini-3.6-flash": ["gemini/gemini-3.5-flash", "gemini/gemini-3.5-flash-lite", "groq/openai/gpt-oss-120b", "groq/qwen/qwen3.8-27b"],
    "gemini/gemini-3.5-flash": ["gemini/gemini-3.6-flash", "gemini/gemini-3.5-flash-lite", "groq/openai/gpt-oss-120b", "groq/qwen/qwen3.8-27b"],
    "gemini/gemini-3.5-flash-lite": ["gemini/gemini-3.6-flash", "gemini/gemini-3.5-flash", "groq/openai/gpt-oss-120b", "groq/qwen/qwen3.8-27b"],
    "gemini/gemini-3.8-flash": ["gemini/gemini-3.6-flash", "gemini/gemini-3.5-flash-lite", "gemini/gemini-3.5-flash", "groq/openai/gpt-oss-120b"],
    "groq/openai/gpt-oss-120b": ["groq/qwen/qwen3.8-27b", "gemini/gemini-3.5-flash-lite", "gemini/gemini-3.6-flash"],
    "groq/qwen/qwen3.8-27b": ["groq/openai/gpt-oss-120b", "gemini/gemini-3.5-flash-lite", "gemini/gemini-3.6-flash"],
    "openai/isha-coder-7b-dpo": ["groq/qwen/qwen3.8-27b", "groq/openai/gpt-oss-120b", "gemini/gemini-3.5-flash-lite"],
}


def call_coder(
    prompt: str,
    temperature: float | None = None,
    model: str | None = None,
) -> str:
    """Call the coder model chain for patch generation.

    If ``model`` is specified, that model is tried first, followed by its
    dedicated fallback chain.
    """
    if model:
        fallbacks = STRATEGY_FALLBACK_MODELS.get(model, [m for m in CODER_CHAIN if m != model])
        chain = [model] + [m for m in fallbacks if m != model]
    else:
        chain = CODER_CHAIN
    return _call_chain(chain, "coder", prompt, temperature)


def offline_calls(since: int = 0) -> list:
    """Model-log entries where the deterministic offline brain answered.

    Used by the benchmark to tell "no live model could answer" (an API
    failure) apart from a genuine model response.
    """
    return [e for e in _model_log()[since:] if e.get("position") == "offline"]


def reset_provider_state() -> None:
    """Forget transient per-instance provider/key failures (keeps daily _dead_models)."""
    _dead_providers.clear()
    with _RATE_COOLDOWN_LOCK:
        _RATE_COOLDOWN.clear()
    reset_key_pools()


def clear_dead_models() -> None:
    """Clear session-scoped dead model registry (primarily for test isolation)."""
    _dead_models.clear()


_API_METRICS_LOCK = threading.Lock()
_API_METRICS: dict[str, object] = {
    "requests": 0,
    "ok": 0,
    "rate_limits": 0,
    "timeouts": 0,
    "errors": 0,
    "total_latency_s": 0.0,
    "max_latency_s": 0.0,
    "by_provider": {},
}


def _record_api_event(provider: str, kind: str, latency_s: float = 0.0) -> None:
    """Thread-safe API request/latency/rate-limit monitor."""
    lat = max(0.0, float(latency_s or 0.0))
    bucket = {
        "ok": "ok",
        "rate_limit": "rate_limits",
        "timeout": "timeouts",
    }.get(kind, "errors")
    with _API_METRICS_LOCK:
        _API_METRICS["requests"] = int(_API_METRICS["requests"]) + 1
        _API_METRICS[bucket] = int(_API_METRICS[bucket]) + 1
        _API_METRICS["total_latency_s"] = float(_API_METRICS["total_latency_s"]) + lat
        if lat > float(_API_METRICS["max_latency_s"]):
            _API_METRICS["max_latency_s"] = lat
        by_p = _API_METRICS["by_provider"]
        assert isinstance(by_p, dict)
        rec = by_p.setdefault(provider or "unknown", {"requests": 0, "ok": 0, "rate_limits": 0, "timeouts": 0, "errors": 0})
        rec["requests"] += 1
        rec[bucket] += 1


def get_api_metrics() -> dict:
    """Return a clean snapshot of API calls, rate limits, timeouts, and avg latency."""
    with _API_METRICS_LOCK:
        reqs = int(_API_METRICS["requests"])
        total_lat = float(_API_METRICS["total_latency_s"])
        return {
            "requests": reqs,
            "ok": int(_API_METRICS["ok"]),
            "rate_limits": int(_API_METRICS["rate_limits"]),
            "timeouts": int(_API_METRICS["timeouts"]),
            "errors": int(_API_METRICS["errors"]),
            "avg_latency_s": round(total_lat / reqs, 3) if reqs > 0 else 0.0,
            "max_latency_s": round(float(_API_METRICS["max_latency_s"]), 3),
            "by_provider": {k: dict(v) for k, v in dict(_API_METRICS["by_provider"]).items()},
        }


def reset_api_metrics() -> None:
    """Reset the API telemetry counters."""
    with _API_METRICS_LOCK:
        _API_METRICS.update({
            "requests": 0,
            "ok": 0,
            "rate_limits": 0,
            "timeouts": 0,
            "errors": 0,
            "total_latency_s": 0.0,
            "max_latency_s": 0.0,
            "by_provider": {},
        })


def provider_dead() -> list:
    """Providers currently marked unavailable for this session."""
    return sorted(_dead_providers)


def call_with_timeout(model: str, prompt: str, timeout: int = 60) -> str:
    """Low-level helper used by the dashboard and eval harness."""
    if litellm is None:
        return _offline(prompt)
    resp = litellm.completion(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        timeout=timeout,
    )
    return resp.choices[0].message.content or ""
