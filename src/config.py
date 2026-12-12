"""ISHA Configuration — Unified LiteLLM routing, fallback chains, and observability."""
from __future__ import annotations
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
from pathlib import Path
from dotenv import load_dotenv
warnings.filterwarnings("ignore")
for _logger_name in ("LiteLLM", "litellm", "httpx"):
    logging.getLogger(_logger_name).setLevel(logging.CRITICAL)
os.environ["LITELLM_LOG"] = "CRITICAL"
ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
AGENT_NAME = os.getenv("AGENT_NAME", "ISHA")
TARGET_REPO_PATH = os.getenv("TARGET_REPO_PATH", ".")
# Runtime Mode & Concurrency: cloud | hybrid | self-hosted
ISHA_MODE = os.getenv("ISHA_MODE", "cloud").strip().lower()
if ISHA_MODE not in {"cloud", "hybrid", "self-hosted"}:
    ISHA_MODE = "cloud"
ISHA_MODAL_VLLM_URL = os.getenv("ISHA_MODAL_VLLM_URL", "").strip()
ISHA_ENDPOINT_KEY = os.getenv("ISHA_ENDPOINT_KEY", "").strip()
MAX_IN_FLIGHT_CANDIDATES = int(os.getenv("ISHA_MAX_IN_FLIGHT_CANDIDATES", "3"))
if ISHA_MODE == "self-hosted" and not ISHA_MODAL_VLLM_URL:
    raise RuntimeError("ISHA_MODAL_VLLM_URL must be set when ISHA_MODE='self-hosted'")
def _parse_chain(primary_env: str, primary_default: str, fallbacks_env: str, fallbacks_default: str) -> list[str]:
    primary = os.getenv(primary_env, primary_default)
    fallbacks = [m.strip() for m in os.getenv(fallbacks_env, fallbacks_default).split(",") if m.strip()]
    return [primary] + fallbacks
_OR_FREE_CODER = "openrouter/nvidia/nemotron-3-ultra-550b-a55b:free"
_OR_PAID_CODERS = (
    ["openrouter/qwen/qwen3-coder", "openrouter/deepseek/deepseek-chat"]
    if os.getenv("ISHA_OPENROUTER_PAID", "0") == "1"
    else []
)
PLANNER_CHAIN = _parse_chain(
    "ISHA_PLANNER_MODEL", "gemini/gemini-4-hydrogen",
    "ISHA_PLANNER_FALLBACKS", f"groq/openai/gpt-oss-120b,gemini/gemini-3-flash-preview,gemini/gemini-3.6-flash,groq/qwen/qwen3.8-27b,{_OR_FREE_CODER}",
)
CODER_CHAIN = _parse_chain(
    "ISHA_CODER_MODEL", "gemini/gemini-4-hydrogen",
    "ISHA_CODER_FALLBACKS", f"groq/openai/gpt-oss-120b,gemini/gemini-3-flash-preview,gemini/gemini-3.6-flash,groq/qwen/qwen3.8-27b,{_OR_FREE_CODER}",
)
if _OR_PAID_CODERS and ISHA_MODE != "self-hosted":
    for _m in _OR_PAID_CODERS:
        if _m not in CODER_CHAIN:
            CODER_CHAIN.append(_m)
if (os.getenv("MISTRAL_API_KEYS") or os.getenv("MISTRAL_API_KEY")) and ISHA_MODE != "self-hosted":
    if "mistral/codestral-latest" not in CODER_CHAIN:
        CODER_CHAIN.append("mistral/codestral-latest")
LOCALIZER_CHAIN = _parse_chain(
    "ISHA_LOCALIZER_MODEL", "gemini/gemini-3.5-flash-lite",
    "ISHA_LOCALIZER_FALLBACKS", "gemini/gemini-3-flash-preview,gemini/gemini-3.6-flash,groq/qwen/qwen3.8-27b",
)
CRITIC_CHAIN = _parse_chain(
    "ISHA_CRITIC_MODEL", "gemini/gemini-4-hydrogen",
    "ISHA_CRITIC_FALLBACKS", "groq/openai/gpt-oss-120b,gemini/gemini-3-flash-preview,groq/qwen/qwen3.8-27b",
)
REPRO_CHAIN = _parse_chain(
    "ISHA_REPRO_MODEL", "groq/openai/gpt-oss-120b",
    "ISHA_REPRO_FALLBACKS", f"gemini/gemini-4-hydrogen,groq/qwen/qwen3.8-27b,gemini/gemini-3-flash-preview,{_OR_FREE_CODER}",
)
if ISHA_MODE == "self-hosted":
    _SELF_HOSTED_MODEL = "openai/isha-coder-7b-dpo"
    PLANNER_CHAIN = [_SELF_HOSTED_MODEL]
    CODER_CHAIN = [_SELF_HOSTED_MODEL]
    LOCALIZER_CHAIN = [_SELF_HOSTED_MODEL]
    CRITIC_CHAIN = [_SELF_HOSTED_MODEL]
    REPRO_CHAIN = [_SELF_HOSTED_MODEL]
    os.environ.setdefault("OPENAI_API_BASE", ISHA_MODAL_VLLM_URL)
    if ISHA_ENDPOINT_KEY:
        os.environ.setdefault("OPENAI_API_KEY", ISHA_ENDPOINT_KEY)
PLANNER_MODEL, CODER_MODEL, LOCALIZER_MODEL, CRITIC_MODEL, REPRO_MODEL = (
    PLANNER_CHAIN[0], CODER_CHAIN[0], LOCALIZER_CHAIN[0], CRITIC_CHAIN[0], REPRO_CHAIN[0]
)
PLANNER_FALLBACKS, CODER_FALLBACKS, REPRO_FALLBACKS = PLANNER_CHAIN[1:], CODER_CHAIN[1:], REPRO_CHAIN[1:]
CANDIDATE_1_MODEL = os.getenv("ISHA_CANDIDATE_1_MODEL", "groq/openai/gpt-oss-120b")
CANDIDATE_2_MODEL = os.getenv("ISHA_CANDIDATE_2_MODEL", "gemini/gemini-4-hydrogen")
CANDIDATE_3_MODEL = os.getenv(
    "ISHA_CANDIDATE_3_MODEL",
    "groq/qwen/qwen3.8-27b" if ISHA_MODE == "cloud" else "openai/isha-coder-7b-dpo",
)
DEFAULT_CANDIDATES = int(os.getenv("ISHA_CANDIDATES", "3"))
DEFAULT_IMPROVE_ROUNDS = int(os.getenv("ISHA_IMPROVE_ROUNDS", "3"))
DEFAULT_CONVERGENCE_DELTA = float(os.getenv("ISHA_CONVERGENCE_DELTA", "0.0"))
from src.key_pools import (  # noqa: E402, F401
    CEREBRAS_API_KEY, GOOGLE_API_KEY, GROQ_API_KEY, LLM_ENABLED, MISTRAL_API_KEY, OFFLINE_MODE,
    OPENROUTER_API_KEY, _cerebras_key_lock, _cerebras_key_pool, _check_and_reload_keys_from_env,
    _dead_gemini_keys, _dead_gemini_keys_by_model, _dead_groq_keys, _dead_groq_keys_by_model,
    _gemini_key_counter, _gemini_key_lock, _gemini_key_pool, _groq_key_counter, _groq_key_lock,
    _groq_key_death_time, _groq_key_pool, _key_death_time, _mistral_key_pool, _next_from_pool,
    _openrouter_key_lock, _openrouter_key_pool, _rotate_gemini_key, get_next_cerebras_key,
    get_next_gemini_key, get_next_groq_key, get_next_mistral_key, get_next_openrouter_key,
    mark_gemini_key_dead, mark_groq_key_dead, reset_key_pools,
)
try:
    import litellm
    litellm.suppress_debug_info = True
    litellm.set_verbose = False
    litellm.drop_params = True
    if os.getenv("ISHA_LITELLM_LANGFUSE", "0") == "1":
        litellm.success_callback = ["langfuse"]
        litellm.failure_callback = ["langfuse"]
except ImportError:
    litellm = None
# Transparent Model Usage Log
_tls = threading.local()
_events_tls = threading.local()
def _model_log() -> list:
    log = getattr(_tls, "model_log", None)
    if log is None:
        log = []
        _tls.model_log = log
    return log
def get_model_log() -> list:
    return list(_model_log())
def clear_model_log() -> None:
    _tls.model_log = []
def extend_model_log(entries: list) -> None:
    if entries:
        _model_log().extend(entries)
def _short_name(model: str) -> str:
    return model.split("/", 1)[1] if "/" in model else model
def _log_model(role: str, model: str, position: str, attempt: int = 1) -> None:
    _model_log().append({"role": role, "model": model, "position": position, "attempt": attempt, "thread": threading.current_thread().name})
    if os.getenv("ISHA_QUIET_MODEL_LOG", "0") != "1":
        sys.stderr.write(f"  [model] {role}: {_short_name(model)} ({position})\n")
def _offline(prompt: str, role: str = "coder") -> str:
    from src.tools.offline_brain import offline_coder, offline_planner, offline_regressor
    if role == "planner":
        return offline_planner(prompt)
    if role == "repro":
        return offline_regressor(prompt)
    return offline_coder(prompt)
def _call_event(role: str, model: str = "", provider: str = "", outcome: str = "", detail: str = "", **fields) -> None:
    ev = {"t": round(time.time(), 3), "role": role, "model": model, "provider": provider, "outcome": outcome, "detail": detail, **fields}
    buf = getattr(_events_tls, "call_events", None)
    if buf is None:
        buf = []
        _events_tls.call_events = buf
    buf.append(ev)
    sink = getattr(_events_tls, "call_event_sink", None)
    if sink is not None:
        try:
            sink(ev)
        except Exception:
            pass
def get_call_events() -> list:
    return list(getattr(_events_tls, "call_events", None) or [])
def reset_call_events() -> None:
    _events_tls.call_events = []
    _events_tls.ok_seen = False
def set_call_event_sink(sink) -> None:
    _events_tls.call_event_sink = sink
def get_call_event_sink():
    return getattr(_events_tls, "call_event_sink", None)
def set_cancel_event(ev) -> None:
    _events_tls.cancel_event = ev
def get_cancel_event():
    return getattr(_events_tls, "cancel_event", None)
def is_cancelled() -> bool:
    ev = getattr(_events_tls, "cancel_event", None)
    return bool(ev is not None and ev.is_set())
def set_attempt_deadline(seconds: float | None) -> None:
    _events_tls.attempt_deadline = (time.monotonic() + float(seconds)) if seconds is not None else None
def _attempt_deadline_hit() -> bool:
    d = getattr(_events_tls, "attempt_deadline", None)
    return d is not None and time.monotonic() >= d
def _sleep_interruptible(seconds: float) -> bool:
    ev = getattr(_events_tls, "cancel_event", None)
    if ev is not None:
        return bool(ev.wait(timeout=max(0.0, seconds)))
    time.sleep(max(0.0, seconds))
    return False
# Provider Health, Rate-Limits, Pacing & Cache
_AUTH_FATAL_TYPES = ("AuthenticationError", "PermissionDeniedError")
_MODEL_FATAL_TYPES = ("NotFoundError", "BadRequestError")
_QUOTA_HINTS = ("resource_exhausted", "quota", "insufficient_quota", "billing", "exceeded your current quota")
_PAYMENT_HINTS = ("402", "payment required", "insufficient credits", "more credits", "requires more credits", "credit balance")
_RETRYABLE_HINTS = ("429", "rate_limit", "rate limit", "too many requests", "timeout", "timed out", "502", "503", "504", "overloaded", "unavailable", "connection")
_RATE_LIMIT_HINTS = ("429", "rate_limit", "rate limit", "too many requests", "tpm", "rpm", "requests per minute", "tokens per minute")
_MAX_ATTEMPTS = int(os.getenv("ISHA_MODEL_MAX_ATTEMPTS", "2"))
_BACKOFF_SECONDS = float(os.getenv("ISHA_MODEL_BACKOFF_S", "2.0"))
_PROVIDER_COOLDOWN_S = float(os.getenv("ISHA_RATE_COOLDOWN_S", "12.0"))
_MIN_PROVIDER_INTERVAL_S = float(os.getenv("ISHA_MIN_PROVIDER_INTERVAL_S", "0.5"))
_dead_providers: set[str] = set()
_dead_models: set[str] = set()
_RATE_COOLDOWN: dict[str, float] = {}
_RATE_COOLDOWN_LOCK = threading.Lock()
_LAST_CALL_TS: dict[str, float] = {}
_LAST_CALL_LOCK = threading.Lock()
LLM_CACHE_DIR = ROOT / "data" / "llm_cache"
LLM_CACHE_ENABLED = os.getenv("ISHA_LLM_CACHE", "0") == "1"
def _provider(model: str) -> str:
    return model.split("/", 1)[0] if "/" in model else model
def _is_rate_limit(exc: Exception) -> bool:
    msg = str(exc).lower()
    return type(exc).__name__ == "RateLimitError" or any(h in msg for h in _RATE_LIMIT_HINTS)
def _is_payment_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(h in msg for h in _PAYMENT_HINTS)
def _quota_fatal(exc: Exception) -> bool:
    msg = str(exc).lower()
    if _is_rate_limit(exc):
        return False
    return any(h in msg for h in _QUOTA_HINTS)
def _provider_fatal(exc: Exception) -> bool:
    msg = str(exc).lower()
    return type(exc).__name__ in _AUTH_FATAL_TYPES or "missing cred" in msg or _quota_fatal(exc)
def _model_fatal(exc: Exception) -> bool:
    return type(exc).__name__ in _MODEL_FATAL_TYPES
def _retryable(exc: Exception) -> bool:
    msg = str(exc).lower()
    return type(exc).__name__ in ("RateLimitError", "Timeout", "APITimeoutError", "ServiceUnavailableError") or any(h in msg for h in _RETRYABLE_HINTS)
def _note_rate_limit(provider: str, wait_s: float = _PROVIDER_COOLDOWN_S, model: str | None = None) -> None:
    key = model or provider
    until = time.monotonic() + max(0.0, wait_s)
    with _RATE_COOLDOWN_LOCK:
        if until > _RATE_COOLDOWN.get(key, 0.0):
            _RATE_COOLDOWN[key] = until
def _cooldown_remaining(provider: str, model: str | None = None) -> float:
    with _RATE_COOLDOWN_LOCK:
        now = time.monotonic()
        rem_p = max(0.0, _RATE_COOLDOWN.get(provider, 0.0) - now)
        rem_m = max(0.0, _RATE_COOLDOWN.get(model, 0.0) - now) if model else 0.0
        return max(rem_p, rem_m)
def _pace_provider(provider: str) -> None:
    if _MIN_PROVIDER_INTERVAL_S <= 0:
        return
    with _LAST_CALL_LOCK:
        now = time.monotonic()
        wait = _MIN_PROVIDER_INTERVAL_S - (now - _LAST_CALL_TS.get(provider, 0.0))
        if wait > 0:
            _LAST_CALL_TS[provider] = now + wait
        else:
            _LAST_CALL_TS[provider] = now
    if wait > 0:
        _sleep_interruptible(wait)
def _cache_key(model: str, prompt: str, temperature: float | None) -> str:
    return hashlib.sha256(f"{model}|{temperature}|{prompt}".encode("utf-8")).hexdigest()
def _get_cached_llm(model: str, prompt: str, temperature: float | None) -> str | None:
    if not LLM_CACHE_ENABLED:
        return None
    p = LLM_CACHE_DIR / f"{_cache_key(model, prompt, temperature)}.json"
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8")).get("text")
    except Exception:
        return None
def _set_cached_llm(model: str, prompt: str, temperature: float | None, text: str) -> None:
    if not LLM_CACHE_ENABLED or not text:
        return
    try:
        LLM_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        p = LLM_CACHE_DIR / f"{_cache_key(model, prompt, temperature)}.json"
        p.write_text(json.dumps({"model": model, "text": text}), encoding="utf-8")
    except Exception:
        pass
# ── API Metrics & Cost Tracking ────────────────────────────────────────────
_API_METRICS_LOCK = threading.Lock()
_API_METRICS: dict[str, object] = {
    "requests": 0, "ok": 0, "rate_limits": 0, "timeouts": 0, "errors": 0,
    "total_latency_s": 0.0, "max_latency_s": 0.0,
    "total_cost_usd": 0.0, "prompt_tokens": 0, "completion_tokens": 0,
    "by_provider": {},
}
def _record_api_event(
    provider: str,
    kind: str,
    latency_s: float = 0.0,
    cost_usd: float = 0.0,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
) -> None:
    lat = max(0.0, float(latency_s or 0.0))
    bucket = {"ok": "ok", "rate_limit": "rate_limits", "timeout": "timeouts"}.get(kind, "errors")
    with _API_METRICS_LOCK:
        _API_METRICS["requests"] = int(_API_METRICS["requests"]) + 1
        _API_METRICS[bucket] = int(_API_METRICS[bucket]) + 1
        _API_METRICS["total_latency_s"] = float(_API_METRICS["total_latency_s"]) + lat
        _API_METRICS["total_cost_usd"] = float(_API_METRICS["total_cost_usd"]) + max(0.0, float(cost_usd or 0.0))
        _API_METRICS["prompt_tokens"] = int(_API_METRICS["prompt_tokens"]) + int(prompt_tokens or 0)
        _API_METRICS["completion_tokens"] = int(_API_METRICS["completion_tokens"]) + int(completion_tokens or 0)
        if lat > float(_API_METRICS["max_latency_s"]):
            _API_METRICS["max_latency_s"] = lat
        by_p = _API_METRICS["by_provider"]
        assert isinstance(by_p, dict)
        rec = by_p.setdefault(provider or "unknown", {"requests": 0, "ok": 0, "rate_limits": 0, "timeouts": 0, "errors": 0})
        rec["requests"] += 1
        rec[bucket] += 1
def get_api_metrics() -> dict:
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
            "total_cost_usd": round(float(_API_METRICS["total_cost_usd"]), 6),
            "prompt_tokens": int(_API_METRICS["prompt_tokens"]),
            "completion_tokens": int(_API_METRICS["completion_tokens"]),
            "by_provider": {k: dict(v) for k, v in dict(_API_METRICS["by_provider"]).items()},
        }
def reset_api_metrics() -> None:
    with _API_METRICS_LOCK:
        _API_METRICS.update({
            "requests": 0, "ok": 0, "rate_limits": 0, "timeouts": 0, "errors": 0,
            "total_latency_s": 0.0, "max_latency_s": 0.0,
            "total_cost_usd": 0.0, "prompt_tokens": 0, "completion_tokens": 0,
            "by_provider": {},
        })
# ── Core LiteLLM Chain Execution ───────────────────────────────────────────
def _call_chain(chain: list[str], role: str, prompt: str, temperature: float | None = None) -> str:
    if litellm is None or OFFLINE_MODE:
        _log_model(role, "offline_brain", "offline", 1)
        return _offline(prompt, role)
    timeout = int(os.getenv("ISHA_MODEL_TIMEOUT", "60"))
    for idx, model in enumerate(chain):
        if is_cancelled() or _attempt_deadline_hit():
            break
        prov = _provider(model)
        if prov in _dead_providers or model in _dead_models:
            continue
        cached = _get_cached_llm(model, prompt, temperature)
        if cached is not None:
            _log_model(role, model, "primary" if idx == 0 else f"fallback-{idx}", 1)
            return cached
        if (prov == "openrouter" and not get_next_openrouter_key() and not os.getenv("OPENROUTER_API_KEY")) or (prov == "mistral" and not get_next_mistral_key() and not os.getenv("MISTRAL_API_KEY")):
            continue
        cd = _cooldown_remaining(prov, model)
        if cd > 0:
            _sleep_interruptible(min(cd, 2.0))
        max_attempts = max(_MAX_ATTEMPTS, min(len(_gemini_key_pool), 6)) if prov == "gemini" and len(_gemini_key_pool) > 1 else (max(_MAX_ATTEMPTS, min(len(_groq_key_pool), 4)) if prov == "groq" and len(_groq_key_pool) > 1 else _MAX_ATTEMPTS)
        for attempt in range(1, max_attempts + 1):
            if is_cancelled() or _attempt_deadline_hit():
                break
            _pace_provider(prov)
            kwargs: dict = {"model": model, "messages": [{"role": "user", "content": prompt}], "timeout": timeout}
            if temperature is not None:
                kwargs["temperature"] = temperature
            used_key = (
                get_next_gemini_key(model) if prov == "gemini"
                else get_next_groq_key(model) if prov == "groq"
                else get_next_openrouter_key() if prov == "openrouter"
                else get_next_cerebras_key() if prov == "cerebras"
                else get_next_mistral_key() if prov == "mistral"
                else None
            )
            if used_key:
                kwargs["api_key"] = used_key
            t0 = time.monotonic()
            try:
                _call_event(role, model, prov, "start", f"attempt={attempt}")
                resp = litellm.completion(**kwargs)
                text = (resp.choices[0].message.content or "") if resp and resp.choices else ""
                if not text.strip():
                    raise RuntimeError("Empty LLM response")
                cost = 0.0
                try:
                    cost = float(litellm.completion_cost(completion_response=resp) or 0.0)
                except Exception:
                    cost = 0.0
                usage = getattr(resp, "usage", None)
                ptok = int(getattr(usage, "prompt_tokens", 0) or 0) if usage else 0
                ctok = int(getattr(usage, "completion_tokens", 0) or 0) if usage else 0
                _record_api_event(prov, "ok", time.monotonic() - t0, cost, ptok, ctok)
                _set_cached_llm(model, prompt, temperature, text)
                _log_model(role, model, "primary" if idx == 0 else f"fallback-{idx}", attempt)
                _call_event(role, model, prov, "ok", f"attempt={attempt}", cost_usd=cost)
                _events_tls.ok_seen = True
                return text
            except Exception as exc:
                lat = time.monotonic() - t0
                kind = "rate_limit" if _is_rate_limit(exc) else ("timeout" if "timeout" in str(exc).lower() else "error")
                _record_api_event(prov, kind, lat)
                _call_event(role, model, prov, kind, str(exc)[:160], attempt=attempt)
                if _is_payment_error(exc):
                    _dead_models.add(model)
                    break
                if prov == "gemini" and used_key and (_is_rate_limit(exc) or _quota_fatal(exc) or "503" in str(exc) or "high demand" in str(exc).lower() or "overloaded" in str(exc).lower()):
                    if mark_gemini_key_dead(used_key, model=model):
                        continue
                    _note_rate_limit(prov, model=model)
                    break
                if prov == "groq" and used_key and (_is_rate_limit(exc) or _quota_fatal(exc)):
                    if mark_groq_key_dead(used_key, model=model):
                        continue
                    _note_rate_limit(prov, model=model)
                    break
                if _is_rate_limit(exc):
                    _note_rate_limit(prov, model=model)
                if _provider_fatal(exc):
                    _dead_providers.add(prov)
                    break
                if _model_fatal(exc) or "404" in str(exc):
                    _dead_models.add(model)
                    break
                if not _retryable(exc) or attempt >= max_attempts:
                    break
                _sleep_interruptible(_BACKOFF_SECONDS * attempt)
    _log_model(role, "offline_brain", "offline", 1)
    return _offline(prompt, role)
def call_planner(prompt: str, temperature: float | None = None) -> str:
    return _call_chain(PLANNER_CHAIN, "planner", prompt, temperature)
def call_repro(prompt: str, temperature: float | None = None) -> str:
    return _call_chain(REPRO_CHAIN, "repro", prompt, temperature)
STRATEGY_FALLBACK_MODELS: dict[str, list[str]] = {
    "gemini/gemini-4-hydrogen": ["groq/openai/gpt-oss-120b", "gemini/gemini-3-flash-preview", "gemini/gemini-3.6-flash", "groq/qwen/qwen3.8-27b", _OR_FREE_CODER, *_OR_PAID_CODERS],
    "gemini/gemini-3-flash-preview": ["gemini/gemini-4-hydrogen", "groq/openai/gpt-oss-120b", "gemini/gemini-3.6-flash", "groq/qwen/qwen3.8-27b", _OR_FREE_CODER, *_OR_PAID_CODERS],
    "gemini/gemini-3.6-flash": ["gemini/gemini-4-hydrogen", "groq/openai/gpt-oss-120b", "gemini/gemini-3-flash-preview", "groq/qwen/qwen3.8-27b", _OR_FREE_CODER, *_OR_PAID_CODERS],
    "gemini/gemini-3.5-flash": ["gemini/gemini-4-hydrogen", "groq/openai/gpt-oss-120b", "gemini/gemini-3-flash-preview", "groq/qwen/qwen3.8-27b", _OR_FREE_CODER, *_OR_PAID_CODERS],
    "gemini/gemini-3.8-flash": ["gemini/gemini-4-hydrogen", "groq/openai/gpt-oss-120b", "gemini/gemini-3-flash-preview", _OR_FREE_CODER, *_OR_PAID_CODERS],
    "groq/openai/gpt-oss-120b": ["gemini/gemini-4-hydrogen", "gemini/gemini-3-flash-preview", "groq/qwen/qwen3.8-27b", _OR_FREE_CODER, *_OR_PAID_CODERS],
    "groq/qwen/qwen3.8-27b": ["gemini/gemini-4-hydrogen", "groq/openai/gpt-oss-120b", "gemini/gemini-3-flash-preview", _OR_FREE_CODER, *_OR_PAID_CODERS],
    "openai/isha-coder-7b-dpo": ["gemini/gemini-4-hydrogen", "groq/openai/gpt-oss-120b", "groq/qwen/qwen3.8-27b", _OR_FREE_CODER],
}
def call_coder(prompt: str, temperature: float | None = None, model: str | None = None) -> str:
    if model:
        fallbacks = STRATEGY_FALLBACK_MODELS.get(model, [m for m in CODER_CHAIN if m != model])
        chain = [model] + [m for m in fallbacks if m != model]
    else:
        chain = CODER_CHAIN
    return _call_chain(chain, "coder", prompt, temperature)
def offline_calls(since: int = 0) -> list:
    return [e for e in _model_log()[since:] if e.get("position") == "offline"]
def reset_provider_state() -> None:
    _dead_providers.clear()
    with _RATE_COOLDOWN_LOCK:
        _RATE_COOLDOWN.clear()
    reset_key_pools()
def clear_dead_models() -> None:
    _dead_models.clear()
def provider_dead() -> list[str]:
    return sorted(_dead_providers)
def call_with_timeout(model: str, prompt: str, timeout: int = 60) -> str:
    if litellm is None:
        return _offline(prompt)
    resp = litellm.completion(model=model, messages=[{"role": "user", "content": prompt}], timeout=timeout)
    return resp.choices[0].message.content or ""
