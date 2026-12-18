"""Tests for the generic OpenAI-compatible provider adapter."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app.config import (
    LLMProviderName,
    ProviderConfig,
    parse_provider_name,
    reset_settings,
)
from app.services import providers
from app.services.providers import (
    OpenAICompatibleProvider,
    ProviderUnavailableError,
    create_provider,
    get_provider,
    openai_compatible_chat_url,
)


def test_provider_aliases() -> None:
    assert parse_provider_name("openai") == LLMProviderName.openai_compatible
    assert parse_provider_name("openai-compatible") == LLMProviderName.openai_compatible
    assert parse_provider_name("local") == LLMProviderName.openai_compatible
    assert parse_provider_name("openai_compatible") == LLMProviderName.openai_compatible
    assert parse_provider_name("unknown") is None


@pytest.mark.parametrize(
    ("base", "expected"),
    [
        ("http://localhost:1234/v1", "http://localhost:1234/v1/chat/completions"),
        ("http://localhost:1234/v1/", "http://localhost:1234/v1/chat/completions"),
        ("http://localhost:8000", "http://localhost:8000/v1/chat/completions"),
        (
            "http://localhost:8080/chat/completions",
            "http://localhost:8080/chat/completions",
        ),
        (
            "http://host/openai/v1",
            "http://host/openai/v1/chat/completions",
        ),
    ],
)
def test_chat_url_building(base: str, expected: str) -> None:
    assert openai_compatible_chat_url(base) == expected


def test_empty_base_url_raises() -> None:
    with pytest.raises(ProviderUnavailableError):
        openai_compatible_chat_url("   ")
    config = ProviderConfig(
        provider=LLMProviderName.openai_compatible,
        model="local-model",
        base_url=None,
    )
    with pytest.raises(ProviderUnavailableError):
        create_provider(config)


def test_settings_env_aliases(monkeypatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_BASE_URL", "http://localhost:1234/v1")
    monkeypatch.setenv("OPENAI_MODEL", "qwen-test")
    monkeypatch.delenv("OPENAI_COMPATIBLE_BASE_URL", raising=False)
    monkeypatch.delenv("OPENAI_COMPATIBLE_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_COMPATIBLE_MODEL", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    settings = reset_settings()

    assert settings.llm_provider == LLMProviderName.openai_compatible
    config = settings.provider_config()
    assert config.provider == LLMProviderName.openai_compatible
    assert config.base_url == "http://localhost:1234/v1"
    assert config.model == "qwen-test"
    assert config.api_key is None
    assert not config.requires_api_key
    assert config.is_configured
    assert isinstance(get_provider(settings), OpenAICompatibleProvider)


def test_generate_json_calls_endpoint_and_parses(monkeypatch) -> None:
    captured: dict[str, Any] = {}

    async def fake_post_json(
        url: str,
        *,
        payload: dict[str, Any],
        headers: dict[str, str] | None,
        timeout_seconds: float,
        label: str,
    ) -> dict[str, Any]:
        captured.update(
            {
                "url": url,
                "payload": payload,
                "headers": headers,
                "timeout_seconds": timeout_seconds,
                "label": label,
            }
        )
        return {
            "choices": [
                {
                    "message": {
                        "content": '```json\n{"claims": [], "competitor_gaps": [], "positioning_angles": []}\n```'
                    }
                }
            ]
        }

    monkeypatch.setattr(providers, "_post_json", fake_post_json)
    config = ProviderConfig(
        provider=LLMProviderName.openai_compatible,
        model="local-model",
        base_url="http://localhost:1234/v1",
        api_key="secret",
        timeout_seconds=12.0,
    )
    provider = create_provider(config)
    result = asyncio.run(
        provider.generate_json("system prompt", "user prompt", "schema hint")
    )

    assert result == {
        "claims": [],
        "competitor_gaps": [],
        "positioning_angles": [],
    }
    assert captured["url"] == "http://localhost:1234/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer secret"
    assert captured["payload"]["model"] == "local-model"
    assert captured["payload"]["messages"][0]["role"] == "system"
    assert captured["payload"]["stream"] is False
    assert captured["label"] == "OpenAI-compatible"


def test_optional_key_omits_authorization_header(monkeypatch) -> None:
    captured: dict[str, Any] = {}

    async def fake_post_json(
        url: str,
        *,
        payload: dict[str, Any],
        headers: dict[str, str] | None,
        timeout_seconds: float,
        label: str,
    ) -> dict[str, Any]:
        captured["headers"] = headers
        return {
            "choices": [
                {"message": {"content": '{"claims": [], "competitor_gaps": [], "positioning_angles": []}'}}
            ]
        }

    monkeypatch.setattr(providers, "_post_json", fake_post_json)
    config = ProviderConfig(
        provider=LLMProviderName.openai_compatible,
        model="local-model",
        base_url="http://localhost:11434/v1",
        api_key=None,
    )
    provider = create_provider(config)
    asyncio.run(provider.generate_json("s", "u", "h"))
    assert "Authorization" not in captured["headers"]
