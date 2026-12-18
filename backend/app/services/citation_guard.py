"""Deterministic citation verification for Redline GTM (Stage 2).

Every ``Claim.exact_quote`` and ``CompetitorGap.competitor_quote`` is verified
against its referenced ``SourceChunk.text_snippet`` without an LLM. A quote is
accepted when it is:

1. an exact substring of the chunk (``method="exact"``),
2. a substring after ``normalize_text`` on both sides
   (``method="normalized_substring"``), or
3. similar enough under ``difflib.SequenceMatcher`` against the best
   same-length window of the chunk (``method="fuzzy"``, ratio >=
   ``FUZZY_THRESHOLD``).

Fuzzy matching is disabled for normalized quotes shorter than
``MIN_FUZZY_QUOTE_LENGTH`` so short fabricated strings cannot match by
accident. Quotes without any alphanumeric content are always rejected.
Quotes that fail every check are rejected (``method="none"``, ``score=0.0``)
and validation emits an error.

Issue codes emitted by this module:

- ``orphan_chunk_reference`` (error): referenced chunk ID is not in the
  chunk map.
- ``citation_quote_not_found`` (error): quote failed exact, normalized, and
  fuzzy verification.
- ``citation_fuzzy_match`` (warning): quote was accepted via fuzzy matching
  and should be reviewed manually.
- ``duplicate_chunk_id`` (warning): the audit contains two ``SourceChunk``
  records with the same ID (the first occurrence is used for verification).
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from difflib import SequenceMatcher
from typing import Literal

from ..schemas import (
    Audit,
    Claim,
    CompetitorGap,
    SourceChunk,
    StrictModel,
    ValidationIssue,
    ValidationSeverity,
)

#: Minimum SequenceMatcher ratio for a fuzzy quote match.
FUZZY_THRESHOLD = 0.85

#: Normalized quotes shorter than this only match via exact/normalized substring.
MIN_FUZZY_QUOTE_LENGTH = 8

# Curly quotes/apostrophes are folded to ASCII, common dash variants to "-".
_CHAR_TRANSLATION = str.maketrans(
    {
        "\u2018": "'",  # left single quotation mark
        "\u2019": "'",  # right single quotation mark / apostrophe
        "\u201a": "'",  # single low-9 quotation mark
        "\u201b": "'",  # single high-reversed-9 quotation mark
        "\u2032": "'",  # prime
        "\u201c": '"',  # left double quotation mark
        "\u201d": '"',  # right double quotation mark
        "\u201e": '"',  # double low-9 quotation mark
        "\u201f": '"',  # double high-reversed-9 quotation mark
        "\u2033": '"',  # double prime
        "\u2010": "-",  # hyphen
        "\u2011": "-",  # non-breaking hyphen
        "\u2012": "-",  # figure dash
        "\u2013": "-",  # en dash
        "\u2014": "-",  # em dash
        "\u2212": "-",  # minus sign
    }
)
_WHITESPACE_RE = re.compile(r"\s+")

# Punctuation stripped only from the outer edges so sentence/clause punctuation
# differences do not fail a match while interior content stays intact. Symbols
# such as "$", "%", and "-" are deliberately kept (they carry meaning).
_EDGE_PUNCTUATION = "\"'`.,;:!?()[]{}"

QuoteMatchMethod = Literal["exact", "normalized_substring", "fuzzy", "none"]

_FUZZY_MATCH_SEVERITY = ValidationSeverity.warning


class QuoteCheck(StrictModel):
    """Result of verifying one quote against one chunk's text."""

    quote: str
    matched: bool
    method: QuoteMatchMethod
    score: float


def normalize_text(text: str) -> str:
    """Normalize text for deterministic quote comparison.

    Applies Unicode NFKC, folds curly quotes/apostrophes to ASCII and common
    dash variants to ``-``, lowercases, collapses every run of whitespace to a
    single space, and trims surrounding whitespace and edge punctuation. The
    interior wording and meaningful symbols (``$``, ``%``, ``-``) are preserved.
    """
    normalized = unicodedata.normalize("NFKC", text)
    normalized = normalized.translate(_CHAR_TRANSLATION)
    normalized = normalized.lower()
    normalized = _WHITESPACE_RE.sub(" ", normalized).strip()
    return normalized.strip(_EDGE_PUNCTUATION).strip()


def _similarity(left: str, right: str) -> float:
    """SequenceMatcher ratio with autojunk disabled for predictable results."""
    return SequenceMatcher(None, left, right, autojunk=False).ratio()


def _best_window_ratio(q_norm: str, c_norm: str) -> float:
    """Best similarity of ``q_norm`` against same-length windows of ``c_norm``.

    A full-chunk ratio is useless when the chunk is much longer than the quote,
    so the chunk is scanned with coarse windows, the best coarse candidates are
    refined at single-character offsets, and the alignment of the longest
    common block is added as an extra seed. This keeps a quote with an internal
    typo anchored to its real location while remaining cheap for chunks up to a
    few thousand characters.
    """
    q_len = len(q_norm)
    c_len = len(c_norm)
    if q_len == 0 or c_len == 0:
        return 0.0
    if q_len >= c_len:
        return _similarity(q_norm, c_norm)

    last_start = c_len - q_len
    step = max(1, q_len // 8)
    coarse: list[tuple[float, int]] = []
    for start in range(0, last_start + 1, step):
        coarse.append((_similarity(q_norm, c_norm[start : start + q_len]), start))
    coarse.sort(key=lambda item: (-item[0], item[1]))
    if coarse and coarse[0][0] >= 1.0:
        return 1.0

    candidates = [start for _, start in coarse[:3]]
    anchor = SequenceMatcher(None, q_norm, c_norm, autojunk=False).find_longest_match(
        0, q_len, 0, c_len
    )
    if anchor.size > 0:
        candidates.append(min(last_start, max(0, anchor.b - anchor.a)))

    best = coarse[0][0] if coarse else 0.0
    checked: set[int] = set()
    for center in candidates:
        lo = max(0, center - step)
        hi = min(last_start, center + step)
        for start in range(lo, hi + 1):
            if start in checked:
                continue
            checked.add(start)
            ratio = _similarity(q_norm, c_norm[start : start + q_len])
            if ratio > best:
                best = ratio
                if best >= 1.0:
                    return 1.0
    return best


def verify_quote(
    quote: str,
    chunk_text: str,
    *,
    fuzzy_threshold: float = FUZZY_THRESHOLD,
) -> QuoteCheck:
    """Verify ``quote`` against ``chunk_text``.

    Returns a ``QuoteCheck`` whose ``method`` is ``"exact"``,
    ``"normalized_substring"``, ``"fuzzy"``, or ``"none"``. ``score`` is the
    match confidence (1.0 for exact/normalized matches, the best window ratio
    for fuzzy matches, and 0.0 when unmatched). Quotes with no alphanumeric
    content are rejected, and fuzzy checking is skipped for normalized quotes
    shorter than ``MIN_FUZZY_QUOTE_LENGTH``.
    """
    if not quote or not quote.strip() or not chunk_text or not chunk_text.strip():
        return QuoteCheck(quote=quote, matched=False, method="none", score=0.0)

    q_norm = normalize_text(quote)
    # Reject empty or punctuation-only quotes (e.g. "..." or "$") that carry
    # no verifiable content and could otherwise match common symbols.
    if not q_norm or not any(char.isalnum() for char in q_norm):
        return QuoteCheck(quote=quote, matched=False, method="none", score=0.0)

    if quote in chunk_text:
        return QuoteCheck(quote=quote, matched=True, method="exact", score=1.0)

    c_norm = normalize_text(chunk_text)
    if not c_norm:
        return QuoteCheck(quote=quote, matched=False, method="none", score=0.0)

    if q_norm in c_norm:
        return QuoteCheck(
            quote=quote, matched=True, method="normalized_substring", score=1.0
        )

    if len(q_norm) < MIN_FUZZY_QUOTE_LENGTH:
        return QuoteCheck(quote=quote, matched=False, method="none", score=0.0)

    best = _best_window_ratio(q_norm, c_norm)
    if best >= fuzzy_threshold:
        return QuoteCheck(
            quote=quote,
            matched=True,
            method="fuzzy",
            score=round(min(best, 1.0), 4),
        )
    return QuoteCheck(quote=quote, matched=False, method="none", score=0.0)


def _orphan_issue(
    *,
    entity_type: str,
    entity_id: str,
    source_chunk_id: str,
    label: str,
) -> ValidationIssue:
    return ValidationIssue(
        code="orphan_chunk_reference",
        message=(
            f"{label} '{entity_id}' references unknown source chunk "
            f"'{source_chunk_id}'."
        ),
        severity=ValidationSeverity.error,
        entity_type=entity_type,
        entity_id=entity_id,
        field="source_chunk_id",
        details={"source_chunk_id": source_chunk_id},
    )


def _quote_issues(
    *,
    entity_type: str,
    entity_id: str,
    field: str,
    label: str,
    quote: str,
    chunk: SourceChunk,
) -> list[ValidationIssue]:
    check = verify_quote(quote, chunk.text_snippet)
    if not check.matched:
        return [
            ValidationIssue(
                code="citation_quote_not_found",
                message=(
                    f"{label} '{entity_id}' {field} does not appear in source "
                    f"chunk '{chunk.id}'."
                ),
                severity=ValidationSeverity.error,
                entity_type=entity_type,
                entity_id=entity_id,
                field=field,
                details={
                    "source_chunk_id": chunk.id,
                    "quote": quote,
                    "method": check.method,
                    "score": check.score,
                    "threshold": FUZZY_THRESHOLD,
                },
            )
        ]
    if check.method == "fuzzy":
        return [
            ValidationIssue(
                code="citation_fuzzy_match",
                message=(
                    f"{label} '{entity_id}' {field} matched source chunk "
                    f"'{chunk.id}' fuzzily (score {check.score:.3f}, threshold "
                    f"{FUZZY_THRESHOLD:.2f}); verify manually."
                ),
                severity=_FUZZY_MATCH_SEVERITY,
                entity_type=entity_type,
                entity_id=entity_id,
                field=field,
                details={
                    "source_chunk_id": chunk.id,
                    "quote": quote,
                    "method": check.method,
                    "score": check.score,
                    "threshold": FUZZY_THRESHOLD,
                },
            )
        ]
    return []


def validate_claim_citation(
    claim: Claim,
    chunks_by_id: Mapping[str, SourceChunk],
) -> list[ValidationIssue]:
    """Validate one claim's ``exact_quote`` against its referenced chunk.

    Returns ``[]`` when the quote is grounded (exact or normalized substring).
    A fuzzy match returns a single warning issue (the claim is still accepted).
    A missing chunk or unverifiable quote returns a single error issue.
    """
    chunk = chunks_by_id.get(claim.source_chunk_id)
    if chunk is None:
        return [
            _orphan_issue(
                entity_type="claim",
                entity_id=claim.id,
                source_chunk_id=claim.source_chunk_id,
                label="Claim",
            )
        ]
    return _quote_issues(
        entity_type="claim",
        entity_id=claim.id,
        field="exact_quote",
        label="Claim",
        quote=claim.exact_quote,
        chunk=chunk,
    )


def validate_gap_citation(
    gap: CompetitorGap,
    chunks_by_id: Mapping[str, SourceChunk],
) -> list[ValidationIssue]:
    """Validate one gap's ``competitor_quote`` against its referenced chunk."""
    chunk = chunks_by_id.get(gap.source_chunk_id)
    if chunk is None:
        return [
            _orphan_issue(
                entity_type="competitor_gap",
                entity_id=gap.id,
                source_chunk_id=gap.source_chunk_id,
                label="Competitor gap",
            )
        ]
    return _quote_issues(
        entity_type="competitor_gap",
        entity_id=gap.id,
        field="competitor_quote",
        label="Competitor gap",
        quote=gap.competitor_quote,
        chunk=chunk,
    )


def filter_valid_claims(
    claims: Sequence[Claim],
    chunks_by_id: Mapping[str, SourceChunk],
) -> tuple[list[Claim], list[ValidationIssue]]:
    """Keep only citation-valid claims and return every issue encountered.

    Claims whose issues include an error (unverifiable quote or missing chunk)
    are dropped. Fuzzy matches are kept and reported as warning issues.
    """
    kept: list[Claim] = []
    issues: list[ValidationIssue] = []
    for claim in claims:
        claim_issues = validate_claim_citation(claim, chunks_by_id)
        issues.extend(claim_issues)
        if not any(
            issue.severity == ValidationSeverity.error for issue in claim_issues
        ):
            kept.append(claim)
    return kept, issues


def filter_valid_gaps(
    gaps: Sequence[CompetitorGap],
    chunks_by_id: Mapping[str, SourceChunk],
) -> tuple[list[CompetitorGap], list[ValidationIssue]]:
    """Keep only citation-valid gaps and return every issue encountered."""
    kept: list[CompetitorGap] = []
    issues: list[ValidationIssue] = []
    for gap in gaps:
        gap_issues = validate_gap_citation(gap, chunks_by_id)
        issues.extend(gap_issues)
        if not any(issue.severity == ValidationSeverity.error for issue in gap_issues):
            kept.append(gap)
    return kept, issues


def validate_citations(audit: Audit) -> list[ValidationIssue]:
    """Validate every claim and gap citation in ``audit``.

    Source chunk IDs must be unique; duplicates are reported as warnings and
    the first occurrence is used for quote verification.
    """
    issues: list[ValidationIssue] = []
    chunks_by_id: dict[str, SourceChunk] = {}
    for chunk in audit.source_chunks:
        if chunk.id in chunks_by_id:
            issues.append(
                ValidationIssue(
                    code="duplicate_chunk_id",
                    message=(
                        f"Duplicate source chunk id '{chunk.id}'; citation "
                        f"checks use the first occurrence."
                    ),
                    severity=ValidationSeverity.warning,
                    entity_type="source_chunk",
                    entity_id=chunk.id,
                    field="id",
                )
            )
            continue
        chunks_by_id[chunk.id] = chunk

    for claim in audit.claims:
        issues.extend(validate_claim_citation(claim, chunks_by_id))
    for gap in audit.competitor_gaps:
        issues.extend(validate_gap_citation(gap, chunks_by_id))
    return issues
