"""Locked audit stage machine for Redline GTM.

Stages progress strictly one step at a time::

    input -> gate1 -> gate2 -> final

- ``gate1`` (Evidence Triage) is blocked until every ``CompetitorGap`` has
  been triaged (``keep`` or ``reject``; no ``pending`` gaps).
- ``gate2`` (Forced Positioning Trade-off) is blocked until exactly one
  ``PositioningAngle`` is selected, the rationale passes a minimum substance
  check, and no gaps remain pending.

Out-of-order or blocked transitions raise ``HTTPException(409 Conflict)``.
The functions in this module are pure state helpers: they never touch the
database and never mutate their inputs.

Gate 2 rationale hook
---------------------
``can_advance_to_final`` resolves a rationale substance checker lazily: if
``app.services.gate_coach.validate_rationale_substance(rationale, audit) -> bool``
exists it is used; otherwise a deterministic fallback
(``default_rationale_substance_check``) is used so this module works before
``gate_coach`` is implemented. Tests can inject a checker with
``set_rationale_checker``.
"""
from __future__ import annotations

import re
from typing import Callable

from fastapi import HTTPException, status

from .schemas import (
    Audit,
    AuditStage,
    Gate2Decision,
    PositioningAngle,
    TriageStatus,
    utcnow,
)

MIN_RATIONALE_WORDS = 6

STAGE_ORDER: dict[AuditStage, int] = {
    AuditStage.input: 0,
    AuditStage.gate1: 1,
    AuditStage.gate2: 2,
    AuditStage.final: 3,
}

NEXT_STAGE: dict[AuditStage, AuditStage | None] = {
    AuditStage.input: AuditStage.gate1,
    AuditStage.gate1: AuditStage.gate2,
    AuditStage.gate2: AuditStage.final,
    AuditStage.final: None,
}

_GENERIC_RATIONALES = frozenset(
    {
        "sounds best",
        "sounds good",
        "best option",
        "feels right",
        "it feels right",
        "i like it",
        "i like this",
        "looks good",
        "seems best",
        "this is better",
        "it is better",
        "just pick it",
    }
)

RationaleSubstanceCheck = Callable[[str, Audit], bool]

_rationale_checker: RationaleSubstanceCheck | None = None


def _as_stage(value: AuditStage | str) -> AuditStage:
    if isinstance(value, AuditStage):
        return value
    return AuditStage(value)


# ---------------------------------------------------------------------------
# Rationale substance hook
# ---------------------------------------------------------------------------


def default_rationale_substance_check(rationale: str, audit: Audit) -> bool:
    """Deterministic fallback used while ``services.gate_coach`` is absent.

    Requires at least ``MIN_RATIONALE_WORDS`` words and rejects a short list
    of generic non-reasons. Once ``services.gate_coach`` exists, its
    ``validate_rationale_substance`` replaces this fallback.
    """
    normalized = re.sub(r"\s+", " ", (rationale or "").strip().lower())
    normalized = normalized.strip(" .!?,;:-")
    if not normalized or normalized in _GENERIC_RATIONALES:
        return False
    words = re.findall(r"[a-z0-9']+", normalized)
    return len(words) >= MIN_RATIONALE_WORDS


def set_rationale_checker(checker: RationaleSubstanceCheck | None) -> None:
    """Install (or clear with ``None``) a custom rationale checker (tests/DI)."""
    global _rationale_checker
    _rationale_checker = checker


def _resolve_rationale_checker() -> RationaleSubstanceCheck:
    if _rationale_checker is not None:
        return _rationale_checker
    try:
        from .services.gate_coach import validate_rationale_substance
    except ImportError:
        return default_rationale_substance_check
    return validate_rationale_substance


# ---------------------------------------------------------------------------
# Transition validators (pure content checks; no stage checks)
# ---------------------------------------------------------------------------


def pending_gap_ids(audit: Audit) -> list[str]:
    """IDs of competitor gaps that still need a Gate 1 keep/reject decision."""
    return [
        gap.id
        for gap in audit.competitor_gaps
        if gap.triage_status == TriageStatus.pending
    ]


def can_advance_to_gate2(audit: Audit) -> bool:
    """Gate 1 guard: every ``CompetitorGap`` must be triaged (no ``pending``)."""
    return not pending_gap_ids(audit)


def _selected_angles(
    audit: Audit, decision: Gate2Decision | None
) -> list[PositioningAngle]:
    resolved = decision if decision is not None else audit.gate2_decision
    if resolved is None:
        return []
    selected_id = (resolved.selected_angle_id or "").strip()
    if not selected_id:
        return []
    return [angle for angle in audit.positioning_angles if angle.id == selected_id]


def gate2_blockers(
    audit: Audit, decision: Gate2Decision | None = None
) -> list[str]:
    """Human-readable reasons the audit cannot advance to ``final`` yet.

    Returns an empty list when Gate 2 is cleared. When ``decision`` is omitted
    the audit's stored ``gate2_decision`` is used.
    """
    resolved = decision if decision is not None else audit.gate2_decision
    blockers: list[str] = []
    pending = pending_gap_ids(audit)
    if pending:
        blockers.append(
            f"{len(pending)} competitor gap(s) still pending ({', '.join(pending)})"
        )
    if resolved is None:
        blockers.append("no Gate 2 decision has been recorded")
        return blockers

    selected_id = (resolved.selected_angle_id or "").strip()
    if not selected_id:
        blockers.append("no positioning angle is selected")
    else:
        matches = _selected_angles(audit, resolved)
        if not matches:
            blockers.append(
                f"selected_angle_id {selected_id!r} does not match any positioning angle"
            )
        elif len(matches) > 1:
            blockers.append(
                f"selected_angle_id {selected_id!r} matches multiple positioning angles; "
                "select exactly one"
            )

    rationale = (resolved.rationale or "").strip()
    if not rationale:
        blockers.append("rationale is empty")
    elif not bool(_resolve_rationale_checker()(resolved.rationale, audit)):
        blockers.append("rationale is too generic to justify the trade-off")
    return blockers


def can_advance_to_final(
    audit: Audit, decision: Gate2Decision | None = None
) -> bool:
    """Gate 2 guard.

    Requires: no pending competitor gaps, exactly one ``PositioningAngle``
    selected by the decision, and a rationale that passes the substance check
    (``services.gate_coach`` when available). When ``decision`` is omitted the
    audit's stored ``gate2_decision`` is used.
    """
    return not gate2_blockers(audit, decision)


# ---------------------------------------------------------------------------
# Locked stage transitions (raise HTTP 409 on violation)
# ---------------------------------------------------------------------------


def validate_transition(
    current_stage: AuditStage | str, requested_stage: AuditStage | str
) -> None:
    """Enforce the locked one-step stage order.

    Raises ``HTTPException(409)`` when ``requested_stage`` is not the immediate
    next stage after ``current_stage`` (skipping, repeating, regressing, or
    leaving ``final`` are all rejected).
    """
    current = _as_stage(current_stage)
    requested = _as_stage(requested_stage)
    expected = NEXT_STAGE[current]
    if expected is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Audit is already at final stage '{current.value}'; "
                "no further stage transition is allowed."
            ),
        )
    if requested != expected:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Invalid stage transition from '{current.value}' to "
                f"'{requested.value}'; the only allowed next stage is "
                f"'{expected.value}'."
            ),
        )


def require_stage(audit: Audit, expected_stage: AuditStage | str) -> None:
    """Raise ``HTTPException(409)`` unless the audit is in ``expected_stage``.

    Use at the start of stage-bound actions (e.g. gap triage requires
    ``gate1``, submitting a positioning decision requires ``gate2``, exports
    require ``final``).
    """
    expected = _as_stage(expected_stage)
    if audit.stage != expected:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Audit '{audit.audit_id}' is at stage '{audit.stage.value}', "
                f"but this action requires stage '{expected.value}'."
            ),
        )


def transition_audit(
    audit: Audit,
    requested_stage: AuditStage | str,
    decision: Gate2Decision | None = None,
) -> Audit:
    """Return a copy of ``audit`` in ``requested_stage`` (input not mutated).

    Enforces the locked stage order and the active gate guard. When moving to
    ``final`` a supplied ``decision`` is recorded on the returned copy. Raises
    ``HTTPException(409)`` for out-of-order transitions or unmet gate guards.
    """
    requested = _as_stage(requested_stage)
    validate_transition(audit.stage, requested)

    if requested == AuditStage.gate2 and not can_advance_to_gate2(audit):
        pending = pending_gap_ids(audit)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Gate 1 is not cleared: {len(pending)} competitor gap(s) still "
                f"pending ({', '.join(pending)})."
            ),
        )

    if requested == AuditStage.final:
        blockers = gate2_blockers(audit, decision)
        if blockers:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Gate 2 is not cleared: " + "; ".join(blockers) + ".",
            )

    updates: dict[str, object] = {"stage": requested, "updated_at": utcnow()}
    if requested == AuditStage.final and decision is not None:
        updates["gate2_decision"] = decision
    return audit.model_copy(update=updates)
