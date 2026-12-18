"""Responsible-AI bias disclosures for Redline GTM.

Deterministic disclosure rules (no LLM):

1. **Negative VoC skew** — when voice-of-customer sources (``SourceRole.voc``
   chunks, plus optional ``extra_text``) skew heavily negative, attach a
   complaint/survivorship-bias disclosure. Sentiment is measured by counting
   negative and positive marker occurrences with the regex patterns below; the
   negative ratio is ``negative / (negative + positive)`` and the disclosure
   fires when it is >= ``NEGATIVE_SKEW_THRESHOLD`` (0.6), or when every marker
   found is negative and there are at least two of them.
2. **Unverified founder assertions** — claims whose ``proof_level`` is
   ``Vague`` or ``Unbacked`` and whose chunk belongs to the startup
   (``SourceRole.startup``) get a disclosure distinguishing founder assertions
   from independently validated evidence.
3. **No VoC supplied** — when some audit evidence exists but no VoC chunks or
   ``extra_text`` were provided, disclose that conclusions rely on
   vendor-authored pages.

Disclosures are returned in the order above, without duplicates.
"""
from __future__ import annotations

import re
from collections.abc import Sequence

from ..schemas import (
    Claim,
    CompetitorGap,
    ProofLevel,
    SourceChunk,
    SourceRole,
)

#: Negative-marker share at or above which VoC input is considered skewed.
NEGATIVE_SKEW_THRESHOLD = 0.6

# Raw marker stems, kept for discoverability; matching uses the compiled
# patterns below so inflections count without substring false positives.
# "dislike", "limited", "problem", and "issue" extend the core list with
# common public-review complaint terms.
NEGATIVE_SENTIMENT_MARKERS: tuple[str, ...] = (
    "hate",
    "frustrat",
    "bug",
    "slow",
    "expensive",
    "cancel",
    "terrible",
    "worst",
    "can't",
    "won't",
    "never",
    "broken",
    "down",
    "complaint",
    "refund",
    "disappoint",
    "crash",
    "missing",
    "confus",
    "dislike",
    "limited",
    "problem",
    "issue",
)
POSITIVE_SENTIMENT_MARKERS: tuple[str, ...] = (
    "love",
    "great",
    "excellent",
    "recommend",
    "works well",
    "easy",
    "happy",
    "good",
    "fast",
    "reliable",
)

_NEGATIVE_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(pattern)
    for pattern in (
        r"\bhate(?:s|d)?\b",
        r"\bfrustrat\w*",
        r"\bbug(?:s|gy)?\b",
        r"\bslow\w*",
        r"\bexpensiv\w*",
        r"\bcancel(?:l?ed|l?ing|s|lation)?\b",
        r"\bterribl\w*",
        r"\bworst\b",
        r"\bcan(?:'?t|not)\b",
        r"\bwon'?t\b",
        r"\bnever\b",
        r"\bbroken\b",
        r"\bdown(?:time)?\b",
        r"\bcomplain(?:t|ts|ed|ing|s)?\b",
        r"\brefund(?:s|ed|ing)?\b",
        r"\bdisappoint\w*",
        r"\bcrash(?:es|ed|ing)?\b",
        r"\bmissing\b",
        r"\bconfus\w*",
        r"\bdislik(?:e|es|ed|ing)\b",
        r"\blimit(?:ed|s|ation|ations)?\b",
        r"\bproblem(?:s|atic)?\b",
        r"\bissue(?:s|d)?\b",
    )
)
_POSITIVE_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(pattern)
    for pattern in (
        r"\blove\w*",
        r"\bgreat\b",
        r"\bexcellen\w*",
        r"\brecommend\w*",
        r"\bworks? well\b",
        r"\beas(?:y|ier|iest|ily)\b",
        r"\bhapp(?:y|ier|iest|ily)\b",
        r"\bgood\b",
        r"\bfast(?:er|est|ly)?\b",
        r"\breliab\w*",
    )
)

_APOSTROPHE_TRANSLATION = str.maketrans(
    {"\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'"}
)
_WHITESPACE_RE = re.compile(r"\s+")


def _normalize_sentiment_text(text: str) -> str:
    """Lowercase, fold curly apostrophes, and collapse whitespace."""
    return _WHITESPACE_RE.sub(" ", text.translate(_APOSTROPHE_TRANSLATION).lower())


def _count_pattern_hits(text: str, patterns: Sequence[re.Pattern[str]]) -> int:
    return sum(len(pattern.findall(text)) for pattern in patterns)


def _sentiment_counts(texts: Sequence[str]) -> tuple[int, int]:
    """Return total ``(negative, positive)`` sentiment marker occurrences."""
    negative = 0
    positive = 0
    for text in texts:
        normalized = _normalize_sentiment_text(text)
        negative += _count_pattern_hits(normalized, _NEGATIVE_PATTERNS)
        positive += _count_pattern_hits(normalized, _POSITIVE_PATTERNS)
    return negative, positive


def detect_bias_disclosures(
    chunks: Sequence[SourceChunk],
    claims: Sequence[Claim] = (),
    gaps: Sequence[CompetitorGap] = (),
    extra_text: str | None = None,
) -> list[str]:
    """Return deterministic bias disclosures for an audit's evidence.

    ``chunks`` should be the audit's full ``source_chunks`` list so startup
    role membership can be resolved for ``claims``. ``extra_text`` is scanned
    for negative sentiment as an additional VoC input. ``gaps`` is accepted so
    callers can pass the audit context in one call; it also counts as audit
    evidence for the "no VoC supplied" disclosure.
    """
    disclosures: list[str] = []

    voc_chunks = [chunk for chunk in chunks if chunk.role == SourceRole.voc]
    extra = (extra_text or "").strip()
    voc_texts = [chunk.text_snippet for chunk in voc_chunks]
    if extra:
        voc_texts.append(extra)
    voc_chunk_count = len(voc_chunks) + (1 if extra else 0)

    if voc_texts:
        negative, positive = _sentiment_counts(voc_texts)
        total_markers = negative + positive
        if total_markers > 0:
            negative_ratio = negative / total_markers
            all_negative_with_evidence = positive == 0 and negative >= 2
            if negative_ratio >= NEGATIVE_SKEW_THRESHOLD or all_negative_with_evidence:
                percent = round(negative_ratio * 100)
                disclosures.append(
                    "Voice-of-customer signal is skewed heavily negative "
                    f"({percent}% negative sentiment markers across "
                    f"{voc_chunk_count} review/VoC chunks); public review "
                    "forums over-represent complaints, so treat these gaps as "
                    "directional rather than representative."
                )

    chunks_by_id = {chunk.id: chunk for chunk in chunks}
    unverified_startup_claims = 0
    for claim in claims:
        if claim.proof_level not in (ProofLevel.Vague, ProofLevel.Unbacked):
            continue
        chunk = chunks_by_id.get(claim.source_chunk_id)
        if chunk is not None and chunk.role == SourceRole.startup:
            unverified_startup_claims += 1
    if unverified_startup_claims:
        disclosures.append(
            "Startup claims with proof level Vague or Unbacked are unverified "
            "founder assertions, not independently validated evidence; "
            "distinguish them from competitor evidence and proof-backed claims."
        )

    if not voc_texts and (chunks or claims or gaps):
        disclosures.append(
            "No independent voice-of-customer input was supplied; conclusions "
            "rely on vendor-authored pages."
        )

    return disclosures
