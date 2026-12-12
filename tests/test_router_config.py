"""Tests for unified LiteLLM router config in src/config.py."""

import importlib
import pytest


def _reload_config(monkeypatch, **env):
    import dotenv
    import src.config as config

    monkeypatch.setattr(dotenv, "load_dotenv", lambda *a, **kw: False)
    for k in (
        "ISHA_MODE", "ISHA_MODAL_VLLM_URL", "ISHA_ENDPOINT_KEY", "ISHA_MAX_IN_FLIGHT_CANDIDATES",
        "ISHA_OPENROUTER_PAID", "ISHA_CODER_MODEL", "ISHA_CODER_FALLBACKS",
        "ISHA_PLANNER_MODEL", "ISHA_PLANNER_FALLBACKS", "ISHA_LOCALIZER_MODEL",
        "ISHA_LOCALIZER_FALLBACKS", "ISHA_CRITIC_MODEL", "ISHA_CRITIC_FALLBACKS",
        "ISHA_REPRO_MODEL", "ISHA_REPRO_FALLBACKS", "MISTRAL_API_KEY", "MISTRAL_API_KEYS",
    ):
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


def test_coder_chain_excludes_flash_lite_and_supports_paid_openrouter(monkeypatch):
    cfg = _reload_config(monkeypatch)
    assert "gemini/gemini-3.5-flash-lite" not in cfg.CODER_CHAIN
    for fb_list in cfg.STRATEGY_FALLBACK_MODELS.values():
        assert "gemini/gemini-3.5-flash-lite" not in fb_list
    assert cfg.LOCALIZER_MODEL == "gemini/gemini-3.5-flash-lite"
    assert cfg.CODER_CHAIN[0] == "gemini/gemini-4-hydrogen"
    assert "gemini/gemini-3-flash-preview" in cfg.CODER_CHAIN
    assert "openrouter/nvidia/nemotron-3-ultra-550b-a55b:free" in cfg.CODER_CHAIN
    assert "openrouter/qwen/qwen3-coder" not in cfg.CODER_CHAIN
    assert "openrouter/deepseek/deepseek-chat" not in cfg.CODER_CHAIN

    cfg = _reload_config(monkeypatch, ISHA_OPENROUTER_PAID="1")
    assert "openrouter/qwen/qwen3-coder" in cfg.CODER_CHAIN
    assert "openrouter/deepseek/deepseek-chat" in cfg.CODER_CHAIN

    cfg = _reload_config(monkeypatch, MISTRAL_API_KEY="test-m")
    assert "mistral/codestral-latest" in cfg.CODER_CHAIN

    _reload_config(monkeypatch)


def test_402_marks_only_model_dead_and_rotates_gemini_keys(monkeypatch):
    from types import SimpleNamespace
    import src.key_pools as kp

    cfg = _reload_config(monkeypatch)
    cfg.reset_provider_state()
    cfg.clear_dead_models()
    monkeypatch.setattr(cfg, "OFFLINE_MODE", False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-key-1")
    monkeypatch.setattr(kp, "_openrouter_key_pool", ["or-key-1"])
    monkeypatch.setattr(cfg, "_openrouter_key_pool", ["or-key-1"])
    monkeypatch.setattr(kp, "_gemini_key_pool", ["gem-key-1", "gem-key-2"])
    monkeypatch.setattr(cfg, "_gemini_key_pool", ["gem-key-1", "gem-key-2"])

    def fake_or_completion(**kwargs):
        if kwargs["model"] == "openrouter/qwen/qwen3-coder":
            raise Exception("402 Payment Required: insufficient credits")
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="ok-from-free"))],
            usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1),
        )

    monkeypatch.setattr(cfg.litellm, "completion", fake_or_completion)
    out = cfg._call_chain(
        ["openrouter/qwen/qwen3-coder", "openrouter/nvidia/nemotron-3-ultra-550b-a55b:free"],
        "coder",
        "fix bug",
    )
    assert out == "ok-from-free"
    assert "openrouter/qwen/qwen3-coder" in cfg._dead_models
    assert "openrouter" not in cfg._dead_providers

    seen_keys = []

    def fake_gem_completion(**kwargs):
        seen_keys.append(kwargs.get("api_key"))
        if len(seen_keys) == 1:
            raise Exception("503 This model is currently experiencing high demand")
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="ok-from-key2"))],
            usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1),
        )

    monkeypatch.setattr(cfg.litellm, "completion", fake_gem_completion)
    out_gem = cfg._call_chain(["gemini/gemini-4-hydrogen"], "coder", "fix bug")
    assert out_gem == "ok-from-key2"
    assert len(seen_keys) == 2
    assert seen_keys[0] != seen_keys[1]
    assert "gemini" not in cfg._dead_providers
    cfg.reset_provider_state()
    cfg.clear_dead_models()
