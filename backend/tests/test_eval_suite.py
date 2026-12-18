"""Golden-dataset evaluation suite and API end-to-end tests for Redline GTM.

Golden JSON files live in ``backend/tests/golden_datasets``. Each dataset is
validated as a ``CreateAuditRequest`` payload, run through the real async
ingestion + heuristic extraction pipeline (no network), checked for citation
grounding, round-tripped through Pydantic, and evaluated for bias disclosures
and deterministic scores. The API tests drive the preloaded demo through both
human gates to final synthesis, Markdown/PDF exports, history, out-of-order
409s, and 404s.
"""
from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path

import pytest

from app.config import get_settings
from app.schemas import (
    Audit,
    AuditBrief,
    AuditHistoryResponse,
    AuditListResponse,
    AuditStage,
    CreateAuditRequest,
    CreateAuditResponse,
    ExportFormat,
    ExportResponse,
    Gate2DecisionResponse,
    GapTriageUpdateResponse,
    HeroVariantStyle,
    PageType,
    ProofLevel,
    SourceInput,
    ValidationSeverity,
)
from app.services import bias, citation_guard, scoring
from app.services.extractor import extract_audit
from app.services.scraper import ingest_sources

GOLDEN_DIR = Path(__file__).resolve().parent / "golden_datasets"
GOLDEN_KEYS = ["crm", "dev_tool", "fintech", "compliance", "consumer_app"]
GOLDEN_PATHS = [GOLDEN_DIR / f"{key}.json" for key in GOLDEN_KEYS]

GENERIC_FEEDBACK = "Which specific buyer segment are you accepting losing here?"
GENERIC_RATIONALE = "sounds best"
SUBSTANTIVE_RATIONALE = (
    "We accept losing enterprise buyers who need custom contracts because our "
    "14-day deployment and SOC 2 evidence win mid-market sales teams."
)

REQUIRED_EXPECTED_KEYS = {
    "expected_min_claims",
    "expected_min_gaps",
    "expected_angle_count",
    "expected_bias_disclosure",
    "must_have_categories",
    "must_have_proof_levels",
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _load_dataset(path: Path) -> dict:
    raw = path.read_text(encoding="utf-8")
    data = json.loads(raw)
    assert isinstance(data, dict)
    return data


def _request_payload(data: dict) -> dict:
    return {
        "startup": data["startup"],
        "competitors": data["competitors"],
        "voc_sources": data["voc_sources"],
    }


def _request_from_dataset(data: dict) -> CreateAuditRequest:
    return CreateAuditRequest.model_validate(_request_payload(data))


async def _run_golden_pipeline(
    audit_id: str, request: CreateAuditRequest
) -> tuple[list, object, Audit]:
    settings = get_settings()
    sources = [request.startup, *request.competitors, *request.voc_sources]
    ingestion = await ingest_sources(audit_id, sources, settings=settings)
    extraction = await extract_audit(
        audit_id,
        ingestion.chunks,
        settings=settings,
        provider="heuristic",
    )
    audit = Audit(
        audit_id=audit_id,
        stage=AuditStage.gate1,
        startup_name=request.startup.name,
        competitor_names=[
            competitor.name or f"Competitor {index}"
            for index, competitor in enumerate(request.competitors, start=1)
        ],
        sources=sources,
        source_chunks=ingestion.chunks,
        claims=extraction.claims,
        competitor_gaps=extraction.competitor_gaps,
        positioning_angles=extraction.positioning_angles,
        validation_issues=list(ingestion.issues)
        + list(extraction.validation_issues),
    )
    return ingestion, extraction, audit


def _create_demo(client) -> Audit:
    response = client.post("/api/audits/demo")
    assert response.status_code == 200, response.text
    return CreateAuditResponse.model_validate(response.json()).audit


def _advance(client, audit_id: str, stage: str):
    return client.post(
        f"/api/audits/{audit_id}/advance",
        json={"requested_stage": stage},
    )


def _triage_all_gaps(
    client,
    audit: Audit,
    *,
    keep_count: int = 3,
) -> tuple[list[str], list[str]]:
    gaps = list(audit.competitor_gaps)
    assert len(gaps) >= keep_count + 1
    keep_ids: list[str] = []
    reject_ids: list[str] = []
    for index, gap in enumerate(gaps):
        keep = index < keep_count
        body: dict[str, str] = {
            "triage_status": "keep" if keep else "reject",
        }
        if keep and index == 0:
            body["user_weight"] = "High"
            body["founder_note"] = "Mid-market buyers raise this in every deal."
        if not keep and index == keep_count:
            body["founder_note"] = "Not relevant for our chosen buyer segment."
        response = client.patch(
            f"/api/audits/{audit.audit_id}/gaps/{gap.id}",
            json=body,
        )
        assert response.status_code == 200, response.text
        parsed = GapTriageUpdateResponse.model_validate(response.json())
        assert parsed.gap.id == gap.id
        assert parsed.gap.triage_status.value == body["triage_status"]
        assert parsed.audit.stage == AuditStage.gate1
        assert parsed.gate1_ready is (index == len(gaps) - 1)
        if keep and index == 0:
            assert parsed.gap.user_weight is not None
            assert parsed.gap.user_weight.value == "High"
            assert parsed.gap.founder_note == body["founder_note"]
        if keep:
            keep_ids.append(gap.id)
        else:
            reject_ids.append(gap.id)
    return keep_ids, reject_ids


def _assert_conflict(response) -> None:
    assert response.status_code == 409, response.text
    detail = response.json().get("detail")
    assert isinstance(detail, str) and detail


# ---------------------------------------------------------------------------
# Golden dataset contract and pipeline tests
# ---------------------------------------------------------------------------


def test_golden_dataset_directory_has_exactly_five_benchmark_files():
    files = sorted(path.name for path in GOLDEN_DIR.glob("*.json"))
    assert files == sorted(f"{key}.json" for key in GOLDEN_KEYS)


@pytest.mark.parametrize(
    "dataset_path", GOLDEN_PATHS, ids=GOLDEN_KEYS
)
def test_golden_dataset_schema_contract_and_pydantic_round_trip(dataset_path):
    data = _load_dataset(dataset_path)
    key = dataset_path.stem

    assert isinstance(data.get("name"), str) and data["name"].strip()
    assert data.get("category") == key
    assert isinstance(data.get("description"), str) and data["description"].strip()
    assert isinstance(data.get("expected"), dict)
    assert REQUIRED_EXPECTED_KEYS <= set(data["expected"])

    # Sources conform to SourceInput (extra="forbid") and CreateAuditRequest.
    request = _request_from_dataset(data)
    assert request.startup.role.value == "startup"
    assert request.startup.raw_text and request.startup.source_url is None
    assert 2 <= len(request.competitors) <= 3
    assert all(c.role.value == "competitor" for c in request.competitors)
    assert all(c.raw_text and c.source_url is None for c in request.competitors)
    assert 1 <= len(request.voc_sources) <= 2
    assert all(v.role.value == "voc" for v in request.voc_sources)
    assert all(v.raw_text and v.source_url is None for v in request.voc_sources)
    assert all(v.page_type == PageType.reviews for v in request.voc_sources)

    for source_dict in [
        data["startup"],
        *data["competitors"],
        *data["voc_sources"],
    ]:
        parsed = SourceInput.model_validate(source_dict)
        assert parsed.raw_text and len(parsed.raw_text) > 100

    # JSON round-trip through Pydantic preserves the request exactly.
    round_tripped = CreateAuditRequest.model_validate_json(
        request.model_dump_json()
    )
    assert round_tripped == request

    expected = data["expected"]
    assert isinstance(expected["expected_min_claims"], int)
    assert isinstance(expected["expected_min_gaps"], int)
    assert isinstance(expected["expected_angle_count"], int)
    assert isinstance(expected["expected_bias_disclosure"], bool)
    assert isinstance(expected["must_have_categories"], list)
    assert isinstance(expected["must_have_proof_levels"], list)
    assert expected["expected_angle_count"] >= 2


@pytest.mark.parametrize(
    "dataset_path", GOLDEN_PATHS, ids=GOLDEN_KEYS
)
def test_golden_dataset_heuristic_pipeline_invariants(dataset_path):
    data = _load_dataset(dataset_path)
    key = dataset_path.stem
    expected = data["expected"]
    request = _request_from_dataset(data)
    audit_id = f"aud-golden-{key}"

    ingestion, extraction, audit = asyncio.run(
        _run_golden_pipeline(audit_id, request)
    )

    # Ingestion via raw text is fully offline and error-free.
    assert ingestion.issues == []
    assert ingestion.chunks
    assert extraction.provider_used == "heuristic"
    error_issues = [
        issue
        for issue in extraction.validation_issues
        if issue.severity == ValidationSeverity.error
    ]
    assert error_issues == []

    # Claims and gaps exist and meet the dataset's minimum evidence invariants.
    assert len(extraction.claims) >= expected["expected_min_claims"]
    assert len(extraction.competitor_gaps) >= expected["expected_min_gaps"]

    categories = {claim.category.value for claim in extraction.claims}
    proof_levels = {claim.proof_level.value for claim in extraction.claims}
    assert set(expected["must_have_categories"]) <= categories
    assert set(expected["must_have_proof_levels"]) <= proof_levels

    claims_by_id = {claim.id: claim for claim in extraction.claims}
    assert len(claims_by_id) == len(extraction.claims)
    assert all(
        gap.claim_id in claims_by_id for gap in extraction.competitor_gaps
    )
    assert all(gap.competitor_name.strip() for gap in extraction.competitor_gaps)
    assert {gap.competitor_name for gap in extraction.competitor_gaps} == {
        competitor.name for competitor in request.competitors
    }

    # Source role grounding for claims (startup) and gaps (competitor).
    chunks_by_id = {chunk.id: chunk for chunk in ingestion.chunks}
    assert len(chunks_by_id) == len(ingestion.chunks)
    for claim in extraction.claims:
        assert chunks_by_id[claim.source_chunk_id].role.value == "startup"
    for gap in extraction.competitor_gaps:
        assert chunks_by_id[gap.source_chunk_id].role.value == "competitor"

    # Positioning angles: >= 2, exact expected count, conflicts_with references
    # existing other angle IDs (extractor declares every other generated angle).
    angles = extraction.positioning_angles
    assert len(angles) >= 2
    assert len(angles) == expected["expected_angle_count"]
    angle_ids = [angle.id for angle in angles]
    assert len(set(angle_ids)) == len(angle_ids)
    assert len({angle.name for angle in angles}) == len(angles)
    for angle in angles:
        other_ids = set(angle_ids) - {angle.id}
        assert angle.conflicts_with
        assert angle.id not in angle.conflicts_with
        assert set(angle.conflicts_with) <= set(angle_ids)
        assert set(angle.conflicts_with) == other_ids

    # Citation guard: every claim and gap quote is grounded; no errors at all.
    citation_issues = citation_guard.validate_citations(audit)
    assert [
        issue
        for issue in citation_issues
        if issue.severity == ValidationSeverity.error
    ] == []
    assert all(
        issue.code != "citation_quote_not_found" for issue in citation_issues
    )
    for claim in extraction.claims:
        check = citation_guard.verify_quote(
            claim.exact_quote,
            chunks_by_id[claim.source_chunk_id].text_snippet,
        )
        assert check.matched is True
        assert check.method in {"exact", "normalized_substring", "fuzzy"}
    for gap in extraction.competitor_gaps:
        check = citation_guard.verify_quote(
            gap.competitor_quote,
            chunks_by_id[gap.source_chunk_id].text_snippet,
        )
        assert check.matched is True
        assert check.method in {"exact", "normalized_substring", "fuzzy"}

    # JSON round-trip through Pydantic preserves the full audit aggregate.
    restored = Audit.model_validate_json(audit.model_dump_json())
    assert restored == audit

    # Bias disclosure logic exercised deterministically on final evidence.
    disclosures = extraction.bias_disclosures
    assert disclosures == bias.detect_bias_disclosures(
        ingestion.chunks, extraction.claims, extraction.competitor_gaps
    )
    skew_disclosures = [
        disclosure
        for disclosure in disclosures
        if "skewed heavily negative" in disclosure
    ]
    if expected["expected_bias_disclosure"]:
        assert expected.get("expected_bias_keywords")
        assert skew_disclosures, f"expected heavy-negative VoC disclosure for {key}"
        assert any(
            keyword in disclosure
            for disclosure in skew_disclosures
            for keyword in expected["expected_bias_keywords"]
        )
        assert any(
            "public review forums over-represent complaints" in disclosure
            for disclosure in skew_disclosures
        )
        assert any(
            "% negative sentiment markers" in disclosure
            for disclosure in skew_disclosures
        )
    else:
        assert skew_disclosures == []

    unverified_disclosures = [
        disclosure
        for disclosure in disclosures
        if "unverified founder assertions" in disclosure
    ]
    if expected.get("expected_unverified_claims_disclosure", True):
        assert unverified_disclosures, (
            f"expected unverified founder assertion disclosure for {key}"
        )
        assert any(
            "not independently validated evidence" in disclosure
            for disclosure in unverified_disclosures
        )
    else:
        assert unverified_disclosures == []

    # Deterministic scoring ranges and exact reproducibility.
    first_scores = scoring.compute_audit_scores(audit)
    second_scores = scoring.compute_audit_scores(audit)
    assert first_scores == second_scores
    assert 0.0 <= first_scores.differentiation_score <= 100.0
    assert 0.0 <= first_scores.proof_coverage_ratio <= 1.0
    assert first_scores.differentiation_score > 0.0
    assert first_scores.proof_coverage_ratio > 0.0
    expected_ratio = round(
        sum(
            1
            for claim in extraction.claims
            if claim.proof_level == ProofLevel.Proven
        )
        / len(extraction.claims),
        4,
    )
    assert first_scores.proof_coverage_ratio == expected_ratio
    assert scoring.compute_scores(
        extraction.claims, extraction.competitor_gaps
    ) == first_scores


# ---------------------------------------------------------------------------
# API end-to-end: demo -> gate1 -> gate2 -> final -> exports -> history
# ---------------------------------------------------------------------------


def test_demo_end_to_end_gates_synthesis_exports_and_history(api_client):
    audit = _create_demo(api_client)
    assert audit.stage == AuditStage.gate1
    assert audit.is_demo is True
    assert audit.startup_name == "Cadence CRM"
    assert len(audit.source_chunks) >= 5
    assert len(audit.claims) >= 5
    assert len(audit.competitor_gaps) >= 4
    assert len(audit.positioning_angles) >= 2
    assert audit.brief is None
    citation_errors = [
        issue
        for issue in citation_guard.validate_citations(audit)
        if issue.severity == ValidationSeverity.error
    ]
    assert citation_errors == []

    # Gate 1 blocks advancement while any gap is still pending.
    blocked = _advance(api_client, audit.audit_id, "gate2")
    _assert_conflict(blocked)
    assert "Gate 1" in blocked.json()["detail"]

    keep_ids, reject_ids = _triage_all_gaps(api_client, audit, keep_count=3)
    assert len(keep_ids) == 3
    assert len(reject_ids) >= 1

    # Advance gate1 -> gate2.
    response = _advance(api_client, audit.audit_id, "gate2")
    assert response.status_code == 200, response.text
    at_gate2 = Audit.model_validate(response.json())
    assert at_gate2.stage == AuditStage.gate2
    assert at_gate2.gate2_decision is None
    angle = audit.positioning_angles[0]

    # Generic rationale: rejected with the exact coach pushback, still at gate2.
    response = api_client.post(
        f"/api/audits/{audit.audit_id}/gate2/decision",
        json={"selected_angle_id": angle.id, "rationale": GENERIC_RATIONALE},
    )
    assert response.status_code == 200, response.text
    pushback = Gate2DecisionResponse.model_validate(response.json())
    assert pushback.approved is False
    assert pushback.coach_feedback == GENERIC_FEEDBACK
    assert pushback.decision.coach_feedback == GENERIC_FEEDBACK
    assert pushback.decision.approved is False
    assert pushback.transitioned_to_final is False
    assert pushback.audit.stage == AuditStage.gate2
    assert pushback.audit.brief is None
    assert pushback.audit.gate2_decision is not None
    assert pushback.audit.gate2_decision.approved is False

    still_gate2 = api_client.get(f"/api/audits/{audit.audit_id}")
    assert still_gate2.status_code == 200
    fetched_at_gate2 = Audit.model_validate(still_gate2.json())
    assert fetched_at_gate2.stage == AuditStage.gate2
    assert (
        fetched_at_gate2.gate2_decision.coach_feedback == GENERIC_FEEDBACK
    )
    _assert_conflict(_advance(api_client, audit.audit_id, "final"))

    # Substantive rationale: approved and unlocked to final with a full brief.
    response = api_client.post(
        f"/api/audits/{audit.audit_id}/gate2/decision",
        json={
            "selected_angle_id": angle.id,
            "rationale": SUBSTANTIVE_RATIONALE,
        },
    )
    assert response.status_code == 200, response.text
    approved = Gate2DecisionResponse.model_validate(response.json())
    assert approved.approved is True
    assert approved.coach_feedback is None
    assert approved.decision.approved is True
    assert approved.decision.coach_feedback is None
    assert approved.decision.selected_angle_id == angle.id
    assert approved.transitioned_to_final is True
    assert approved.audit.stage == AuditStage.final

    brief = approved.audit.brief
    assert brief is not None
    assert AuditBrief.model_validate_json(brief.model_dump_json()) == brief
    assert brief.audit_id == audit.audit_id
    assert 0.0 <= brief.differentiation_score <= 100.0
    assert 0.0 <= brief.proof_coverage_ratio <= 1.0
    assert brief.differentiation_score == approved.audit.differentiation_score
    assert brief.proof_coverage_ratio == approved.audit.proof_coverage_ratio

    # Three hero variants in the mandated styles, tied to kept findings.
    assert len(brief.hero_variants) == 3
    assert [variant.style.value for variant in brief.hero_variants] == [
        HeroVariantStyle.Direct.value,
        HeroVariantStyle.Challenger.value,
        HeroVariantStyle.ProofLed.value,
    ]
    valid_finding_ids = {claim.id for claim in approved.audit.claims} | set(
        keep_ids
    )
    for variant in brief.hero_variants:
        assert variant.headline.strip()
        assert variant.subheadline.strip()
        assert variant.tied_findings
        assert set(variant.tied_findings) <= valid_finding_ids
        assert set(variant.tied_findings).isdisjoint(reject_ids)

    # Objection FAQ / battlecard references kept gaps only.
    assert brief.objection_faq
    for faq in brief.objection_faq:
        assert faq.objection.strip()
        assert faq.response.strip()
        assert faq.related_gap_ids
        assert set(faq.related_gap_ids) <= set(keep_ids)
        assert set(faq.related_gap_ids).isdisjoint(reject_ids)

    # Three falsifiable experiments with numeric thresholds and 7-day checklists.
    assert len(brief.experiments) == 3
    for experiment in brief.experiments:
        assert experiment.hypothesis.strip()
        assert experiment.channel.strip()
        assert experiment.sample_size >= 1
        assert experiment.fail_threshold > 0
        assert experiment.pass_threshold > experiment.fail_threshold
        assert len(experiment.checklist_7_day) == 7
        assert all(item.strip() for item in experiment.checklist_7_day)
        assert f"{experiment.pass_threshold:.1f}" in experiment.hypothesis
        assert f"{experiment.fail_threshold:.1f}" in experiment.hypothesis

    # Decision audit trail records kept/rejected gaps and both gates.
    trail = brief.decision_audit_trail
    events = [entry.event for entry in trail]
    assert "gap_kept" in events
    assert "gap_rejected" in events
    assert "angle_selected" in events
    assert "gate2_approved" in events
    assert "brief_synthesized" in events
    kept_entries = [entry for entry in trail if entry.event == "gap_kept"]
    rejected_entries = [
        entry for entry in trail if entry.event == "gap_rejected"
    ]
    assert {entry.details["gap_id"] for entry in kept_entries} == set(keep_ids)
    assert {entry.details["gap_id"] for entry in rejected_entries} == set(
        reject_ids
    )
    angle_entry = next(entry for entry in trail if entry.event == "angle_selected")
    assert angle_entry.details["selected_angle_id"] == angle.id
    assert angle_entry.details["rationale"] == SUBSTANTIVE_RATIONALE
    approval_entry = next(
        entry for entry in trail if entry.event == "gate2_approved"
    )
    assert approval_entry.details["approved"] is True
    assert approval_entry.details["rationale"] == SUBSTANTIVE_RATIONALE

    # Responsible-AI disclosures are attached to the demo brief.
    assert isinstance(brief.bias_disclosures, list)
    assert brief.bias_disclosures
    assert any(
        "skewed heavily negative" in disclosure
        for disclosure in brief.bias_disclosures
    )
    assert any(
        "unverified founder assertions" in disclosure
        for disclosure in brief.bias_disclosures
    )

    # Full audit persisted at final with a valid Pydantic round-trip.
    response = api_client.get(f"/api/audits/{audit.audit_id}")
    assert response.status_code == 200
    final_audit = Audit.model_validate(response.json())
    assert final_audit.stage == AuditStage.final
    assert final_audit.brief == brief
    assert Audit.model_validate_json(final_audit.model_dump_json()) == final_audit

    # Markdown export: sections present, .md filename.
    response = api_client.get(
        f"/api/audits/{audit.audit_id}/export", params={"format": "markdown"}
    )
    assert response.status_code == 200, response.text
    markdown_export = ExportResponse.model_validate(response.json())
    assert markdown_export.format == ExportFormat.markdown
    assert markdown_export.filename.endswith(".md")
    assert audit.audit_id in markdown_export.filename
    assert markdown_export.pdf_base64 is None
    markdown = markdown_export.markdown
    assert markdown
    for section in [
        "## Scores",
        "## Selected Positioning Angle",
        "## Hero Variants",
        "## Objection-Handling FAQ / Battlecard",
        "## Validation Experiments",
        "## Decision Audit Trail",
        "## Bias & Responsible AI Disclosures",
        "## Evidence Appendix",
        "### Kept Gap Quotes",
        "### Startup Claim Quotes",
    ]:
        assert section in markdown, f"markdown export missing section: {section}"
    assert angle.name in markdown
    assert keep_ids[0] in markdown
    assert reject_ids[0] in markdown
    assert SUBSTANTIVE_RATIONALE in markdown

    # PDF export: valid base64 PDF bytes with %PDF header and %%EOF trailer.
    response = api_client.get(
        f"/api/audits/{audit.audit_id}/export", params={"format": "pdf"}
    )
    assert response.status_code == 200, response.text
    pdf_export = ExportResponse.model_validate(response.json())
    assert pdf_export.format == ExportFormat.pdf
    assert pdf_export.filename.endswith(".pdf")
    assert audit.audit_id in pdf_export.filename
    assert pdf_export.markdown is None
    assert pdf_export.pdf_base64
    pdf_bytes = base64.b64decode(pdf_export.pdf_base64, validate=True)
    assert pdf_bytes.startswith(b"%PDF")
    assert pdf_bytes.rstrip().endswith(b"%%EOF")
    assert b"xref" in pdf_bytes
    assert len(pdf_bytes) > 500

    # Persisted history entries: exact event order and stage progression.
    response = api_client.get(f"/api/audits/{audit.audit_id}/history")
    assert response.status_code == 200, response.text
    history = AuditHistoryResponse.model_validate(response.json())
    assert history.audit_id == audit.audit_id
    assert len(history.entries) == 6 + len(audit.competitor_gaps)
    history_ids = [entry.history_id for entry in history.entries]
    assert history_ids == sorted(history_ids)
    assert len(set(history_ids)) == len(history_ids)
    event_names = [entry.event for entry in history.entries]
    assert event_names == [
        "audit_created",
        "analysis_completed",
        *(["gap_triaged"] * len(audit.competitor_gaps)),
        "stage_advanced",
        "gate2_pushback",
        "gate2_approved",
        "brief_synthesized",
    ]
    assert history.entries[0].stage == AuditStage.input
    assert history.entries[-1].stage == AuditStage.final
    assert history.entries[-1].snapshot.brief == brief

    # Audit listing includes the final audit.
    response = api_client.get("/api/audits")
    assert response.status_code == 200
    listed = AuditListResponse.model_validate(response.json())
    matching = [state for state in listed.audits if state.audit_id == audit.audit_id]
    assert len(matching) == 1
    assert matching[0].stage == AuditStage.final
    assert matching[0].startup_name == "Cadence CRM"
    assert matching[0].is_demo is True


# ---------------------------------------------------------------------------
# API error semantics: out-of-order 409s and unknown IDs 404
# ---------------------------------------------------------------------------


def test_out_of_order_actions_return_409(api_client):
    audit = _create_demo(api_client)
    audit_id = audit.audit_id
    gap = audit.competitor_gaps[0]
    angle = audit.positioning_angles[0]

    # At gate1: no skipping ahead, no gate2 submission, no export.
    _assert_conflict(_advance(api_client, audit_id, "gate1"))
    _assert_conflict(_advance(api_client, audit_id, "final"))
    _assert_conflict(_advance(api_client, audit_id, "input"))
    response = api_client.post(
        f"/api/audits/{audit_id}/gate2/decision",
        json={"selected_angle_id": angle.id, "rationale": SUBSTANTIVE_RATIONALE},
    )
    _assert_conflict(response)
    response = api_client.get(
        f"/api/audits/{audit_id}/export", params={"format": "markdown"}
    )
    _assert_conflict(response)
    # Unknown gap id on an existing audit is 404.
    missing_gap = api_client.patch(
        f"/api/audits/{audit_id}/gaps/gap-does-not-exist",
        json={"triage_status": "keep"},
    )
    assert missing_gap.status_code == 404

    keep_ids, _ = _triage_all_gaps(api_client, audit, keep_count=3)
    assert keep_ids

    response = _advance(api_client, audit_id, "gate2")
    assert response.status_code == 200, response.text

    # At gate2: no triage mutation, no export, no unapproved final advance,
    # no regression to gate1.
    response = api_client.patch(
        f"/api/audits/{audit_id}/gaps/{gap.id}",
        json={"triage_status": "reject"},
    )
    _assert_conflict(response)
    response = api_client.get(
        f"/api/audits/{audit_id}/export", params={"format": "markdown"}
    )
    _assert_conflict(response)
    _assert_conflict(_advance(api_client, audit_id, "final"))
    _assert_conflict(_advance(api_client, audit_id, "gate1"))

    # Generic rationale leaves the audit at gate2; final advance stays blocked.
    response = api_client.post(
        f"/api/audits/{audit_id}/gate2/decision",
        json={"selected_angle_id": angle.id, "rationale": GENERIC_RATIONALE},
    )
    assert response.status_code == 200, response.text
    assert Gate2DecisionResponse.model_validate(response.json()).approved is False
    _assert_conflict(_advance(api_client, audit_id, "final"))

    # Substantive rationale reaches final; leaving/repeating final is 409.
    response = api_client.post(
        f"/api/audits/{audit_id}/gate2/decision",
        json={"selected_angle_id": angle.id, "rationale": SUBSTANTIVE_RATIONALE},
    )
    assert response.status_code == 200, response.text
    assert (
        Gate2DecisionResponse.model_validate(response.json()).audit.stage
        == AuditStage.final
    )
    _assert_conflict(_advance(api_client, audit_id, "final"))
    _assert_conflict(_advance(api_client, audit_id, "gate2"))
    response = api_client.post(
        f"/api/audits/{audit_id}/gate2/decision",
        json={"selected_angle_id": angle.id, "rationale": SUBSTANTIVE_RATIONALE},
    )
    _assert_conflict(response)

    # PDF before final also returns 409 on a fresh audit.
    fresh = _create_demo(api_client)
    response = api_client.get(
        f"/api/audits/{fresh.audit_id}/export", params={"format": "pdf"}
    )
    _assert_conflict(response)


def test_unknown_audit_id_returns_404_across_endpoints(api_client):
    unknown = "aud-does-not-exist-000"
    responses = [
        api_client.get(f"/api/audits/{unknown}"),
        api_client.get(f"/api/audits/{unknown}/history"),
        api_client.patch(
            f"/api/audits/{unknown}/gaps/gap-1",
            json={"triage_status": "keep"},
        ),
        api_client.post(
            f"/api/audits/{unknown}/advance",
            json={"requested_stage": "gate1"},
        ),
        api_client.post(
            f"/api/audits/{unknown}/gate2/decision",
            json={"selected_angle_id": "angle-1", "rationale": SUBSTANTIVE_RATIONALE},
        ),
        api_client.get(f"/api/audits/{unknown}/export?format=markdown"),
        api_client.get(f"/api/audits/{unknown}/export?format=pdf"),
    ]
    for response in responses:
        assert response.status_code == 404, response.text
        assert "not found" in response.json()["detail"].lower()


# ---------------------------------------------------------------------------
# Custom raw-text creation through the API + request validation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "dataset_path", GOLDEN_PATHS, ids=GOLDEN_KEYS
)
def test_create_audit_from_custom_golden_raw_text(api_client, dataset_path):
    data = _load_dataset(dataset_path)
    expected = data["expected"]
    payload = _request_payload(data)

    response = api_client.post("/api/audits", json=payload)
    assert response.status_code == 200, response.text
    audit = CreateAuditResponse.model_validate(response.json()).audit
    assert audit.stage == AuditStage.gate1
    assert audit.is_demo is False
    assert audit.startup_name == data["startup"]["name"]
    assert audit.competitor_names == [
        competitor["name"] for competitor in data["competitors"]
    ]
    assert len(audit.claims) >= expected["expected_min_claims"]
    assert len(audit.competitor_gaps) >= expected["expected_min_gaps"]
    assert len(audit.positioning_angles) == expected["expected_angle_count"]
    assert {claim.category.value for claim in audit.claims} >= set(
        expected["must_have_categories"]
    )
    assert {claim.proof_level.value for claim in audit.claims} >= set(
        expected["must_have_proof_levels"]
    )
    assert [
        issue
        for issue in audit.validation_issues
        if issue.severity == ValidationSeverity.error
    ] == []
    assert [
        issue
        for issue in citation_guard.validate_citations(audit)
        if issue.severity == ValidationSeverity.error
    ] == []
    assert Audit.model_validate_json(audit.model_dump_json()) == audit


def test_create_audit_rejects_invalid_request_shapes(api_client):
    data = _load_dataset(GOLDEN_PATHS[1])  # dev_tool
    base = _request_payload(data)

    bad_role = json.loads(json.dumps(base))
    bad_role["competitors"][0]["role"] = "startup"
    bad_extra = json.loads(json.dumps(base))
    bad_extra["startup"]["unexpected_key"] = "not allowed"
    too_few_competitors = json.loads(json.dumps(base))
    too_few_competitors["competitors"] = too_few_competitors["competitors"][:1]
    both_url_and_text = json.loads(json.dumps(base))
    both_url_and_text["startup"]["source_url"] = "https://example.com"

    for payload in [
        bad_role,
        bad_extra,
        too_few_competitors,
        both_url_and_text,
    ]:
        response = api_client.post("/api/audits", json=payload)
        assert response.status_code == 422, response.text
