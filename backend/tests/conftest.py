"""Shared pytest setup for the Redline GTM backend test suite.

Every test runs against an isolated temporary SQLite database, with the
offline deterministic heuristic provider selected and network seams disabled so
no test can reach a paid API or scrape a live site.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import config as config_module  # noqa: E402
from app import db as db_module  # noqa: E402
from app import state_machine  # noqa: E402
from app.services import providers, scraper  # noqa: E402


class NetworkDisabledError(BaseException):
    """Raised if any code path attempts an outbound HTTP call during tests."""


def _raise_network_disabled(*args, **kwargs):
    raise NetworkDisabledError(
        "Network access is disabled in tests; use raw_text sources or the "
        "offline heuristic/demo provider."
    )


@pytest.fixture(autouse=True)
def isolated_runtime(monkeypatch, tmp_path):
    """Isolate settings, SQLite storage, provider choice, and network seams."""
    db_path = tmp_path / "redline-test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("LLM_PROVIDER", "heuristic")
    monkeypatch.setenv("DEMO_MODE", "false")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    # Block both outbound seams: scraper HTTP fetches and remote LLM POSTs.
    # NetworkDisabledError is a BaseException subclass so scraper._scrape_url's
    # "except Exception" cannot silently absorb an accidental network attempt.
    monkeypatch.setattr(scraper, "_fetch_html", _raise_network_disabled)
    monkeypatch.setattr(providers, "_post_json", _raise_network_disabled)

    config_module.reset_settings()
    db_module.reset_db()
    db_module.init_db()
    state_machine.set_rationale_checker(None)

    yield

    state_machine.set_rationale_checker(None)
    db_module.reset_db()
    config_module.reset_settings()


@pytest.fixture
def api_client(isolated_runtime):
    """FastAPI TestClient wired to the isolated temp DB and offline provider."""
    from fastapi.testclient import TestClient

    from app.main import app as fastapi_app

    with TestClient(fastapi_app) as client:
        yield client
