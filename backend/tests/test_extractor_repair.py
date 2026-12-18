"""Tests for deterministic LLM quote repair/re-grounding in extraction."""

from __future__ import annotations

import asyncio
from typing import Any

from app.schemas import PageType, SourceChunk, SourceRole
from app.services import extractor
from app.services.extractor import extract_audit


class FakeLLMProvider:
    """Non-heuristic provider returning a deliberately ungrounded payload."""

    name = "fake-llm"

    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload

    async def generate_json(
        self, system_prompt: str, user_prompt: str, schema_hint: str
    ) -> dict[str, Any]:
        return self.payload


def _chunks() -> list[SourceChunk]:
    return [
        SourceChunk(
            id="a-chunk-001",
            audit_id="a",
            role=SourceRole.startup,
            source_url="https://acme.test",
            page_type=PageType.landing,
            text_snippet=(
                "Acme CRM deploys in 14 days with a 42% faster pipeline review. "
                "Plans start at $29 per user per month."
            ),
        ),
        SourceChunk(
            id="a-chunk-002",
            audit_id="a",
            role=SourceRole.competitor,
            source_url="https://rival.test/pricing",
            page_type=PageType.pricing,
            text_snippet=(
                "Rival CRM requires an annual contract and charges separate fees "
                "for onboarding. Plans are billed per seat with a minimum of 25 seats."
            ),
        ),
    ]


def _payload() -> dict[str, Any]:
    return {
        "claims": [
            {
                "text": "Acme CRM deploys in 14 days",
                "category": "speed",
                "proof_level": "Proven",
                # Wrong role on purpose; the quote lives in the startup chunk.
                "source_chunk_id": "a-chunk-002",
                "exact_quote": "Acme CRM deploys in 14 days",
            }
        ],
        "competitor_gaps": [
            {
                "claim_id": "a-claim-001",
                "competitor_name": "Rival CRM",
                "gap_type": "undercut",
                "severity": "High",
                # Paraphrased model quote; repair should ground an exact source
                # sentence instead of dropping the gap and triggering fallback.
                "competitor_quote": "Rival requires yearly contracts",
                "source_chunk_id": "a-chunk-002",
            },
            {
                "claim_id": "a-claim-001",
                "competitor_name": "Rival CRM",
                "gap_type": "commodity_noise",
                "severity": "Medium",
                # Wrong chunk id; quote is exact in the competitor chunk.
                "competitor_quote": "charges separate fees for onboarding",
                "source_chunk_id": "a-chunk-001",
            },
        ],
        "positioning_angles": [
            {
                "name": "Fastest Path to Value",
                "who_it_wins": "Mid-market teams",
                "required_proof": "14-day deployment",
                "gives_up": "Enterprise custom controls",
            },
            {
                "name": "Price-Smart Operator",
                "who_it_wins": "Cost-sensitive teams",
                "required_proof": "$29 per user",
                "gives_up": "Premium support",
            },
        ],
    }


def test_llm_quotes_are_repaired_without_fallback(monkeypatch) -> None:
    monkeypatch.setattr(
        extractor, "get_provider", lambda settings, provider: FakeLLMProvider(_payload())
    )
    result = asyncio.run(
        extract_audit("a", _chunks(), provider="gemini", settings=None)
    )

    assert result.provider_used == "fake-llm"
    assert result.claims and result.competitor_gaps
    assert len(result.claims) == 1
    assert len(result.competitor_gaps) == 2

    # Reassigned to the startup chunk and still citation-valid.
    assert result.claims[0].source_chunk_id == "a-chunk-001"
    assert result.claims[0].exact_quote in _chunks()[0].text_snippet

    # Paraphrase repaired to a verbatim source sentence; wrong chunk remapped.
    assert result.competitor_gaps[0].source_chunk_id == "a-chunk-002"
    assert (
        result.competitor_gaps[0].competitor_quote
        in _chunks()[1].text_snippet
    )
    assert result.competitor_gaps[1].source_chunk_id == "a-chunk-002"
    assert (
        result.competitor_gaps[1].competitor_quote
        in _chunks()[1].text_snippet
    )

    repaired = [
        issue for issue in result.validation_issues if issue.code == "llm_citation_repaired"
    ]
    assert len(repaired) == 3
    assert not any(
        issue.code == "llm_fallback_heuristic" for issue in result.validation_issues
    )


def test_fabricated_llm_quotes_still_fall_back(monkeypatch) -> None:
    payload = _payload()
    payload["competitor_gaps"] = [
        {
            "claim_id": "a-claim-001",
            "competitor_name": "Rival CRM",
            "gap_type": "undercut",
            "severity": "High",
            "competitor_quote": "Rival gives away a free Ferrari with every plan",
            "source_chunk_id": "a-chunk-002",
        }
    ]
    monkeypatch.setattr(
        extractor, "get_provider", lambda settings, provider: FakeLLMProvider(payload)
    )
    result = asyncio.run(
        extract_audit("a", _chunks(), provider="gemini", settings=None)
    )

    assert result.provider_used == "heuristic"
    assert any(
        issue.code == "llm_fallback_heuristic"
        for issue in result.validation_issues
    )
    assert not any(
        "Ferrari" in gap.competitor_quote for gap in result.competitor_gaps
    )
