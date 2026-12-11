"""Tests for unified LiteLLM router config in src/config.py."""

import importlib
import pytest


def _reload_config(monkeypatch, **env):
    import src.config as config
    for k in ("ISHA_MODE", "ISHA_MODAL_VLLM_URL", "ISHA_ENDPOINT_KEY", "ISHA_MAX_IN_FLIGHT_CANDIDATES"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, str(v))
    return importlib.reload(config)


def test_cloud_default_and_invalid_mode_fallback(monkeypatch):
    cfg = _reload_config(monkeypatch)
    assert cfg.ISHA_MODE == "cloud"
    assert cfg.ISHA_MODAL_VLLM_URL == ""
    assert cfg.ISHA_ENDPOINT_KEY == ""
    assert cfg.MAX_IN_FLIGHT_CANDIDATES == 3

    cfg = _reload_config(monkeypatch, ISHA_MODE="invalid-mode")
    assert cfg.ISHA_MODE == "cloud"

    cfg = _reload_config(monkeypatch, ISHA_MODE="hybrid", ISHA_MAX_IN_FLIGHT_CANDIDATES="5")
    assert cfg.ISHA_MODE == "hybrid"
    assert cfg.MAX_IN_FLIGHT_CANDIDATES == 5

    _reload_config(monkeypatch)


def test_self_hosted_requires_modal_url(monkeypatch):
    with pytest.raises(RuntimeError, match="ISHA_MODAL_VLLM_URL"):
        _reload_config(monkeypatch, ISHA_MODE="self-hosted")

    cfg = _reload_config(
        monkeypatch,
        ISHA_MODE="self-hosted",
        ISHA_MODAL_VLLM_URL="https://example.test/v1",
    )
    assert cfg.ISHA_MODE == "self-hosted"
    assert cfg.PLANNER_CHAIN == ["openai/isha-coder-7b-dpo"]

    _reload_config(monkeypatch)


def test_api_metrics_cost_and_token_tracking(monkeypatch):
    cfg = _reload_config(monkeypatch)
    cfg.reset_api_metrics()
    cfg._record_api_event("groq", "ok", latency_s=0.5, cost_usd=0.0012, prompt_tokens=100, completion_tokens=50)
    m = cfg.get_api_metrics()
    assert m["requests"] == 1
    assert m["ok"] == 1
    assert m["total_cost_usd"] == pytest.approx(0.0012)
    assert m["prompt_tokens"] == 100
    assert m["completion_tokens"] == 50
    cfg.reset_api_metrics()
