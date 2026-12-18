"""Environment-driven settings for Redline GTM.

Plain ``os.getenv`` parsing on Pydantic models (no pydantic-settings
dependency). Env values are read when ``Settings()`` is instantiated, so tests
can monkeypatch environment variables and call ``reset_settings()``.

Prefer ``get_settings()`` in application code; the module-level ``settings``
object is a convenience snapshot of the first load.
"""
from __future__ import annotations

import logging
import os
import re
from enum import StrEnum
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = Path(__file__).resolve().parents[1]

DEFAULT_SQLITE_PATH = "./data/redline.db"
DEFAULT_DATABASE_URL = f"sqlite:///{DEFAULT_SQLITE_PATH}"
DEFAULT_CORS_ORIGINS = (
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:8501",
    "http://127.0.0.1:8501",
)

_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})
_FALSE_VALUES = frozenset({"0", "false", "no", "off"})
_POSTGRES_PREFIXES = ("postgres://", "postgresql://", "postgresql+", "postgres+")


def _load_dotenv() -> None:
    """Load ``.env`` files without overriding real environment variables.

    Loads the repository-root ``.env`` first and an optional ``backend/.env``
    second. Missing python-dotenv is tolerated.
    """
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    for candidate in (REPO_ROOT / ".env", BACKEND_DIR / ".env"):
        if candidate.is_file():
            load_dotenv(candidate, override=False)


_load_dotenv()


# ---------------------------------------------------------------------------
# Env parsing helpers
# ---------------------------------------------------------------------------


def _env_str(name: str, default: str) -> str:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip()


def _env_optional_str(name: str) -> str | None:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return None
    return raw.strip()


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    lowered = raw.strip().lower()
    if lowered in _TRUE_VALUES:
        return True
    if lowered in _FALSE_VALUES:
        return False
    logger.warning("Invalid boolean for %s=%r; using default %s.", name, raw, default)
    return default


def _env_int(name: str, default: int, *, minimum: int | None = None) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        logger.warning("Invalid integer for %s=%r; using default %s.", name, raw, default)
        return default
    if minimum is not None and value < minimum:
        logger.warning(
            "Value for %s=%r is below minimum %s; using default %s.",
            name,
            raw,
            minimum,
            default,
        )
        return default
    return value


def _env_float(name: str, default: float, *, minimum: float | None = None) -> float:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = float(raw.strip())
    except ValueError:
        logger.warning("Invalid number for %s=%r; using default %s.", name, raw, default)
        return default
    if minimum is not None and value < minimum:
        logger.warning(
            "Value for %s=%r is below minimum %s; using default %s.",
            name,
            raw,
            minimum,
            default,
        )
        return default
    return value


def _parse_cors_origins(raw: str | None) -> list[str]:
    if raw is None or raw.strip() == "":
        return list(DEFAULT_CORS_ORIGINS)
    origins = [part.strip() for part in raw.split(",") if part.strip()]
    return origins or list(DEFAULT_CORS_ORIGINS)


class LLMProviderName(StrEnum):
    """Supported LLM provider adapters."""

    gemini = "gemini"
    groq = "groq"
    ollama = "ollama"
    openai_compatible = "openai_compatible"
    heuristic = "heuristic"
    demo = "demo"


_PROVIDER_ALIASES = {
    "openai": LLMProviderName.openai_compatible,
    "openai-compatible": LLMProviderName.openai_compatible,
    "openai_compatible": LLMProviderName.openai_compatible,
    "local": LLMProviderName.openai_compatible,
}


def parse_provider_name(value: str) -> LLMProviderName | None:
    """Resolve a provider name or friendly alias to an enum member."""
    raw = (value or "").strip().lower()
    if not raw:
        return None
    alias = _PROVIDER_ALIASES.get(raw)
    if alias is not None:
        return alias
    try:
        return LLMProviderName(raw)
    except ValueError:
        return None


def _env_llm_provider() -> LLMProviderName:
    raw = _env_str("LLM_PROVIDER", LLMProviderName.gemini.value).lower()
    parsed = parse_provider_name(raw)
    if parsed is not None:
        return parsed
    logger.warning(
        "Unsupported LLM_PROVIDER=%r; falling back to 'gemini'. Supported: %s.",
        raw,
        ", ".join(member.value for member in LLMProviderName),
    )
    return LLMProviderName.gemini


class ProviderConfig(BaseModel):
    """Resolved configuration for one LLM provider adapter.

    ``api_key`` applies to Gemini/Groq and (optionally) OpenAI-compatible
    endpoints; ``base_url`` applies to Ollama and OpenAI-compatible endpoints.
    ``heuristic`` and ``demo`` are offline providers that require no key.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    provider: LLMProviderName
    model: str
    api_key: str | None = None
    base_url: str | None = None
    timeout_seconds: float = 240.0

    @property
    def requires_api_key(self) -> bool:
        return self.provider in (LLMProviderName.gemini, LLMProviderName.groq)

    @property
    def is_configured(self) -> bool:
        """True when the adapter has the credentials/endpoint it needs."""
        if self.requires_api_key:
            return bool(self.api_key)
        if self.provider == LLMProviderName.openai_compatible:
            return bool((self.base_url or "").strip())
        return True


class Settings(BaseModel):
    """Runtime settings assembled from environment variables."""

    # --- Application ---
    app_env: str = Field(default_factory=lambda: _env_str("APP_ENV", "development"))
    demo_mode: bool = Field(default_factory=lambda: _env_bool("DEMO_MODE", False))
    cors_origins: list[str] = Field(
        default_factory=lambda: _parse_cors_origins(os.getenv("CORS_ORIGINS"))
    )

    # --- Persistence ---
    database_url: str = Field(
        default_factory=lambda: _env_str("DATABASE_URL", DEFAULT_DATABASE_URL)
    )

    # --- LLM provider adapter ---
    llm_provider: LLMProviderName = Field(default_factory=_env_llm_provider)
    gemini_api_key: str | None = Field(
        default_factory=lambda: _env_optional_str("GEMINI_API_KEY")
    )
    gemini_model: str = Field(
        default_factory=lambda: _env_str("GEMINI_MODEL", "gemini-2.5-flash")
    )
    groq_api_key: str | None = Field(
        default_factory=lambda: _env_optional_str("GROQ_API_KEY")
    )
    groq_model: str = Field(
        default_factory=lambda: _env_str("GROQ_MODEL", "llama-3.3-70b-versatile")
    )
    ollama_base_url: str = Field(
        default_factory=lambda: _env_str(
            "OLLAMA_BASE_URL", "http://localhost:11434"
        ).rstrip("/")
    )
    ollama_model: str = Field(
        default_factory=lambda: _env_str("OLLAMA_MODEL", "llama3.1:8b")
    )
    openai_compatible_base_url: str = Field(
        default_factory=lambda: (
            _env_optional_str("OPENAI_COMPATIBLE_BASE_URL")
            or _env_optional_str("OPENAI_BASE_URL")
            or "http://localhost:11434/v1"
        ).rstrip("/")
    )
    openai_compatible_api_key: str | None = Field(
        default_factory=lambda: (
            _env_optional_str("OPENAI_COMPATIBLE_API_KEY")
            or _env_optional_str("OPENAI_API_KEY")
        )
    )
    openai_compatible_model: str = Field(
        default_factory=lambda: (
            _env_optional_str("OPENAI_COMPATIBLE_MODEL")
            or _env_optional_str("OPENAI_MODEL")
            or "local-model"
        )
    )
    llm_timeout_seconds: float = Field(
        default_factory=lambda: _env_float("LLM_TIMEOUT_SECONDS", 240.0, minimum=1.0)
    )

    # --- Ingestion limits ---
    max_sources: int = Field(
        default_factory=lambda: _env_int("MAX_SOURCES", 8, minimum=1)
    )
    scrape_timeout_seconds: float = Field(
        default_factory=lambda: _env_float(
            "SCRAPE_TIMEOUT_SECONDS", 20.0, minimum=1.0
        )
    )

    @property
    def is_production(self) -> bool:
        return self.app_env.strip().lower() in {"production", "prod"}

    @property
    def cors_allow_all(self) -> bool:
        return "*" in self.cors_origins

    @property
    def database_url_is_postgres(self) -> bool:
        return (self.database_url or "").strip().lower().startswith(
            _POSTGRES_PREFIXES
        )

    @property
    def database_target(self) -> str:
        """Return the raw SQLite target (file path or ``:memory:``).

        Accepts ``sqlite:///relative.db``, ``sqlite:////absolute.db``,
        ``sqlite:///:memory:``, any ``sqlite+driver:///...`` form, a plain
        filesystem path, or a bare ``:memory:``. PostgreSQL URLs are detected
        elsewhere; because persistence is implemented with stdlib sqlite3,
        they fall back to the default local SQLite path.
        """
        url = (self.database_url or "").strip()
        if not url:
            return DEFAULT_SQLITE_PATH
        if self.database_url_is_postgres:
            return DEFAULT_SQLITE_PATH
        match = re.match(r"^sqlite(?:\+[A-Za-z0-9_]+)?:///(.*)$", url)
        if match:
            target = match.group(1).strip()
            return target or DEFAULT_SQLITE_PATH
        if url == ":memory:":
            return ":memory:"
        if url.lower().startswith("sqlite:"):
            raise ValueError(
                f"Unsupported DATABASE_URL {url!r}; expected sqlite:///path/to.db, "
                "sqlite:////absolute/path.db, sqlite:///:memory:, or a filesystem path."
            )
        return url

    @property
    def is_memory_database(self) -> bool:
        try:
            return self.database_target == ":memory:"
        except ValueError:
            return False

    @property
    def sqlite_path(self) -> Path:
        """Filesystem path for the SQLite database.

        Relative paths are resolved relative to the process working directory
        (matching standard sqlite URL semantics). Raises ``ValueError`` when
        the configured target is in-memory; check ``is_memory_database`` first.
        """
        target = self.database_target
        if target == ":memory:":
            raise ValueError(
                "DATABASE_URL points to an in-memory database; use "
                "Settings.is_memory_database before resolving a file path."
            )
        return Path(target).expanduser()

    def provider_config(
        self, provider: LLMProviderName | str | None = None
    ) -> ProviderConfig:
        """Return the adapter config for ``provider`` (default: configured provider)."""
        selected = (
            LLMProviderName(provider) if provider is not None else self.llm_provider
        )
        if selected == LLMProviderName.gemini:
            return ProviderConfig(
                provider=selected,
                model=self.gemini_model,
                api_key=self.gemini_api_key,
                timeout_seconds=self.llm_timeout_seconds,
            )
        if selected == LLMProviderName.groq:
            return ProviderConfig(
                provider=selected,
                model=self.groq_model,
                api_key=self.groq_api_key,
                timeout_seconds=self.llm_timeout_seconds,
            )
        if selected == LLMProviderName.ollama:
            return ProviderConfig(
                provider=selected,
                model=self.ollama_model,
                base_url=self.ollama_base_url,
                timeout_seconds=self.llm_timeout_seconds,
            )
        if selected == LLMProviderName.openai_compatible:
            return ProviderConfig(
                provider=selected,
                model=self.openai_compatible_model,
                api_key=self.openai_compatible_api_key,
                base_url=self.openai_compatible_base_url,
                timeout_seconds=self.llm_timeout_seconds,
            )
        return ProviderConfig(
            provider=selected,
            model=selected.value,
            timeout_seconds=self.llm_timeout_seconds,
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide cached ``Settings`` instance."""
    return Settings()


def reset_settings() -> Settings:
    """Clear the cache and reload settings from the current environment (tests)."""
    get_settings.cache_clear()
    return get_settings()


settings = get_settings()
