"""Swappable JSON-producing LLM providers for Redline GTM Stage 2 extraction.

Each adapter implements ``LLMProvider.generate_json(system_prompt, user_prompt,
schema_hint) -> dict``. Adapters never compute scores and never decide whether
quotes are valid: the extractor validates the returned JSON with Pydantic and
``citation_guard`` before anything reaches the UI.

Adapters
--------
- ``GeminiProvider``: google-genai SDK with
  ``response_mime_type="application/json"`` (default provider).
- ``GroqProvider``: OpenAI-compatible chat completions over httpx.
- ``OllamaProvider``: local Ollama ``/api/chat`` with ``format="json"`` over
  httpx.
- ``OpenAICompatibleProvider``: any OpenAI-style ``/chat/completions`` endpoint
  (LM Studio, vLLM, llama.cpp, Ollama ``/v1``, etc.) over httpx.
- ``DeterministicHeuristicProvider``: offline, deterministic extraction with no
  network or paid APIs. Used for ``LLM_PROVIDER=heuristic|demo`` and as the
  fallback whenever a remote provider is unconfigured or fails.

``get_provider(settings=None, provider=None)`` always returns a usable
provider. Missing credentials or an importable optional dependency produce a
``DeterministicHeuristicProvider`` carrying ``fallback_from`` and
``fallback_reason`` so the caller can record a ``llm_fallback_heuristic``
``ValidationIssue``.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Protocol, runtime_checkable

import httpx

from ..config import (
    LLMProviderName,
    ProviderConfig,
    Settings,
    get_settings,
    parse_provider_name,
)

logger = logging.getLogger(__name__)

GROQ_CHAT_COMPLETIONS_URL = "https://api.groq.com/openai/v1/chat/completions"
DEFAULT_OLLAMA_BASE_URL = "http://localhost:11434"

#: Markers wrapping the structured chunk context inside the LLM user prompt.
#: ``DeterministicHeuristicProvider`` reads this block back as JSON instead of
#: re-parsing prose, so the offline provider honours the same interface.
EXTRACTION_CONTEXT_OPEN = "<extraction_context>"
EXTRACTION_CONTEXT_CLOSE = "</extraction_context>"

_MARKDOWN_FENCE_START_RE = re.compile(r"^```(?:[A-Za-z0-9_-]+)?\s*")
_MARKDOWN_FENCE_END_RE = re.compile(r"\s*```$")


class LLMProviderError(RuntimeError):
    """Raised when an adapter cannot return a valid JSON object."""


class ProviderUnavailableError(LLMProviderError):
    """Raised when an adapter's credentials or optional dependency are missing."""


@runtime_checkable
class LLMProvider(Protocol):
    """Structural interface for Stage 2 JSON-producing provider adapters."""

    name: str

    async def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        schema_hint: str,
    ) -> dict[str, Any]:
        """Return a JSON object matching the extractor's schema hint."""
        ...


def _short_error(exc: BaseException) -> str:
    text = str(exc).strip() or exc.__class__.__name__
    return text[:300]


def parse_json_response(text: str) -> dict[str, Any]:
    """Parse a provider text response into a JSON object.

    Tolerates optional Markdown code fences and leading/trailing prose around
    a single top-level object. Raises ``LLMProviderError`` when no JSON object
    can be recovered.
    """
    if not isinstance(text, str) or not text.strip():
        raise LLMProviderError("Provider returned an empty response.")
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = _MARKDOWN_FENCE_START_RE.sub("", cleaned)
        cleaned = _MARKDOWN_FENCE_END_RE.sub("", cleaned).strip()
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as first_error:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start == -1 or end <= start:
            raise LLMProviderError(
                "Provider response was not valid JSON: "
                f"{_short_error(first_error)}"
            ) from first_error
        try:
            parsed = json.loads(cleaned[start : end + 1])
        except json.JSONDecodeError as exc:
            raise LLMProviderError(
                f"Provider response was not valid JSON: {_short_error(exc)}"
            ) from exc
    if not isinstance(parsed, dict):
        raise LLMProviderError("Provider JSON response must be an object.")
    return parsed


async def _post_json(
    url: str,
    *,
    payload: dict[str, Any],
    headers: dict[str, str] | None,
    timeout_seconds: float,
    label: str,
) -> dict[str, Any]:
    """POST ``payload`` and return the decoded JSON object, wrapping errors."""
    try:
        async with httpx.AsyncClient(timeout=timeout_seconds) as client:
            response = await client.post(url, headers=headers, json=payload)
            response.raise_for_status()
            data = response.json()
    except httpx.HTTPStatusError as exc:
        raise LLMProviderError(
            f"{label} request failed with HTTP {exc.response.status_code}: "
            f"{_short_error(exc)}"
        ) from exc
    except httpx.HTTPError as exc:
        raise LLMProviderError(f"{label} request failed: {_short_error(exc)}") from exc
    except ValueError as exc:
        raise LLMProviderError(
            f"{label} returned a non-JSON HTTP body: {_short_error(exc)}"
        ) from exc
    if not isinstance(data, dict):
        raise LLMProviderError(f"{label} returned a non-object JSON response.")
    return data


class GeminiProvider:
    """Gemini adapter backed by the optional ``google-genai`` package."""

    name: str = LLMProviderName.gemini.value

    def __init__(self, config: ProviderConfig, *, genai_module: Any, types_module: Any):
        self.config = config
        self._genai = genai_module
        self._types = types_module

    async def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        schema_hint: str,
    ) -> dict[str, Any]:
        try:
            client = self._genai.Client(api_key=self.config.api_key)
            response = await client.aio.models.generate_content(
                model=self.config.model,
                contents=user_prompt,
                config=self._types.GenerateContentConfig(
                    system_instruction=f"{system_prompt}\n\n{schema_hint}",
                    response_mime_type="application/json",
                    temperature=0.1,
                ),
            )
        except Exception as exc:
            raise LLMProviderError(
                f"Gemini request failed: {_short_error(exc)}"
            ) from exc
        text = getattr(response, "text", None)
        if not text or not str(text).strip():
            raise LLMProviderError("Gemini returned an empty response.")
        return parse_json_response(str(text))


class GroqProvider:
    """Groq adapter using OpenAI-compatible chat completions over httpx."""

    name: str = LLMProviderName.groq.value

    def __init__(self, config: ProviderConfig):
        self.config = config

    async def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        schema_hint: str,
    ) -> dict[str, Any]:
        if not self.config.api_key:
            raise LLMProviderError("GROQ_API_KEY is not configured.")
        payload = {
            "model": self.config.model,
            "messages": [
                {
                    "role": "system",
                    "content": f"{system_prompt}\n\n{schema_hint}",
                },
                {"role": "user", "content": user_prompt},
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0.1,
        }
        headers = {
            "Authorization": f"Bearer {self.config.api_key}",
            "Content-Type": "application/json",
        }
        data = await _post_json(
            GROQ_CHAT_COMPLETIONS_URL,
            payload=payload,
            headers=headers,
            timeout_seconds=self.config.timeout_seconds,
            label="Groq",
        )
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMProviderError(
                "Groq response is missing choices[0].message.content."
            ) from exc
        return parse_json_response(str(content))


class OllamaProvider:
    """Local Ollama adapter using ``/api/chat`` with JSON output mode."""

    name: str = LLMProviderName.ollama.value

    def __init__(self, config: ProviderConfig):
        self.config = config

    async def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        schema_hint: str,
    ) -> dict[str, Any]:
        base_url = (self.config.base_url or DEFAULT_OLLAMA_BASE_URL).rstrip("/")
        payload = {
            "model": self.config.model,
            "messages": [
                {
                    "role": "system",
                    "content": f"{system_prompt}\n\n{schema_hint}",
                },
                {"role": "user", "content": user_prompt},
            ],
            "stream": False,
            "format": "json",
            "options": {"temperature": 0.1},
        }
        data = await _post_json(
            f"{base_url}/api/chat",
            payload=payload,
            headers=None,
            timeout_seconds=self.config.timeout_seconds,
            label="Ollama",
        )
        message = data.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if content is None:
            # Tolerate generate-style payloads from compatible endpoints.
            content = data.get("response")
        if not content or not str(content).strip():
            raise LLMProviderError("Ollama response is missing message.content.")
        return parse_json_response(str(content))


def openai_compatible_chat_url(base_url: str) -> str:
    """Build the ``/chat/completions`` URL for an OpenAI-compatible base URL.

    Accepts ``http://host:port``, ``http://host:port/v1``, a direct
    ``.../chat/completions`` URL, or a custom path such as ``/openai/v1``.
    """
    base = (base_url or "").strip().rstrip("/")
    if not base:
        raise ProviderUnavailableError(
            "OPENAI_COMPATIBLE_BASE_URL is not configured."
        )
    if base.endswith("/chat/completions"):
        return base
    if base.endswith("/v1"):
        return f"{base}/chat/completions"
    path = base.split("://", 1)[-1]
    if "/" not in path:
        return f"{base}/v1/chat/completions"
    return f"{base}/chat/completions"


class OpenAICompatibleProvider:
    """Generic OpenAI-style ``/chat/completions`` adapter.

    Works with local or hosted endpoints (LM Studio, vLLM, llama.cpp, Ollama
    ``/v1``, etc.). The API key is optional for local endpoints.
    """

    name: str = LLMProviderName.openai_compatible.value

    def __init__(self, config: ProviderConfig):
        self.config = config

    async def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        schema_hint: str,
    ) -> dict[str, Any]:
        url = openai_compatible_chat_url(self.config.base_url or "")
        payload = {
            "model": self.config.model,
            "messages": [
                {
                    "role": "system",
                    "content": f"{system_prompt}\n\n{schema_hint}",
                },
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.1,
            "stream": False,
        }
        headers = {"Content-Type": "application/json"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        data = await _post_json(
            url,
            payload=payload,
            headers=headers,
            timeout_seconds=self.config.timeout_seconds,
            label="OpenAI-compatible",
        )
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMProviderError(
                "OpenAI-compatible response is missing choices[0].message.content."
            ) from exc
        if isinstance(content, list):
            parts = [
                str(item.get("text", ""))
                for item in content
                if isinstance(item, dict)
            ]
            content = "".join(parts)
        if content is None or not str(content).strip():
            raise LLMProviderError(
                "OpenAI-compatible response returned empty content."
            )
        return parse_json_response(str(content))


def _parse_extraction_context(user_prompt: str) -> dict[str, Any]:
    """Extract the JSON context block embedded in an extractor user prompt."""
    start = user_prompt.rfind(EXTRACTION_CONTEXT_OPEN)
    end = user_prompt.rfind(EXTRACTION_CONTEXT_CLOSE)
    if start == -1 or end == -1 or end <= start:
        return {}
    blob = user_prompt[start + len(EXTRACTION_CONTEXT_OPEN) : end].strip()
    if not blob:
        return {}
    try:
        parsed = json.loads(blob)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


class DeterministicHeuristicProvider:
    """Offline deterministic extractor exposed through the provider interface.

    It reads the ``<extraction_context>`` block from ``user_prompt`` and runs
    the extractor's keyword/numeric heuristics with no network calls. When the
    provider was produced as a fallback, ``fallback_from`` and
    ``fallback_reason`` explain what failed so the caller can record it.
    """

    def __init__(
        self,
        *,
        provider_name: str = LLMProviderName.heuristic.value,
        fallback_from: str | None = None,
        fallback_reason: str | None = None,
    ) -> None:
        self.name = provider_name
        self.fallback_from = fallback_from
        self.fallback_reason = fallback_reason

    async def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        schema_hint: str,
    ) -> dict[str, Any]:
        context = _parse_extraction_context(user_prompt)
        audit_id = str(context.get("audit_id") or "")
        raw_chunks = context.get("chunks")
        if not isinstance(raw_chunks, list):
            raw_chunks = []
        # Imported lazily to avoid a circular import at module load time.
        from .extractor import chunks_from_context, heuristic_extract_payload

        chunks = chunks_from_context(audit_id, raw_chunks)
        return heuristic_extract_payload(audit_id, chunks)


def create_provider(config: ProviderConfig) -> LLMProvider:
    """Factory: build the adapter described by ``ProviderConfig``.

    Raises ``ProviderUnavailableError`` when credentials are missing or an
    optional dependency cannot be imported; ``get_provider`` converts that
    into a deterministic heuristic fallback.
    """
    if config.provider == LLMProviderName.gemini:
        if not config.api_key:
            raise ProviderUnavailableError("GEMINI_API_KEY is not configured.")
        try:
            from google import genai  # type: ignore
            from google.genai import types as genai_types  # type: ignore
        except Exception as exc:  # optional package missing or broken install
            raise ProviderUnavailableError(
                f"google-genai is not importable: {_short_error(exc)}"
            ) from exc
        return GeminiProvider(
            config, genai_module=genai, types_module=genai_types
        )
    if config.provider == LLMProviderName.groq:
        if not config.api_key:
            raise ProviderUnavailableError("GROQ_API_KEY is not configured.")
        return GroqProvider(config)
    if config.provider == LLMProviderName.ollama:
        return OllamaProvider(config)
    if config.provider == LLMProviderName.openai_compatible:
        if not (config.base_url or "").strip():
            raise ProviderUnavailableError(
                "OPENAI_COMPATIBLE_BASE_URL is not configured."
            )
        return OpenAICompatibleProvider(config)
    if config.provider in (LLMProviderName.heuristic, LLMProviderName.demo):
        return DeterministicHeuristicProvider(provider_name=config.provider.value)
    raise ProviderUnavailableError(
        f"Unsupported LLM provider {config.provider!r}."
    )


def _coerce_provider_name(value: str | LLMProviderName) -> LLMProviderName | None:
    if isinstance(value, LLMProviderName):
        return value
    return parse_provider_name(str(value))


def get_provider(
    settings: Settings | None = None,
    provider: str | LLMProviderName | None = None,
) -> LLMProvider:
    """Return a usable provider for ``settings`` / ``provider``.

    Selection order: explicit ``provider`` argument, then ``demo`` when
    ``settings.demo_mode`` is true, then ``settings.llm_provider``. Any missing
    credential, missing optional package, or unknown provider name yields a
    ``DeterministicHeuristicProvider`` with ``fallback_reason`` set; this
    function never raises for configuration problems.
    """
    resolved_settings = settings or get_settings()
    requested_name: LLMProviderName | None
    if provider is not None:
        requested_name = _coerce_provider_name(provider)
        if requested_name is None:
            return DeterministicHeuristicProvider(
                provider_name=LLMProviderName.heuristic.value,
                fallback_from=str(provider),
                fallback_reason=f"Unknown LLM provider {provider!r}.",
            )
    elif resolved_settings.demo_mode:
        requested_name = LLMProviderName.demo
    else:
        requested_name = resolved_settings.llm_provider

    try:
        config = resolved_settings.provider_config(requested_name)
        return create_provider(config)
    except LLMProviderError as exc:
        return DeterministicHeuristicProvider(
            provider_name=LLMProviderName.heuristic.value,
            fallback_from=requested_name.value,
            fallback_reason=_short_error(exc),
        )
    except Exception as exc:  # defensive: provider selection must never crash
        logger.warning(
            "Unexpected provider setup failure for %s; using heuristic fallback.",
            requested_name,
            exc_info=True,
        )
        return DeterministicHeuristicProvider(
            provider_name=LLMProviderName.heuristic.value,
            fallback_from=requested_name.value,
            fallback_reason=_short_error(exc),
        )


__all__ = [
    "DEFAULT_OLLAMA_BASE_URL",
    "DeterministicHeuristicProvider",
    "EXTRACTION_CONTEXT_CLOSE",
    "EXTRACTION_CONTEXT_OPEN",
    "GeminiProvider",
    "GROQ_CHAT_COMPLETIONS_URL",
    "GroqProvider",
    "LLMProvider",
    "LLMProviderError",
    "OllamaProvider",
    "OpenAICompatibleProvider",
    "ProviderUnavailableError",
    "openai_compatible_chat_url",
    "create_provider",
    "get_provider",
    "parse_json_response",
]
