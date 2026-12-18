"""State-machine and Gate 2 coach tests for Redline GTM.

Exercises the locked input -> gate1 -> gate2 -> final order, HTTP 409
rejection of out-of-order transitions, Gate 1 pending-gap blocking, Gate 2
angle/rationale guards, the ``set_rationale_checker`` hook, and the exact
Gate 2 pushback question from ``gate_coach``.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from app import state_machine
from app.schemas import (
    Audit,
    AuditStage,
    Claim,
    ClaimCategory,
    CompetitorGap,
    GapType,
    Gate2Decision,
    PositioningAngle,
    ProofLevel,
    Severity,
    SourceChunk,
    SourceRole,
    TriageStatus,
    Weight,
)
from app.services import gate_coach

GENERIC_QUESTION = "Which specific buyer segment are you accepting losing here?"
SUBSTANTIVE_RATIONALE = (
    "We accept losing enterprise buyers who need custom contracts because our "
    "14-day deployment and SOC 2 evidence win mid-market sales teams."
)


def _angle(angle_id: str, name: str, conflicts: list[str] | None = None) -> PositioningAngle:
    return PositioningAngle(
        id=angle_id,
        name=name,
        who_it_wins="Mid-market sales teams that need fast, proven deployment.",
        required_proof="Dated deployment evidence and SOC 2 Type II report.",
        gives_up="Enterprise buyers who require custom contracts and long implementations.",
        conflicts_with=conflicts or [],
    )


def _gap(
    gap_id: str,
    status: TriageStatus = TriageStatus.pending,
    *,
    weight: Weight | None = None,
) -> CompetitorGap:
    return CompetitorGap(
        id=gap_id,
        claim_id="aud-sm-test-claim-001",
        competitor_name="Nimbus CRM",
        gap_type=GapType.undercut,
        competitor_quote="Nimbus CRM pricing starts at $35/user/month for Starter.",
        source_chunk_id="aud-sm-test-chunk-001",
        severity=Severity.High,
        triage_status=status,
        user_weight=weight,
    )


def _audit(
    *,
    stage: AuditStage = AuditStage.input,
    gaps: list[CompetitorGap] | None = None,
    angles: list[PositioningAngle] | None = None,
    decision: Gate2Decision | None = None,
) -> Audit:
    return Audit(
        audit_id="aud-sm-test",
        stage=stage,
        source_chunks=[
            SourceChunk(
                id="aud-sm-test-chunk-001",
                audit_id="aud-sm-test",
                role=SourceRole.startup,
                text_snippet="Relay CRM goes live in a guided 14-day deployment.",
            )
        ],
        claims=[
            Claim(
                id="aud-sm-test-claim-001",
                text="Relay CRM goes live in a guided 14-day deployment.",
                category=ClaimCategory.speed,
                proof_level=ProofLevel.Proven,
                source_chunk_id="aud-sm-test-chunk-001",
                exact_quote="guided 14-day deployment",
            )
        ],
        competitor_gaps=list(gaps or []),
        positioning_angles=list(angles or []),
        gate2_decision=decision,
    )


def _two_angles() -> list[PositioningAngle]:
    return [
        _angle("angle-1", "Fastest Path to Value", ["angle-2"]),
        _angle("angle-2", "Proof-First Challenger", ["angle-1"]),
    ]


def _gate2_audit(decision: Gate2Decision | None = None) -> Audit:
    return _audit(
        stage=AuditStage.gate2,
        gaps=[
            _gap("gap-1", TriageStatus.keep, weight=Weight.High),
            _gap("gap-2", TriageStatus.reject),
        ],
        angles=_two_angles(),
        decision=decision,
    )


def _assert_conflict(exc_info: pytest.ExceptionInfo) -> None:
    assert isinstance(exc_info.value, HTTPException)
    assert exc_info.value.status_code == 409
    assert isinstance(exc_info.value.detail, str)
    assert exc_info.value.detail


# ---------------------------------------------------------------------------
# Locked stage order
# ---------------------------------------------------------------------------


def test_one_step_forward_transitions_are_allowed():
    state_machine.validate_transition(AuditStage.input, AuditStage.gate1)
    state_machine.validate_transition(AuditStage.gate1, AuditStage.gate2)
    state_machine.validate_transition(AuditStage.gate2, AuditStage.final)


def test_locked_transition_flow_input_gate1_gate2_final():
    audit = _audit(
        stage=AuditStage.input,
        gaps=[
            _gap("gap-1", TriageStatus.keep, weight=Weight.High),
            _gap("gap-2", TriageStatus.reject),
        ],
        angles=_two_angles(),
    )

    at_gate1 = state_machine.transition_audit(audit, AuditStage.gate1)
    assert at_gate1.stage == AuditStage.gate1
    assert audit.stage == AuditStage.input  # input is never mutated

    at_gate2 = state_machine.transition_audit(at_gate1, AuditStage.gate2)
    assert at_gate2.stage == AuditStage.gate2
    assert at_gate2.gate2_decision is None

    decision = Gate2Decision(
        selected_angle_id="angle-1",
        rationale=SUBSTANTIVE_RATIONALE,
        approved=True,
    )
    at_final = state_machine.transition_audit(at_gate2, AuditStage.final, decision)
    assert at_final.stage == AuditStage.final
    assert at_final.gate2_decision == decision
    assert at_gate2.stage == AuditStage.gate2  # input is never mutated


@pytest.mark.parametrize(
    ("current", "requested"),
    [
        (AuditStage.input, AuditStage.input),
        (AuditStage.input, AuditStage.gate2),
        (AuditStage.input, AuditStage.final),
        (AuditStage.gate1, AuditStage.input),
        (AuditStage.gate1, AuditStage.gate1),
        (AuditStage.gate1, AuditStage.final),
        (AuditStage.gate2, AuditStage.input),
        (AuditStage.gate2, AuditStage.gate1),
        (AuditStage.gate2, AuditStage.gate2),
        (AuditStage.final, AuditStage.input),
        (AuditStage.final, AuditStage.gate1),
        (AuditStage.final, AuditStage.gate2),
        (AuditStage.final, AuditStage.final),
    ],
)
def test_invalid_stage_transitions_raise_409(current, requested):
    with pytest.raises(HTTPException) as exc_info:
        state_machine.validate_transition(current, requested)
    _assert_conflict(exc_info)

    audit = _audit(
        stage=current,
        gaps=[_gap("gap-1", TriageStatus.keep)],
        angles=_two_angles(),
    )
    with pytest.raises(HTTPException) as exc_info:
        state_machine.transition_audit(audit, requested)
    _assert_conflict(exc_info)


# ---------------------------------------------------------------------------
# Gate 1: evidence triage
# ---------------------------------------------------------------------------


def test_gate1_blocked_while_any_gap_is_pending():
    audit = _audit(
        stage=AuditStage.gate1,
        gaps=[
            _gap("gap-1", TriageStatus.keep),
            _gap("gap-2", TriageStatus.pending),
            _gap("gap-3", TriageStatus.reject),
        ],
    )
    assert state_machine.pending_gap_ids(audit) == ["gap-2"]
    assert state_machine.can_advance_to_gate2(audit) is False

    with pytest.raises(HTTPException) as exc_info:
        state_machine.transition_audit(audit, AuditStage.gate2)
    _assert_conflict(exc_info)
    assert "Gate 1 is not cleared" in exc_info.value.detail
    assert "gap-2" in exc_info.value.detail


@pytest.mark.parametrize(
    ("first_status", "second_status"),
    [
        (TriageStatus.keep, TriageStatus.keep),
        (TriageStatus.keep, TriageStatus.reject),
        (TriageStatus.reject, TriageStatus.keep),
        (TriageStatus.reject, TriageStatus.reject),
    ],
)
def test_gate1_allowed_once_all_gaps_keep_or_reject(first_status, second_status):
    audit = _audit(
        stage=AuditStage.gate1,
        gaps=[_gap("gap-1", first_status), _gap("gap-2", second_status)],
    )
    assert state_machine.pending_gap_ids(audit) == []
    assert state_machine.can_advance_to_gate2(audit) is True

    advanced = state_machine.transition_audit(audit, AuditStage.gate2)
    assert advanced.stage == AuditStage.gate2


# ---------------------------------------------------------------------------
# Gate 2: forced positioning trade-off
# ---------------------------------------------------------------------------


def test_gate2_blocked_without_any_decision():
    audit = _gate2_audit(decision=None)
    blockers = state_machine.gate2_blockers(audit)
    assert any("no Gate 2 decision" in blocker for blocker in blockers)
    assert state_machine.can_advance_to_final(audit) is False

    with pytest.raises(HTTPException) as exc_info:
        state_machine.transition_audit(audit, AuditStage.final)
    _assert_conflict(exc_info)
    assert "Gate 2 is not cleared" in exc_info.value.detail


def test_gate2_blocked_without_selected_angle_id():
    decision = Gate2Decision(
        selected_angle_id="",
        rationale=SUBSTANTIVE_RATIONALE,
    )
    audit = _gate2_audit(decision=decision)
    blockers = state_machine.gate2_blockers(audit)
    assert any("no positioning angle is selected" in blocker for blocker in blockers)
    assert state_machine.can_advance_to_final(audit) is False

    with pytest.raises(HTTPException) as exc_info:
        state_machine.transition_audit(audit, AuditStage.final)
    _assert_conflict(exc_info)


def test_gate2_blocked_with_invalid_angle_id():
    decision = Gate2Decision(
        selected_angle_id="angle-does-not-exist",
        rationale=SUBSTANTIVE_RATIONALE,
    )
    audit = _gate2_audit(decision=decision)
    blockers = state_machine.gate2_blockers(audit)
    assert any("does not match any positioning angle" in blocker for blocker in blockers)
    assert state_machine.can_advance_to_final(audit) is False

    with pytest.raises(HTTPException) as exc_info:
        state_machine.transition_audit(audit, AuditStage.final)
    _assert_conflict(exc_info)


@pytest.mark.parametrize(
    "generic_rationale",
    [
        "",
        "   ",
        "sounds best",
        "  SOUNDS BEST!! ",
        "it feels right",
        "looks good",
        "too short",
        "best option",
    ],
)
def test_gate2_blocked_with_empty_or_generic_rationale(generic_rationale):
    decision = Gate2Decision(
        selected_angle_id="angle-1",
        rationale=generic_rationale,
    )
    audit = _gate2_audit(decision=decision)
    blockers = state_machine.gate2_blockers(audit)
    if not generic_rationale.strip():
        assert any("rationale is empty" in blocker for blocker in blockers)
    else:
        assert any("too generic" in blocker for blocker in blockers)
    assert state_machine.can_advance_to_final(audit) is False

    with pytest.raises(HTTPException) as exc_info:
        state_machine.transition_audit(audit, AuditStage.final)
    _assert_conflict(exc_info)
    assert "Gate 2 is not cleared" in exc_info.value.detail


def test_gate2_approved_with_substantive_rationale():
    decision = Gate2Decision(
        selected_angle_id="angle-1",
        rationale=SUBSTANTIVE_RATIONALE,
        approved=True,
    )
    audit = _gate2_audit(decision=decision)
    assert state_machine.gate2_blockers(audit) == []
    assert state_machine.can_advance_to_final(audit) is True

    advanced = state_machine.transition_audit(audit, AuditStage.final)
    assert advanced.stage == AuditStage.final
    assert advanced.gate2_decision == decision
    assert audit.stage == AuditStage.gate2


def test_gate2_uses_supplied_decision_over_stored_decision():
    stored = Gate2Decision(selected_angle_id="angle-1", rationale="sounds best")
    audit = _gate2_audit(decision=stored)
    assert state_machine.can_advance_to_final(audit) is False

    supplied = Gate2Decision(
        selected_angle_id="angle-2",
        rationale=SUBSTANTIVE_RATIONALE,
        approved=True,
    )
    assert state_machine.can_advance_to_final(audit, supplied) is True
    advanced = state_machine.transition_audit(audit, AuditStage.final, supplied)
    assert advanced.stage == AuditStage.final
    assert advanced.gate2_decision == supplied


def test_gate2_blocked_when_gaps_pending_even_with_valid_angle_and_rationale():
    audit = _audit(
        stage=AuditStage.gate2,
        gaps=[_gap("gap-1", TriageStatus.pending)],
        angles=_two_angles(),
        decision=Gate2Decision(
            selected_angle_id="angle-1",
            rationale=SUBSTANTIVE_RATIONALE,
            approved=True,
        ),
    )
    blockers = state_machine.gate2_blockers(audit)
    assert any("still pending" in blocker for blocker in blockers)
    assert state_machine.can_advance_to_final(audit) is False
    with pytest.raises(HTTPException) as exc_info:
        state_machine.transition_audit(audit, AuditStage.final)
    _assert_conflict(exc_info)


# ---------------------------------------------------------------------------
# Hooks and require_stage
# ---------------------------------------------------------------------------


def test_rationale_checker_hook_installed_and_cleared():
    calls: list[tuple[str, str]] = []

    def checker(rationale: str, audit: Audit) -> bool:
        calls.append((rationale, audit.audit_id))
        return rationale == "approved by hook"

    audit = _gate2_audit(
        decision=Gate2Decision(selected_angle_id="angle-1", rationale="plain text")
    )
    state_machine.set_rationale_checker(checker)
    try:
        assert state_machine.can_advance_to_final(audit) is False
        assert calls == [("plain text", "aud-sm-test")]

        audit_with_hook_rationale = _gate2_audit(
            decision=Gate2Decision(
                selected_angle_id="angle-1",
                rationale="approved by hook",
            )
        )
        assert state_machine.can_advance_to_final(audit_with_hook_rationale) is True
        assert calls[-1] == ("approved by hook", "aud-sm-test")
    finally:
        state_machine.set_rationale_checker(None)

    # After clearing the hook, the default gate_coach substance check applies.
    assert state_machine.can_advance_to_final(audit) is False
    substantive = _gate2_audit(
        decision=Gate2Decision(
            selected_angle_id="angle-1",
            rationale=SUBSTANTIVE_RATIONALE,
        )
    )
    assert state_machine.can_advance_to_final(substantive) is True


def test_default_rationale_substance_check_fallback():
    audit = _gate2_audit()
    assert state_machine.default_rationale_substance_check("sounds best", audit) is False
    assert state_machine.default_rationale_substance_check("too short", audit) is False
    assert (
        state_machine.default_rationale_substance_check(
            SUBSTANTIVE_RATIONALE, audit
        )
        is True
    )


def test_require_stage_raises_409_on_wrong_stage():
    audit_at_gate1 = _audit(stage=AuditStage.gate1)
    state_machine.require_stage(audit_at_gate1, AuditStage.gate1)

    for expected in (AuditStage.gate2, AuditStage.final, AuditStage.input):
        with pytest.raises(HTTPException) as exc_info:
            state_machine.require_stage(audit_at_gate1, expected)
        _assert_conflict(exc_info)
        assert audit_at_gate1.audit_id in exc_info.value.detail


# ---------------------------------------------------------------------------
# gate_coach pushback and selection validation
# ---------------------------------------------------------------------------


def test_gate_coach_pushback_returns_exact_single_question():
    audit = _gate2_audit()
    assert gate_coach.generic_rationale_feedback() == GENERIC_QUESTION
    assert gate_coach.generic_rationale_feedback(audit.positioning_angles[0]) == (
        GENERIC_QUESTION
    )
    assert gate_coach.GENERIC_RATIONALE_FEEDBACK == GENERIC_QUESTION

    result = gate_coach.evaluate_gate2_rationale(audit, "angle-1", "sounds best")
    assert result.approved is False
    assert result.coach_feedback == GENERIC_QUESTION
    assert result.coach_feedback.count("?") == 1
    assert any(issue.code == "generic_rationale" for issue in result.validation_issues)


@pytest.mark.parametrize(
    "generic_rationale",
    ["sounds best", "  SOUNDS BEST!! ", "it feels right", "looks good", "pick it"],
)
def test_gate_coach_rejects_generic_rationale_regardless_of_punctuation(
    generic_rationale,
):
    audit = _gate2_audit()
    result = gate_coach.evaluate_gate2_rationale(
        audit, "angle-1", generic_rationale
    )
    assert result.approved is False
    assert result.coach_feedback == GENERIC_QUESTION
    assert any(issue.code == "generic_rationale" for issue in result.validation_issues)


def test_gate_coach_rejects_invalid_angle_selection():
    audit = _gate2_audit()
    result = gate_coach.evaluate_gate2_rationale(
        audit, "missing-angle", SUBSTANTIVE_RATIONALE
    )
    assert result.approved is False
    assert result.coach_feedback is None
    codes = [issue.code for issue in result.validation_issues]
    assert codes == ["invalid_angle_selection"]
    assert result.validation_issues[0].severity.value == "error"


def test_gate_coach_approves_substantive_rationale():
    audit = _gate2_audit()
    result = gate_coach.evaluate_gate2_rationale(
        audit, "angle-1", SUBSTANTIVE_RATIONALE
    )
    assert result.approved is True
    assert result.coach_feedback is None
    assert all(issue.code != "generic_rationale" for issue in result.validation_issues)
