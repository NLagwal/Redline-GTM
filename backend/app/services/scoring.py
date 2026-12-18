"""Deterministic Stage 2 scoring for Redline GTM.

Scores are computed in pure Python from persisted evidence records; no LLM
call is involved and inputs are never mutated.

Formulas
--------
``proof_coverage_ratio``
    ``proven_claims / total_claims`` clamped to ``[0, 1]`` and rounded to 4
    decimals; ``0.0`` when there are no claims. Only claims with
    ``proof_level == ProofLevel.Proven`` count as proven.

``differentiation_score`` (0-100)
    ``100 * mean(gap_weight)`` over the supplied gaps (``0.0`` when empty),
    rounded to 2 decimals and clamped to ``[0, 100]``, where::

        gap_weight = GAP_TYPE_WEIGHTS[gap_type]
                   * SEVERITY_WEIGHTS[severity]
                   * user_weight_factor

    ``user_weight_factor`` is ``USER_WEIGHT_WEIGHTS[user_weight]`` when the
    founder set a ``user_weight`` and ``DEFAULT_USER_WEIGHT`` otherwise.

Active gap set
--------------
``active_gaps`` mirrors Gate 1 triage: while every gap is ``pending`` (before
triage), all gaps are active; once any gap has been triaged, only ``keep``
gaps are active. ``compute_audit_scores`` applies this rule.
``compute_scores`` / ``compute_differentiation_score`` score exactly the gaps
they are given so callers can score any candidate set.
"""
from __future__ import annotations

from collections.abc import Sequence

from pydantic import Field

from ..schemas import (
    Audit,
    Claim,
    CompetitorGap,
    GapType,
    ProofLevel,
    Severity,
    StrictModel,
    TriageStatus,
    Weight,
)

# Multipliers for the three differentiation factors (each in (0, 1]).
GAP_TYPE_WEIGHTS: dict[GapType, float] = {
    GapType.advantage: 1.0,
    GapType.undercut: 0.8,
    GapType.credibility_gap: 0.7,
    GapType.commodity_noise: 0.2,
}
SEVERITY_WEIGHTS: dict[Severity, float] = {
    Severity.High: 1.0,
    Severity.Medium: 0.65,
    Severity.Low: 0.35,
}
USER_WEIGHT_WEIGHTS: dict[Weight, float] = {
    Weight.High: 1.0,
    Weight.Medium: 0.7,
    Weight.Low: 0.4,
}

#: Factor used when the founder has not set ``CompetitorGap.user_weight``.
DEFAULT_USER_WEIGHT = 0.75


class ScoreResult(StrictModel):
    """Deterministic Stage 2 scores for a claim/gap evidence set."""

    differentiation_score: float = Field(ge=0.0, le=100.0)
    proof_coverage_ratio: float = Field(ge=0.0, le=1.0)


def compute_proof_coverage_ratio(claims: Sequence[Claim]) -> float:
    """Return proven claims / total claims in ``[0, 1]`` (0.0 when empty)."""
    total = len(claims)
    if total == 0:
        return 0.0
    proven = sum(1 for claim in claims if claim.proof_level == ProofLevel.Proven)
    ratio = max(0.0, min(1.0, proven / total))
    return round(ratio, 4)


def gap_differentiation_weight(gap: CompetitorGap) -> float:
    """Return the combined deterministic weight of one competitor gap."""
    gap_type_factor = GAP_TYPE_WEIGHTS[gap.gap_type]
    severity_factor = SEVERITY_WEIGHTS[gap.severity]
    user_weight_factor = (
        DEFAULT_USER_WEIGHT
        if gap.user_weight is None
        else USER_WEIGHT_WEIGHTS[gap.user_weight]
    )
    return gap_type_factor * severity_factor * user_weight_factor


def compute_differentiation_score(gaps: Sequence[CompetitorGap]) -> float:
    """Return ``100 * mean(gap_differentiation_weight)`` in ``[0, 100]``.

    Returns ``0.0`` when ``gaps`` is empty.
    """
    total = len(gaps)
    if total == 0:
        return 0.0
    mean_weight = sum(gap_differentiation_weight(gap) for gap in gaps) / total
    score = max(0.0, min(100.0, mean_weight * 100.0))
    return round(score, 2)


def active_gaps(audit: Audit) -> list[CompetitorGap]:
    """Return the gaps that count for scoring given the audit's triage state.

    While every gap is ``pending`` (Gate 1 not started), all gaps are active.
    Once any gap has been triaged, only ``keep`` gaps are active.
    """
    gaps = audit.competitor_gaps
    if any(gap.triage_status != TriageStatus.pending for gap in gaps):
        return [gap for gap in gaps if gap.triage_status == TriageStatus.keep]
    return list(gaps)


def compute_scores(
    claims: Sequence[Claim],
    gaps: Sequence[CompetitorGap],
) -> ScoreResult:
    """Compute both Stage 2 scores for the supplied claims and gaps."""
    return ScoreResult(
        differentiation_score=compute_differentiation_score(gaps),
        proof_coverage_ratio=compute_proof_coverage_ratio(claims),
    )


def compute_audit_scores(audit: Audit) -> ScoreResult:
    """Compute Stage 2 scores for an audit using its active (triaged) gaps."""
    return compute_scores(audit.claims, active_gaps(audit))
