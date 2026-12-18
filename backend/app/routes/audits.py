"""REST endpoints for Redline GTM audits.

Lifecycle
---------
``POST /api/audits``            ingest startup + 2-3 competitor sources, run
                                Stage 2 extraction, land at ``gate1``.
``POST /api/audits/demo``       offline preloaded demo corpus (no network, no
                                paid APIs), same pipeline, lands at ``gate1``.
``GET  /api/audits``            list audits, newest updated first.
``GET  /api/audits/{id}``       full audit aggregate.
``GET  /api/audits/{id}/history`` persisted snapshot trail, oldest first.
``PATCH /api/audits/{id}/gaps/{gap_id}``
                                Gate 1 triage (keep/reject, weight, note).
``POST /api/audits/{id}/advance``
                                locked one-step stage advance.
``POST /api/audits/{id}/gate2/decision``
                                Gate 2 angle selection + rationale coaching;
                                approves and synthesizes the brief when the
                                rationale is substantive.
``GET  /api/audits/{id}/export``
                                Markdown or base64 PDF export of the brief.

``main.py`` mounts this router under ``/api`` while the router itself owns
the ``/audits`` prefix, so every route resolves to ``/api/audits...``.
Out-of-order actions raise ``409 Conflict`` through ``state_machine``; unknown
audit or gap IDs raise ``404 Not Found``.
"""
from __future__ import annotations

import base64
import uuid
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException, status

from .. import db, state_machine
from ..config import Settings, get_settings
from ..schemas import (
    AdvanceAuditRequest,
    Audit,
    AuditHistoryResponse,
    AuditListResponse,
    AuditStage,
    AuditState,
    CompetitorGap,
    CreateAuditRequest,
    CreateAuditResponse,
    ExportFormat,
    ExportResponse,
    Gate2Decision,
    Gate2DecisionRequest,
    Gate2DecisionResponse,
    GapTriageUpdateRequest,
    GapTriageUpdateResponse,
    SourceInput,
    SourceRole,
    utcnow,
)
from ..services import gate_coach, scoring, synthesizer
from ..demo_corpus import demo_sources
from ..services.extractor import extract_audit
from ..services.scraper import ingest_sources

router = APIRouter(prefix="/audits", tags=["audits"])


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _require_audit(audit_id: str) -> Audit:
    audit = db.get_audit(audit_id)
    if audit is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Audit '{audit_id}' not found.",
        )
    return audit


def _host_from_url(url: str | None) -> str | None:
    if not url:
        return None
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return None
    host = (parsed.netloc or "").lower()
    if "@" in host:
        host = host.rsplit("@", 1)[-1]
    host = host.split(":", 1)[0]
    if host.startswith("www."):
        host = host[4:]
    return host or None


def _source_display_name(source: SourceInput, fallback: str) -> str:
    name = (source.name or "").strip()
    if name:
        return name
    host = _host_from_url(source.source_url)
    if host:
        return host
    return fallback


def _initial_competitor_names(competitors: list[SourceInput]) -> list[str]:
    return [
        _source_display_name(source, f"Competitor {index}")
        for index, source in enumerate(competitors, start=1)
    ]


def _resolve_competitor_names(
    competitors: list[SourceInput],
    gaps: list[CompetitorGap],
) -> list[str]:
    """Use supplied names/hosts, inferring unnamed raw-text competitors from gaps."""
    inferred: list[str] = []
    for gap in gaps:
        name = (gap.competitor_name or "").strip()
        if name and name not in inferred:
            inferred.append(name)

    names: list[str] = []
    used: set[str] = set()
    cursor = 0
    for index, source in enumerate(competitors, start=1):
        name = (source.name or "").strip() or (_host_from_url(source.source_url) or "")
        if not name:
            while cursor < len(inferred) and inferred[cursor] in used:
                cursor += 1
            if cursor < len(inferred):
                name = inferred[cursor]
                cursor += 1
            else:
                name = f"Competitor {index}"
        names.append(name)
        used.add(name)
    return names


def _to_audit_state(audit: Audit) -> AuditState:
    return AuditState(
        audit_id=audit.audit_id,
        created_at=audit.created_at,
        updated_at=audit.updated_at,
        stage=audit.stage,
        startup_name=audit.startup_name,
        competitor_names=list(audit.competitor_names),
        is_demo=audit.is_demo,
    )


async def _create_audit_from_sources(
    *,
    startup: SourceInput,
    competitors: list[SourceInput],
    voc_sources: list[SourceInput],
    is_demo: bool,
    provider: str | None,
    settings: Settings,
) -> Audit:
    """Run ingestion + extraction and persist the audit at ``gate1``."""
    all_sources = [startup, *competitors, *voc_sources]
    audit_id = f"aud-{uuid.uuid4().hex}"
    now = utcnow()
    audit = Audit(
        audit_id=audit_id,
        created_at=now,
        updated_at=now,
        stage=AuditStage.input,
        startup_name=_source_display_name(startup, "Startup"),
        competitor_names=_initial_competitor_names(competitors),
        is_demo=is_demo,
        sources=all_sources,
    )

    ingestion = await ingest_sources(audit_id, all_sources, settings=settings)
    audit = audit.model_copy(
        update={
            "source_chunks": ingestion.chunks,
            "validation_issues": list(ingestion.issues),
        }
    )
    db.save_audit(audit, event="audit_created")

    extraction = await extract_audit(
        audit_id,
        ingestion.chunks,
        settings=settings,
        provider=provider,
    )
    competitor_names = _resolve_competitor_names(
        competitors, extraction.competitor_gaps
    )
    audit = audit.model_copy(
        update={
            "source_chunks": ingestion.chunks,
            "claims": extraction.claims,
            "competitor_gaps": extraction.competitor_gaps,
            "positioning_angles": extraction.positioning_angles,
            "validation_issues": [
                *ingestion.issues,
                *extraction.validation_issues,
            ],
            "competitor_names": competitor_names,
        }
    )
    scores = scoring.compute_audit_scores(audit)
    audit = audit.model_copy(
        update={
            "differentiation_score": scores.differentiation_score,
            "proof_coverage_ratio": scores.proof_coverage_ratio,
        }
    )
    audit = state_machine.transition_audit(audit, AuditStage.gate1)
    return db.save_audit(audit, event="analysis_completed")


def _parse_export_format(format_param: str) -> ExportFormat:
    try:
        return ExportFormat((format_param or "").strip().lower())
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Invalid export format {format_param!r}; "
                "use 'markdown' or 'pdf'."
            ),
        ) from None


# ---------------------------------------------------------------------------
# Creation endpoints (static "/demo" route must precede "/{audit_id}")
# ---------------------------------------------------------------------------


@router.post("", response_model=CreateAuditResponse)
async def create_audit(request: CreateAuditRequest) -> CreateAuditResponse:
    """Create an audit from submitted sources and run Stage 1 + Stage 2."""
    settings = get_settings()
    total_sources = 1 + len(request.competitors) + len(request.voc_sources)
    if total_sources > settings.max_sources:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Too many sources: {total_sources} exceeds the configured "
                f"maximum of {settings.max_sources}. Reduce competitors or "
                "VoC sources."
            ),
        )
    provider = "heuristic" if settings.demo_mode else settings.llm_provider.value
    audit = await _create_audit_from_sources(
        startup=request.startup,
        competitors=list(request.competitors),
        voc_sources=list(request.voc_sources),
        is_demo=False,
        provider=provider,
        settings=settings,
    )
    return CreateAuditResponse(audit=audit)


@router.post("/demo", response_model=CreateAuditResponse)
async def create_demo_audit() -> CreateAuditResponse:
    """Create the offline preloaded demo audit without network or paid APIs."""
    settings = get_settings()
    sources = demo_sources()
    startup_items = [s for s in sources if s.role == SourceRole.startup]
    competitor_items = [s for s in sources if s.role == SourceRole.competitor]
    voc_items = [s for s in sources if s.role == SourceRole.voc]
    if not startup_items or not competitor_items:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Demo corpus is missing startup or competitor sources.",
        )
    audit = await _create_audit_from_sources(
        startup=startup_items[0],
        competitors=competitor_items,
        voc_sources=voc_items,
        is_demo=True,
        provider="heuristic",
        settings=settings,
    )
    return CreateAuditResponse(audit=audit)


# ---------------------------------------------------------------------------
# Read endpoints
# ---------------------------------------------------------------------------


@router.get("", response_model=AuditListResponse)
def list_audits() -> AuditListResponse:
    """List stored audits, newest updated first."""
    audits = db.list_audits()
    return AuditListResponse(audits=[_to_audit_state(audit) for audit in audits])


@router.get("/{audit_id}", response_model=Audit)
def get_audit(audit_id: str) -> Audit:
    """Return one full audit aggregate."""
    return _require_audit(audit_id)


@router.get("/{audit_id}/history", response_model=AuditHistoryResponse)
def get_audit_history(audit_id: str) -> AuditHistoryResponse:
    """Return the persisted snapshot history for one audit, oldest first."""
    _require_audit(audit_id)
    return AuditHistoryResponse(
        audit_id=audit_id,
        entries=db.list_audit_history(audit_id),
    )


# ---------------------------------------------------------------------------
# Gate 1: evidence triage
# ---------------------------------------------------------------------------


@router.patch(
    "/{audit_id}/gaps/{gap_id}",
    response_model=GapTriageUpdateResponse,
)
def update_gap_triage(
    audit_id: str,
    gap_id: str,
    request: GapTriageUpdateRequest,
) -> GapTriageUpdateResponse:
    """Apply a partial Gate 1 triage update to one competitor gap."""
    audit = _require_audit(audit_id)
    state_machine.require_stage(audit, AuditStage.gate1)

    gap_index = next(
        (
            index
            for index, gap in enumerate(audit.competitor_gaps)
            if gap.id == gap_id
        ),
        None,
    )
    if gap_index is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Competitor gap '{gap_id}' not found in audit '{audit_id}'.",
        )

    current_gap = audit.competitor_gaps[gap_index]
    updates: dict[str, object] = {}
    if "triage_status" in request.model_fields_set:
        updates["triage_status"] = request.triage_status
    if "user_weight" in request.model_fields_set:
        updates["user_weight"] = request.user_weight
    if "founder_note" in request.model_fields_set:
        updates["founder_note"] = request.founder_note

    updated_gap = current_gap.model_copy(update=updates)
    new_gaps = list(audit.competitor_gaps)
    new_gaps[gap_index] = updated_gap
    updated_audit = audit.model_copy(
        update={
            "competitor_gaps": new_gaps,
            "updated_at": utcnow(),
        }
    )
    scores = scoring.compute_audit_scores(updated_audit)
    updated_audit = updated_audit.model_copy(
        update={
            "differentiation_score": scores.differentiation_score,
            "proof_coverage_ratio": scores.proof_coverage_ratio,
        }
    )
    saved = db.save_audit(updated_audit, event="gap_triaged")
    gate1_ready = state_machine.can_advance_to_gate2(saved)
    saved_gap = next(
        gap for gap in saved.competitor_gaps if gap.id == gap_id
    )
    return GapTriageUpdateResponse(
        audit=saved,
        gap=saved_gap,
        gate1_ready=gate1_ready,
    )


@router.post("/{audit_id}/advance", response_model=Audit)
def advance_audit(audit_id: str, request: AdvanceAuditRequest) -> Audit:
    """Advance an audit one locked stage forward, enforcing gate guards."""
    audit = _require_audit(audit_id)
    requested = request.requested_stage

    if requested == AuditStage.final:
        decision = audit.gate2_decision
        if decision is None or not decision.approved:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Gate 2 is not cleared: no approved Gate 2 decision is "
                    "recorded for this audit."
                ),
            )

    updated = state_machine.transition_audit(audit, requested)
    if updated.stage == AuditStage.final:
        scores = scoring.compute_audit_scores(updated)
        updated = updated.model_copy(
            update={
                "differentiation_score": scores.differentiation_score,
                "proof_coverage_ratio": scores.proof_coverage_ratio,
            }
        )
        if updated.brief is None and updated.gate2_decision is not None:
            brief = synthesizer.synthesize_brief(updated, updated.gate2_decision)
            updated = updated.model_copy(update={"brief": brief})
    updated = updated.model_copy(update={"updated_at": utcnow()})
    return db.save_audit(updated, event="stage_advanced")


# ---------------------------------------------------------------------------
# Gate 2: forced positioning trade-off
# ---------------------------------------------------------------------------


@router.post(
    "/{audit_id}/gate2/decision",
    response_model=Gate2DecisionResponse,
)
def submit_gate2_decision(
    audit_id: str,
    request: Gate2DecisionRequest,
) -> Gate2DecisionResponse:
    """Evaluate the founder's Gate 2 angle + rationale and unlock synthesis."""
    audit = _require_audit(audit_id)
    state_machine.require_stage(audit, AuditStage.gate2)

    result = gate_coach.evaluate_gate2_rationale(
        audit,
        request.selected_angle_id,
        request.rationale,
    )
    invalid_selection = next(
        (
            issue
            for issue in result.validation_issues
            if issue.code == "invalid_angle_selection"
        ),
        None,
    )
    if invalid_selection is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=invalid_selection.message,
        )

    if not result.approved:
        feedback = (
            result.coach_feedback
            or gate_coach.generic_rationale_feedback()
        )
        decision = Gate2Decision(
            selected_angle_id=request.selected_angle_id,
            rationale=request.rationale,
            coach_feedback=feedback,
            approved=False,
        )
        updated = audit.model_copy(
            update={
                "gate2_decision": decision,
                "updated_at": utcnow(),
            }
        )
        saved = db.save_audit(updated, event="gate2_pushback")
        return Gate2DecisionResponse(
            audit=saved,
            decision=decision,
            approved=False,
            coach_feedback=feedback,
            transitioned_to_final=False,
        )

    decision = Gate2Decision(
        selected_angle_id=request.selected_angle_id,
        rationale=request.rationale,
        coach_feedback=None,
        approved=True,
    )
    final_audit = state_machine.transition_audit(
        audit, AuditStage.final, decision
    )
    scores = scoring.compute_audit_scores(final_audit)
    final_audit = final_audit.model_copy(
        update={
            "differentiation_score": scores.differentiation_score,
            "proof_coverage_ratio": scores.proof_coverage_ratio,
        }
    )
    approved_audit = db.save_audit(final_audit, event="gate2_approved")

    brief = synthesizer.synthesize_brief(approved_audit, decision)
    with_brief = approved_audit.model_copy(update={"brief": brief})
    saved = db.save_audit(with_brief, event="brief_synthesized")

    return Gate2DecisionResponse(
        audit=saved,
        decision=decision,
        approved=True,
        coach_feedback=None,
        transitioned_to_final=True,
    )


# ---------------------------------------------------------------------------
# Final brief export
# ---------------------------------------------------------------------------


@router.get("/{audit_id}/export", response_model=ExportResponse)
def export_audit_brief(
    audit_id: str,
    format: str = "markdown",
) -> ExportResponse:
    """Export the final brief as Markdown or base64-encoded PDF."""
    audit = _require_audit(audit_id)
    export_format = _parse_export_format(format)
    state_machine.require_stage(audit, AuditStage.final)
    if audit.brief is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Audit '{audit_id}' has no synthesized brief to export yet."
            ),
        )

    if export_format == ExportFormat.markdown:
        markdown = synthesizer.render_brief_markdown(audit, audit.brief)
        filename = synthesizer.export_filename(
            audit.audit_id, ExportFormat.markdown
        )
        return ExportResponse(
            audit_id=audit.audit_id,
            format=ExportFormat.markdown,
            filename=filename,
            markdown=markdown,
        )

    pdf_bytes = synthesizer.render_brief_pdf(audit, audit.brief)
    filename = synthesizer.export_filename(audit.audit_id, ExportFormat.pdf)
    return ExportResponse(
        audit_id=audit.audit_id,
        format=ExportFormat.pdf,
        filename=filename,
        pdf_base64=base64.b64encode(pdf_bytes).decode("ascii"),
    )
