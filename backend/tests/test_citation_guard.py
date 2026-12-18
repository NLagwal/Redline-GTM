"""Deterministic citation-guard tests for Redline GTM.

Covers exact matches, normalization (whitespace, case, quotes, dashes),
fuzzy typo tolerance at the 0.85 threshold, rejection of fabricated and short
quotes, orphan chunk references, and claim/gap filtering. The final test
parametrizes a list of fabricated quotes against the full demo chunk corpus
and requires 100% rejection.
"""
from __future__ import annotations

import pytest

from app.demo_corpus import demo_sources
from app.schemas import (
    Audit,
    Claim,
    ClaimCategory,
    CompetitorGap,
    GapType,
    PageType,
    ProofLevel,
    Severity,
    SourceChunk,
    SourceRole,
    ValidationSeverity,
)
from app.services import citation_guard
from app.services.citation_guard import (
    FUZZY_THRESHOLD,
    MIN_FUZZY_QUOTE_LENGTH,
    filter_valid_claims,
    filter_valid_gaps,
    normalize_text,
    validate_claim_citation,
    validate_citations,
    validate_gap_citation,
    verify_quote,
)
from app.services.scraper import chunk_text

STARTUP_CHUNK_TEXT = (
    "Every Relay CRM customer goes live through a guided 14-day deployment. "
    "Teams report a 41% faster pipeline review, according to a 2024 benchmark "
    "of 120 sales teams. Relay CRM is SOC 2 Type II certified with role-based "
    "access controls."
)

COMPETITOR_CHUNK_TEXT = (
    "Nimbus CRM pricing starts at $35/user/month for Starter and rises to "
    "$150/user/month for Enterprise. Most mid-market customers report a 6 to "
    "9 month implementation timeline with an average consultant rate above "
    "$210 per hour. Nimbus CRM offers a 99.9% uptime SLA only on Enterprise "
    "plans."
)


def _startup_chunk(chunk_id: str = "aud-test-chunk-001") -> SourceChunk:
    return SourceChunk(
        id=chunk_id,
        audit_id="aud-test",
        role=SourceRole.startup,
        page_type=PageType.landing,
        text_snippet=STARTUP_CHUNK_TEXT,
    )


def _competitor_chunk(chunk_id: str = "aud-test-chunk-002") -> SourceChunk:
    return SourceChunk(
        id=chunk_id,
        audit_id="aud-test",
        role=SourceRole.competitor,
        page_type=PageType.pricing,
        text_snippet=COMPETITOR_CHUNK_TEXT,
    )


def _claim(
    claim_id: str,
    quote: str,
    *,
    chunk_id: str = "aud-test-chunk-001",
    category: ClaimCategory = ClaimCategory.speed,
    proof_level: ProofLevel = ProofLevel.Proven,
) -> Claim:
    return Claim(
        id=claim_id,
        text=quote,
        category=category,
        proof_level=proof_level,
        source_chunk_id=chunk_id,
        exact_quote=quote,
    )


def _gap(
    gap_id: str,
    quote: str,
    *,
    chunk_id: str = "aud-test-chunk-002",
    claim_id: str = "aud-test-chunk-001-claim-001",
) -> CompetitorGap:
    return CompetitorGap(
        id=gap_id,
        claim_id=claim_id,
        competitor_name="Nimbus CRM",
        gap_type=GapType.undercut,
        competitor_quote=quote,
        source_chunk_id=chunk_id,
        severity=Severity.High,
    )


def _demo_chunks() -> list[SourceChunk]:
    chunks: list[SourceChunk] = []
    for source in demo_sources():
        chunks.extend(
            chunk_text(
                source.raw_text or "",
                audit_id="aud-demo-citation-check",
                role=source.role,
                source_url=source.source_url,
                page_type=source.page_type,
            )
        )
    return chunks


DEMO_CHUNKS = _demo_chunks()

FABRICATED_DEMO_QUOTES = [
    "Cadence CRM guarantees 99.98% uptime with a $5 million refund guarantee.",
    "Salesforce charges a flat $5 per user per month with no add-ons.",
    "Pipedrive includes native predictive AI forecasting on every plan.",
    "Cadence CRM integrates natively with SAP and Oracle ERP out of the box.",
    "Salesforce implementation typically completes in two weeks without consultants.",
    "Pipedrive offers a free plan with unlimited records and custom fields.",
    "Cadence CRM won the 2026 Gartner Magic Quadrant for revenue intelligence.",
    "Salesforce offers a 30-day free trial with no credit card required.",
    "Pipedrive provides SOC 2 Type I certification on all pricing tiers.",
    "Cadence CRM stores customer data exclusively in European data centers.",
    "Salesforce reports a 99.99% uptime guarantee on all editions.",
    "Pipedrive includes dedicated account managers on the Essential plan.",
    "Cadence CRM has 12,000 customers across 40 countries.",
    "Salesforce pricing includes unlimited sandboxes and free admin training.",
    "Pipedrive forecasting supports 12-quarter rollups with AI risk flags.",
    "Cadence CRM offers a money-back guarantee for the first 90 days.",
]


# ---------------------------------------------------------------------------
# verify_quote: exact, normalized, fuzzy, fabricated, short
# ---------------------------------------------------------------------------


def test_verify_quote_exact_match():
    check = verify_quote(
        "guided 14-day deployment",
        "Every Relay CRM customer goes live through a guided 14-day deployment.",
    )
    assert check.matched is True
    assert check.method == "exact"
    assert check.score == 1.0


def test_verify_quote_normalized_whitespace_case_and_quotes():
    chunk_text = (
        "Reviewers said, \u201cDeployment took 14 days, not 14 weeks.\u201d "
        "Team\u2019s rollout was smooth."
    )
    quote = "  deployment   TOOK 14 days, not 14 weeks  "

    check = verify_quote(quote, chunk_text)
    assert check.matched is True
    assert check.method == "normalized_substring"
    assert check.score == 1.0

    # Curly quotes/apostrophes fold to ASCII, whitespace collapses, and edge
    # punctuation is trimmed while interior wording is preserved.
    assert normalize_text("Team\u2019s   FASTEST  path") == "team's fastest path"
    assert normalize_text('  "Fast Path"  ') == "fast path"
    assert normalize_text("A\u2014B") == "a-b"
    assert normalize_text("...") == ""


def test_verify_quote_fuzzy_typo_at_or_above_threshold_accepted():
    chunk_text = (
        "Teams using Relay CRM report a 41% faster pipeline review than teams "
        "on legacy CRM suites."
    )
    typo_quote = (
        "Teams using Relay CRM report a 41% fasteer pipeline review than teams "
        "on legacy CRM suites."
    )
    assert typo_quote not in chunk_text

    check = verify_quote(typo_quote, chunk_text)
    assert check.matched is True
    assert check.method == "fuzzy"
    assert check.score >= FUZZY_THRESHOLD
    assert check.score < 1.0

    # A claim accepted via fuzzy matching is kept and flagged with a warning.
    chunk = _startup_chunk()
    fuzzy_claim_quote = (
        "Teams report a 41% fasteer pipeline review, according to a 2024 benchmark"
    )
    claim = _claim("claim-fuzzy", fuzzy_claim_quote)
    issues = validate_claim_citation(claim, {chunk.id: chunk})
    assert [issue.code for issue in issues] == ["citation_fuzzy_match"]
    assert issues[0].severity == ValidationSeverity.warning


def test_verify_quote_fabricated_quote_rejected():
    chunk_text = (
        "Relay CRM is SOC 2 Type II certified with role-based access controls."
    )
    fabricated = (
        "Relay CRM guarantees 99.99% uptime backed by a $5 million refund."
    )
    check = verify_quote(fabricated, chunk_text)
    assert check.matched is False
    assert check.method == "none"
    assert check.score == 0.0


def test_verify_quote_short_fabricated_quote_rejected():
    chunk_text = "The platform is reliable for every team."
    short_fabricated = "reliabe"  # 7 chars: high similarity, below min fuzzy length
    assert len(normalize_text(short_fabricated)) < MIN_FUZZY_QUOTE_LENGTH
    assert short_fabricated not in chunk_text

    check = verify_quote(short_fabricated, chunk_text)
    assert check.matched is False
    assert check.method == "none"
    assert check.score == 0.0

    # Exact short strings still match; only fuzzy matching is disabled for them.
    exact_short = verify_quote("reliable", chunk_text)
    assert exact_short.matched is True
    assert exact_short.method == "exact"


def test_verify_quote_punctuation_only_rejected():
    check = verify_quote("...", "Every customer goes live in 14 days.")
    assert check.matched is False
    assert check.method == "none"
    assert check.score == 0.0


# ---------------------------------------------------------------------------
# Orphan chunk references
# ---------------------------------------------------------------------------


def test_orphan_chunk_reference_issue_for_claim_and_gap():
    chunk = _startup_chunk()
    claim = _claim(
        "claim-orphan",
        "guided 14-day deployment",
        chunk_id="missing-chunk-id",
    )
    claim_issues = validate_claim_citation(claim, {chunk.id: chunk})
    assert len(claim_issues) == 1
    claim_issue = claim_issues[0]
    assert claim_issue.code == "orphan_chunk_reference"
    assert claim_issue.severity == ValidationSeverity.error
    assert claim_issue.entity_type == "claim"
    assert claim_issue.entity_id == "claim-orphan"
    assert claim_issue.field == "source_chunk_id"
    assert claim_issue.details["source_chunk_id"] == "missing-chunk-id"

    gap = _gap(
        "gap-orphan",
        "$35/user/month for Starter",
        chunk_id="missing-competitor-chunk",
    )
    gap_issues = validate_gap_citation(gap, {chunk.id: chunk})
    assert len(gap_issues) == 1
    gap_issue = gap_issues[0]
    assert gap_issue.code == "orphan_chunk_reference"
    assert gap_issue.severity == ValidationSeverity.error
    assert gap_issue.entity_type == "competitor_gap"
    assert gap_issue.entity_id == "gap-orphan"

    audit = Audit(
        audit_id="aud-orphan",
        source_chunks=[chunk],
        claims=[claim],
        competitor_gaps=[gap],
    )
    audit_issues = validate_citations(audit)
    assert sorted(issue.code for issue in audit_issues) == [
        "orphan_chunk_reference",
        "orphan_chunk_reference",
    ]
    assert all(issue.severity == ValidationSeverity.error for issue in audit_issues)


# ---------------------------------------------------------------------------
# filter_valid_claims / filter_valid_gaps
# ---------------------------------------------------------------------------


def test_filter_valid_claims_drops_fabricated_and_orphan_claims():
    chunk = _startup_chunk()
    chunks_by_id = {chunk.id: chunk}
    valid_exact = _claim("claim-exact", "guided 14-day deployment")
    valid_normalized = _claim(
        "claim-normalized",
        "every relay crm customer GOES LIVE through a guided 14-day deployment",
    )
    fuzzy_typo = _claim(
        "claim-fuzzy",
        "Teams report a 41% fasteer pipeline review, according to a 2024 benchmark",
    )
    fabricated = _claim(
        "claim-fabricated",
        "Relay CRM eliminates every manual data entry task forever",
    )
    orphan = _claim(
        "claim-orphan",
        "guided 14-day deployment",
        chunk_id="unknown-chunk",
    )

    kept, issues = filter_valid_claims(
        [valid_exact, fabricated, valid_normalized, fuzzy_typo, orphan],
        chunks_by_id,
    )

    assert [claim.id for claim in kept] == [
        "claim-exact",
        "claim-normalized",
        "claim-fuzzy",
    ]

    codes_by_entity = {(issue.entity_id, issue.code) for issue in issues}
    assert ("claim-fabricated", "citation_quote_not_found") in codes_by_entity
    assert ("claim-orphan", "orphan_chunk_reference") in codes_by_entity
    assert ("claim-fuzzy", "citation_fuzzy_match") in codes_by_entity

    error_issues = [
        issue for issue in issues if issue.severity == ValidationSeverity.error
    ]
    assert {issue.entity_id for issue in error_issues} == {
        "claim-fabricated",
        "claim-orphan",
    }
    warning_issues = [
        issue for issue in issues if issue.severity == ValidationSeverity.warning
    ]
    assert [issue.entity_id for issue in warning_issues] == ["claim-fuzzy"]


def test_filter_valid_gaps_drops_fabricated_and_orphan_gaps():
    chunk = _competitor_chunk()
    chunks_by_id = {chunk.id: chunk}
    valid = _gap("gap-valid", "$35/user/month for Starter")
    fabricated = _gap(
        "gap-fabricated",
        "Nimbus CRM offers lifetime free seats for every startup",
    )
    orphan = _gap(
        "gap-orphan",
        "$35/user/month for Starter",
        chunk_id="missing-chunk",
    )

    kept, issues = filter_valid_gaps([valid, fabricated, orphan], chunks_by_id)

    assert [gap.id for gap in kept] == ["gap-valid"]
    codes_by_entity = {(issue.entity_id, issue.code) for issue in issues}
    assert ("gap-fabricated", "citation_quote_not_found") in codes_by_entity
    assert ("gap-orphan", "orphan_chunk_reference") in codes_by_entity
    assert all(issue.severity == ValidationSeverity.error for issue in issues)


# ---------------------------------------------------------------------------
# 100% rejection of fabricated quotes against the full demo chunk corpus
# ---------------------------------------------------------------------------


def test_demo_corpus_is_non_empty():
    assert len(DEMO_CHUNKS) >= 5
    assert {chunk.role for chunk in DEMO_CHUNKS} >= {
        SourceRole.startup,
        SourceRole.competitor,
        SourceRole.voc,
    }
    assert len(FABRICATED_DEMO_QUOTES) >= 12


@pytest.mark.parametrize(
    "fabricated_quote",
    FABRICATED_DEMO_QUOTES,
    ids=[f"fabricated-{index:02d}" for index in range(1, len(FABRICATED_DEMO_QUOTES) + 1)],
)
def test_fabricated_quote_rejected_against_every_demo_chunk(fabricated_quote):
    for chunk in DEMO_CHUNKS:
        check = verify_quote(fabricated_quote, chunk.text_snippet)
        assert check.matched is False, (
            f"Fabricated quote unexpectedly matched chunk {chunk.id} via "
            f"{check.method} (score={check.score}): {fabricated_quote!r}"
        )
        assert check.method == "none"
        assert check.score == 0.0


def test_all_fabricated_quotes_rejected_by_filter_against_demo_audit():
    audit = Audit(
        audit_id="aud-demo-fabricated",
        source_chunks=DEMO_CHUNKS,
        claims=[
            _claim(
                f"fab-claim-{index:02d}",
                quote,
                chunk_id=DEMO_CHUNKS[0].id,
            )
            for index, quote in enumerate(FABRICATED_DEMO_QUOTES, start=1)
        ],
    )
    kept, issues = citation_guard.filter_valid_claims(
        audit.claims, {chunk.id: chunk for chunk in DEMO_CHUNKS}
    )
    assert kept == []
    assert len(issues) == len(FABRICATED_DEMO_QUOTES)
    assert all(issue.code == "citation_quote_not_found" for issue in issues)
    assert all(issue.severity == ValidationSeverity.error for issue in issues)
