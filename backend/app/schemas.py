"""Pydantic v2 data contracts for Redline GTM.

This module is the source of truth for the PLAN §4 core models (exact field
names preserved), enums, API request/response payloads, validation issue
records, and audit history entries.

Conventions
-----------
- Every contract forbids unknown fields (``extra="forbid"``) so malformed LLM
  or API payloads fail loudly instead of silently dropping evidence.
- Timestamps are timezone-aware UTC ``datetime`` values (ISO-8601 on the wire).
- Enums are ``str`` enums whose values match the literals in PLAN §4.
- Additive extensions beyond PLAN §4 are documented and backward-compatible.
- ``proof_coverage_ratio`` is a ratio in [0, 1] (not a percentage).
"""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


def utcnow() -> datetime:
    """Return the current timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


class StrictModel(BaseModel):
    """Base contract: reject unknown fields on every model."""

    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------------------
# Enums (PLAN §4; member names match wire values for predictable use)
# ---------------------------------------------------------------------------


class SourceRole(str, Enum):
    startup = "startup"
    competitor = "competitor"
    voc = "voc"


class PageType(str, Enum):
    landing = "landing"
    pricing = "pricing"
    docs = "docs"
    reviews = "reviews"
    other = "other"


class ClaimCategory(str, Enum):
    speed = "speed"
    cost = "cost"
    compliance = "compliance"
    roi = "roi"
    ux = "ux"
    other = "other"


class ProofLevel(str, Enum):
    Proven = "Proven"
    Vague = "Vague"
    Unbacked = "Unbacked"


class GapType(str, Enum):
    commodity_noise = "commodity_noise"
    credibility_gap = "credibility_gap"
    undercut = "undercut"
    advantage = "advantage"


class Severity(str, Enum):
    High = "High"
    Medium = "Medium"
    Low = "Low"


class TriageStatus(str, Enum):
    keep = "keep"
    reject = "reject"
    pending = "pending"


class Weight(str, Enum):
    High = "High"
    Medium = "Medium"
    Low = "Low"


class AuditStage(str, Enum):
    input = "input"
    gate1 = "gate1"
    gate2 = "gate2"
    final = "final"


class HeroVariantStyle(str, Enum):
    """The three mandated Stage 4 hero copy framings."""

    Direct = "Direct"
    Challenger = "Challenger"
    ProofLed = "Proof-led"


class ValidationSeverity(str, Enum):
    error = "error"
    warning = "warning"
    info = "info"


class ExportFormat(str, Enum):
    markdown = "markdown"
    pdf = "pdf"


# ---------------------------------------------------------------------------
# Ingestion input
# ---------------------------------------------------------------------------


class SourceInput(StrictModel):
    """User-supplied source for Stage 1 ingestion: a URL or pasted raw text.

    Exactly one of ``source_url`` / ``raw_text`` must be provided. ``name`` is
    an optional display label (startup or competitor name); ingestion falls
    back to the URL host when it is omitted.
    """

    role: SourceRole
    source_url: str | None = None
    raw_text: str | None = None
    page_type: PageType = PageType.other
    name: str | None = None

    @model_validator(mode="after")
    def _exactly_one_payload(self) -> "SourceInput":
        has_url = bool((self.source_url or "").strip())
        has_raw = bool((self.raw_text or "").strip())
        if has_url and has_raw:
            raise ValueError("Provide either source_url or raw_text, not both.")
        if not has_url and not has_raw:
            raise ValueError("Either source_url or raw_text is required.")
        return self

    @property
    def is_raw_text(self) -> bool:
        """True when this source is pasted text rather than a fetchable URL."""
        return not (self.source_url or "").strip()


# ---------------------------------------------------------------------------
# PLAN §4 core contracts
# ---------------------------------------------------------------------------


class SourceChunk(StrictModel):
    """Cleaned, chunked source text captured during Stage 1 ingestion.

    ``source_url`` is ``None`` for chunks produced from pasted raw text.
    ``exact_quote`` / ``competitor_quote`` values on claims and gaps must be
    verifiable against the matching chunk's ``text_snippet``.
    """

    id: str
    audit_id: str
    role: SourceRole
    source_url: str | None = None
    page_type: PageType = PageType.other
    text_snippet: str
    captured_at: datetime = Field(default_factory=utcnow)


class Claim(StrictModel):
    """A verifiable claim extracted from a source chunk.

    ``exact_quote`` must exist in the referenced ``SourceChunk.text_snippet``;
    citation_guard verifies this deterministically before the claim reaches
    the UI.
    """

    id: str
    text: str
    category: ClaimCategory
    proof_level: ProofLevel
    source_chunk_id: str
    exact_quote: str


class CompetitorGap(StrictModel):
    """A positioning gap tied to a startup claim and competitor evidence.

    ``triage_status`` starts as ``pending`` and must become ``keep`` or
    ``reject`` at Gate 1. ``user_weight`` and ``founder_note`` capture founder
    judgment and are carried into Gate 2 and synthesis.
    """

    id: str
    claim_id: str
    competitor_name: str
    gap_type: GapType
    competitor_quote: str
    source_chunk_id: str
    severity: Severity
    triage_status: TriageStatus = TriageStatus.pending
    user_weight: Weight | None = None
    founder_note: str | None = None


class PositioningAngle(StrictModel):
    """A candidate positioning trade-off presented at Gate 2.

    ``conflicts_with`` holds IDs of other angles that are mutually exclusive
    with this one. The founder must select exactly one angle and explain the
    trade-off before synthesis is unlocked.
    """

    id: str
    name: str
    who_it_wins: str
    required_proof: str
    gives_up: str
    conflicts_with: list[str] = Field(default_factory=list)


class Gate2Decision(StrictModel):
    """Founder's Gate 2 selection and rationale.

    ``approved`` is ``True`` only once the rationale passes the substance
    check; otherwise ``coach_feedback`` carries the single pushback question
    and the audit remains at Gate 2.
    """

    selected_angle_id: str
    rationale: str
    coach_feedback: str | None = None
    approved: bool = False


class Experiment(StrictModel):
    """A falsifiable validation experiment from the final brief.

    ``pass_threshold`` and ``fail_threshold`` are numeric thresholds expressed
    in the same metric/unit stated in ``hypothesis``; ``sample_size`` is the
    required n (>= 1). ``checklist_7_day`` lists concrete 7-day actions.
    """

    id: str
    hypothesis: str
    channel: str
    sample_size: int = Field(ge=1)
    pass_threshold: float
    fail_threshold: float
    checklist_7_day: list[str]


class HeroVariant(StrictModel):
    """A Stage 4 headline/subheadline variant grounded in specific findings.

    ``tied_findings`` holds IDs of kept ``CompetitorGap`` and/or ``Claim``
    records that justify the copy.
    """

    id: str
    style: HeroVariantStyle
    headline: str
    subheadline: str
    tied_findings: list[str] = Field(default_factory=list)


class ObjectionFAQ(StrictModel):
    """Battlecard entry answering an objection tied to kept competitor gaps.

    ``related_gap_ids`` holds IDs of kept ``CompetitorGap`` records; rejected
    gaps must not be referenced.
    """

    id: str
    objection: str
    response: str
    related_gap_ids: list[str] = Field(default_factory=list)


class AuditTrailEntry(StrictModel):
    """Timestamped decision trail entry (kept/rejected evidence and why)."""

    timestamp: datetime = Field(default_factory=utcnow)
    stage: AuditStage
    event: str = Field(
        description=(
            "Short machine-readable event name, e.g. 'gap_kept', "
            "'gap_rejected', 'angle_selected', 'gate2_approved'."
        )
    )
    summary: str
    details: dict[str, Any] = Field(default_factory=dict)


class AuditBrief(StrictModel):
    """Stage 4 final brief: hero copy, battlecard FAQ, experiments, audit trail.

    Every artifact must be constrained to kept gaps, founder notes, the one
    selected positioning angle, and its approved rationale.
    """

    audit_id: str
    differentiation_score: float
    proof_coverage_ratio: float = Field(ge=0.0, le=1.0)
    hero_variants: list[HeroVariant]
    objection_faq: list[ObjectionFAQ]
    experiments: list[Experiment]
    decision_audit_trail: list[AuditTrailEntry]
    bias_disclosures: list[str]


class ValidationIssue(StrictModel):
    """A deterministic validation finding (citation guard, schema, gate checks).

    ``code`` is machine-readable, e.g. ``citation_quote_not_found``,
    ``citation_fuzzy_match``, ``orphan_chunk_reference``, ``pending_gap``,
    ``generic_rationale``, or ``invalid_schema``.
    """

    code: str = Field(description="Machine-readable issue code.")
    message: str
    severity: ValidationSeverity = ValidationSeverity.warning
    entity_type: str | None = Field(
        default=None,
        description=(
            "Affected entity kind, e.g. 'source_chunk', 'claim', "
            "'competitor_gap', 'positioning_angle', 'gate2_decision', "
            "'experiment'."
        ),
    )
    entity_id: str | None = None
    field: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utcnow)


# ---------------------------------------------------------------------------
# Audit state and detail
# ---------------------------------------------------------------------------


class AuditState(StrictModel):
    """Lightweight lifecycle view of an audit (used by list endpoints).

    ``stage`` is the locked state-machine position:
    ``input`` (sources stored, analysis pending) -> ``gate1`` (Evidence Triage)
    -> ``gate2`` (Forced Positioning Trade-off) -> ``final`` (brief ready).
    """

    audit_id: str
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    stage: AuditStage = AuditStage.input
    startup_name: str | None = None
    competitor_names: list[str] = Field(default_factory=list)
    is_demo: bool = False


class Audit(AuditState):
    """Full audit aggregate persisted as a JSON blob and returned by the API.

    Additive fields beyond the PLAN §4 contracts: ``sources`` (submitted
    inputs), ``competitor_gaps`` and ``positioning_angles`` (Gate 1/2 working
    sets), ``gate2_decision``, ``differentiation_score`` /
    ``proof_coverage_ratio`` (deterministic Stage 2 scores, also copied into
    the brief), ``brief`` (Stage 4 output), and ``validation_issues``
    (citation-guard / schema findings).
    """

    sources: list[SourceInput] = Field(default_factory=list)
    source_chunks: list[SourceChunk] = Field(default_factory=list)
    claims: list[Claim] = Field(default_factory=list)
    competitor_gaps: list[CompetitorGap] = Field(default_factory=list)
    positioning_angles: list[PositioningAngle] = Field(default_factory=list)
    gate2_decision: Gate2Decision | None = None
    differentiation_score: float | None = None
    proof_coverage_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
    brief: AuditBrief | None = None
    validation_issues: list[ValidationIssue] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Audit history (persisted audit trail)
# ---------------------------------------------------------------------------


class AuditHistoryEntry(StrictModel):
    """One persisted point-in-time snapshot of an audit.

    ``event`` is the route/service label supplied on save (e.g.
    ``audit_created``, ``analysis_completed``, ``gap_triaged``,
    ``gate2_approved``).
    """

    history_id: int
    audit_id: str
    stage: AuditStage
    event: str
    created_at: datetime
    snapshot: Audit


# ---------------------------------------------------------------------------
# API request/response models
# ---------------------------------------------------------------------------


class CreateAuditRequest(StrictModel):
    """Create an audit from one startup source plus 2–3 competitor sources.

    Optional ``voc_sources`` carry voice-of-customer / review inputs. Each
    entry's ``role`` must match the slot it is supplied in.
    """

    startup: SourceInput
    competitors: list[SourceInput] = Field(min_length=2, max_length=3)
    voc_sources: list[SourceInput] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_roles(self) -> "CreateAuditRequest":
        if self.startup.role != SourceRole.startup:
            raise ValueError("startup.role must be 'startup'.")
        for index, source in enumerate(self.competitors):
            if source.role != SourceRole.competitor:
                raise ValueError(f"competitors[{index}].role must be 'competitor'.")
        for index, source in enumerate(self.voc_sources):
            if source.role != SourceRole.voc:
                raise ValueError(f"voc_sources[{index}].role must be 'voc'.")
        return self


class CreateAuditResponse(StrictModel):
    """Response for audit creation (``POST /api/audits`` and demo creation)."""

    audit: Audit


class AdvanceAuditRequest(StrictModel):
    """Request body for advancing an audit one locked stage forward."""

    requested_stage: AuditStage


class GapTriageUpdateRequest(StrictModel):
    """Partial Gate 1 update for one competitor gap.

    Only fields present in the request payload are applied. ``user_weight``
    and ``founder_note`` may be set to ``null`` to clear them;
    ``triage_status`` accepts ``pending`` / ``keep`` / ``reject`` (not null).
    """

    triage_status: TriageStatus | None = None
    user_weight: Weight | None = None
    founder_note: str | None = None

    @model_validator(mode="after")
    def _validate_update(self) -> "GapTriageUpdateRequest":
        if not self.model_fields_set:
            raise ValueError(
                "Provide at least one of triage_status, user_weight, founder_note."
            )
        if "triage_status" in self.model_fields_set and self.triage_status is None:
            raise ValueError(
                "triage_status cannot be null; use 'pending', 'keep', or 'reject'."
            )
        return self


class GapTriageUpdateResponse(StrictModel):
    """Response for a Gate 1 gap triage update."""

    audit: Audit
    gap: CompetitorGap
    gate1_ready: bool = Field(
        description="True when no competitor gap remains in 'pending' (Gate 1 can advance)."
    )


class Gate2DecisionRequest(StrictModel):
    """Request body for submitting the founder's Gate 2 angle + rationale."""

    selected_angle_id: str
    rationale: str


class Gate2DecisionResponse(StrictModel):
    """Response for a Gate 2 submission.

    When ``approved`` is ``False`` the audit remains at Gate 2 and
    ``coach_feedback`` holds the single pushback question to answer. When
    ``approved`` is ``True`` the decision is recorded with ``approved=True``
    and the audit advances to ``final`` (``transitioned_to_final=True``).
    """

    audit: Audit
    decision: Gate2Decision
    approved: bool
    coach_feedback: str | None = None
    transitioned_to_final: bool = False


class AuditListResponse(StrictModel):
    """Response for listing stored audits (newest updated first)."""

    audits: list[AuditState] = Field(default_factory=list)


class AuditHistoryResponse(StrictModel):
    """Response for the full persisted history of one audit (oldest first)."""

    audit_id: str
    entries: list[AuditHistoryEntry] = Field(default_factory=list)


class ExportResponse(StrictModel):
    """Export payload for a final audit brief.

    For ``format == 'markdown'``, ``markdown`` holds the full Markdown text and
    ``filename`` ends in ``.md``. For ``format == 'pdf'``, ``pdf_base64`` holds
    base64-encoded PDF bytes and ``filename`` ends in ``.pdf``.
    """

    audit_id: str
    format: ExportFormat
    filename: str
    markdown: str | None = None
    pdf_base64: str | None = None
    generated_at: datetime = Field(default_factory=utcnow)

    @model_validator(mode="after")
    def _validate_payload(self) -> "ExportResponse":
        if self.format == ExportFormat.markdown:
            if self.markdown is None:
                raise ValueError("markdown export requires the markdown field.")
            if self.pdf_base64 is not None:
                raise ValueError("pdf_base64 must not be set for markdown exports.")
        else:
            if self.pdf_base64 is None:
                raise ValueError("pdf export requires the pdf_base64 field.")
            if self.markdown is not None:
                raise ValueError("markdown must not be set for pdf exports.")
        return self


class HealthResponse(StrictModel):
    """Response for ``GET /health``."""

    status: str = "ok"
    service: str = "redline-gtm"
    version: str
    env: str
    demo_mode: bool
