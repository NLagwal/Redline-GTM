"""Deterministic Stage 4 synthesis and export for Redline GTM.

The brief is generated only from evidence the founder explicitly kept:

- kept ``CompetitorGap`` records (``triage_status == keep``), including their
  ``founder_note`` and ``user_weight``;
- the selected ``PositioningAngle`` and approved ``Gate2Decision`` rationale;
- the startup's ``Claim`` records and their source quotes.

Rejected gaps never appear in hero variants, the objection FAQ, validation
experiments, or bias disclosures. They appear only in the decision audit trail
(``stage == gate1`` entries and the synthesis summary), as required for a
complete decision record.

Public API
----------
``synthesize_brief(audit, decision) -> AuditBrief``
    Build the 3 hero variants, objection-handling FAQ, 3 falsifiable
    validation experiments with 7-day checklists, decision audit trail, bias
    disclosures, and deterministic scores.
``render_brief_markdown(audit, brief=None) -> str``
    Render a clean Markdown brief and evidence appendix.
``render_brief_pdf(audit, brief=None) -> bytes``
    Render a valid PDF (reportlab when importable, otherwise a minimal
    pure-stdlib PDF writer with Helvetica, word wrap, and multi-page support).
``export_filename(audit_id, fmt) -> str``
    Return the download filename for a Markdown or PDF export.
"""
from __future__ import annotations

import io
import logging
import re
from datetime import timedelta
from typing import Any

from ..schemas import (
    Audit,
    AuditBrief,
    AuditStage,
    AuditTrailEntry,
    Claim,
    CompetitorGap,
    Experiment,
    ExportFormat,
    GapType,
    HeroVariant,
    HeroVariantStyle,
    ObjectionFAQ,
    PositioningAngle,
    ProofLevel,
    TriageStatus,
    utcnow,
)
from . import bias, scoring

logger = logging.getLogger(__name__)

__all__ = [
    "export_filename",
    "render_brief_markdown",
    "render_brief_pdf",
    "synthesize_brief",
]

_GAP_LABELS: dict[GapType, str] = {
    GapType.commodity_noise: "commodity-noise gap",
    GapType.credibility_gap: "credibility gap",
    GapType.undercut: "pricing/undercut gap",
    GapType.advantage: "competitor advantage gap",
}

_DEFAULT_WHO = "the buyers we prioritize"
_DEFAULT_PROOF = "the proof we can publish"
_DEFAULT_GIVE_UP = "adjacent segments that need more breadth"

_WHITESPACE_RE = re.compile(r"\s+")

# Fold common Unicode punctuation to ASCII so the PDF fallback stays latin-1.
_PDF_TEXT_TRANSLATION = str.maketrans(
    {
        "\u2014": "-",
        "\u2013": "-",
        "\u2212": "-",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2026": "...",
        "\u2022": "-",
        "\u00a0": " ",
    }
)


# ---------------------------------------------------------------------------
# Small deterministic text helpers
# ---------------------------------------------------------------------------


def _one_line(text: str | None) -> str:
    return _WHITESPACE_RE.sub(" ", (text or "").strip())


def _phrase(text: str | None, fallback: str) -> str:
    """Return a one-line phrase stripped of a trailing sentence period."""
    cleaned = _one_line(text).rstrip(" .;:")
    return cleaned or fallback


def _sentence(text: str | None) -> str:
    cleaned = _one_line(text)
    if not cleaned:
        return ""
    return cleaned if cleaned[-1] in ".!?" else cleaned + "."


def _excerpt(text: str | None, limit: int) -> str:
    """One-line excerpt at a word boundary, adding an ellipsis if truncated."""
    cleaned = _one_line(text)
    if len(cleaned) <= limit:
        return cleaned
    cut = cleaned[:limit]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    cut = cut.rstrip(" ,;:-")
    return (cut or cleaned[:limit].rstrip()) + "..."


def _dedupe_strings(values: list[str]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for value in values:
        cleaned = _one_line(value)
        if not cleaned or cleaned in seen:
            continue
        seen.add(cleaned)
        ordered.append(cleaned)
    return ordered


def _gap_label(gap: CompetitorGap) -> str:
    return _GAP_LABELS.get(gap.gap_type, "positioning gap")


def _weight_value(gap: CompetitorGap) -> str:
    return gap.user_weight.value if gap.user_weight is not None else "unset"


def _rank_kept_gaps(gaps: list[CompetitorGap]) -> list[CompetitorGap]:
    """Order kept gaps by deterministic differentiation weight, stable on ties."""
    indexed = list(enumerate(gaps))
    indexed.sort(
        key=lambda pair: (-scoring.gap_differentiation_weight(pair[1]), pair[0])
    )
    return [gap for _, gap in indexed]


# ---------------------------------------------------------------------------
# Synthesis
# ---------------------------------------------------------------------------


def _selected_angle(audit: Audit, decision: Any) -> PositioningAngle:
    selected_id = (getattr(decision, "selected_angle_id", "") or "").strip()
    for angle in audit.positioning_angles:
        if angle.id == selected_id:
            return angle
    raise ValueError(
        f"Gate 2 decision selects unknown positioning angle {selected_id!r}."
    )


def _build_hero_variants(
    audit: Audit,
    *,
    startup: str,
    selected: PositioningAngle,
    ranked_kept: list[CompetitorGap],
    claims_by_id: dict[str, Claim],
    proven_claim: Claim | None,
    primary_claim: Claim | None,
) -> list[HeroVariant]:
    kept_gap_ids = {gap.id for gap in ranked_kept}
    claim_ids = set(claims_by_id)

    def tie(*candidates: str | None) -> list[str]:
        result: list[str] = []
        for candidate in candidates:
            if not candidate or candidate in result:
                continue
            if candidate in kept_gap_ids or candidate in claim_ids:
                result.append(candidate)
        return result

    top_kept = ranked_kept[0] if ranked_kept else None
    top_kept_claim_id = top_kept.claim_id if top_kept is not None else None
    first_kept_id = ranked_kept[0].id if ranked_kept else None
    second_kept_id = ranked_kept[1].id if len(ranked_kept) > 1 else None
    first_claim_id = audit.claims[0].id if audit.claims else None
    proven_id = proven_claim.id if proven_claim is not None else None
    primary_id = primary_claim.id if primary_claim is not None else None

    angle_name = _phrase(selected.name, "Focused positioning")
    who_phrase = _phrase(selected.who_it_wins, _DEFAULT_WHO)
    proof_phrase = _phrase(selected.required_proof, _DEFAULT_PROOF)
    give_up_phrase = _phrase(selected.gives_up, _DEFAULT_GIVE_UP)

    top_gap_quote = ""
    competitor_label = ""
    top_gap_label = ""
    if top_kept is not None:
        competitor_label = _phrase(top_kept.competitor_name, "the incumbent")
        top_gap_label = _gap_label(top_kept)
        top_gap_quote = _excerpt(top_kept.competitor_quote, 110)

    proven_quote = (
        _excerpt(proven_claim.exact_quote, 100) if proven_claim is not None else ""
    )
    primary_quote = (
        _excerpt(primary_claim.exact_quote, 100) if primary_claim is not None else ""
    )
    direct_quote = proven_quote or primary_quote

    # --- Direct -----------------------------------------------------------
    direct_headline = f"{startup}: {angle_name}"
    if direct_quote:
        direct_subheadline = _sentence(
            f"Built for {who_phrase}; the proof is \"{direct_quote}\""
        )
    elif top_kept is not None:
        direct_subheadline = _sentence(
            f"Built for {who_phrase}; where {competitor_label} shows a "
            f"{top_gap_label}, {startup} commits to {proof_phrase}"
        )
    else:
        direct_subheadline = _sentence(
            f"Built for {who_phrase}; {startup} commits to {proof_phrase}"
        )

    # --- Challenger -------------------------------------------------------
    if top_kept is not None:
        challenger_headline = (
            f"Challenge {competitor_label}: {startup} chooses {angle_name}"
        )
        challenger_subheadline = _sentence(
            f"\"{top_gap_quote}\" points to a {top_gap_label} at "
            f"{competitor_label}; {startup} positions on {angle_name} for "
            f"{who_phrase} and accepts giving up {give_up_phrase}"
        )
    else:
        challenger_headline = f"Challenge the default: {startup} chooses {angle_name}"
        challenger_subheadline = _sentence(
            f"{startup} positions on {angle_name} for {who_phrase}, accepting "
            f"giving up {give_up_phrase} and committing to {proof_phrase}"
        )

    # --- Proof-led --------------------------------------------------------
    proof_headline = f"Proof-led: {startup} — {angle_name}"
    if proven_quote:
        proof_subheadline = _sentence(
            f"\"{proven_quote}\" is the evidence behind our position for "
            f"{who_phrase}; we commit to {proof_phrase}"
        )
    elif primary_quote:
        proof_subheadline = _sentence(
            f"\"{primary_quote}\" sets the proof standard for {angle_name} "
            f"and {who_phrase}; we commit to {proof_phrase}"
        )
    else:
        proof_subheadline = _sentence(
            f"For {who_phrase}, {startup} puts evidence first and commits to "
            f"{proof_phrase}"
        )

    variants = [
        HeroVariant(
            id=f"{audit.audit_id}-hero-001",
            style=HeroVariantStyle.Direct,
            headline=direct_headline,
            subheadline=direct_subheadline,
            tied_findings=tie(
                first_kept_id,
                top_kept_claim_id,
                primary_id,
                first_claim_id,
            ),
        ),
        HeroVariant(
            id=f"{audit.audit_id}-hero-002",
            style=HeroVariantStyle.Challenger,
            headline=challenger_headline,
            subheadline=challenger_subheadline,
            tied_findings=tie(
                first_kept_id,
                second_kept_id,
                top_kept_claim_id,
                primary_id,
                first_claim_id,
            ),
        ),
        HeroVariant(
            id=f"{audit.audit_id}-hero-003",
            style=HeroVariantStyle.ProofLed,
            headline=proof_headline,
            subheadline=proof_subheadline,
            tied_findings=tie(
                proven_id,
                primary_id,
                first_kept_id,
                top_kept_claim_id,
                first_claim_id,
            ),
        ),
    ]
    return variants


def _build_objection_faq(
    audit: Audit,
    *,
    startup: str,
    selected: PositioningAngle,
    ranked_kept: list[CompetitorGap],
    claims_by_id: dict[str, Claim],
    primary_claim: Claim | None,
    rationale: str,
) -> list[ObjectionFAQ]:
    if not ranked_kept:
        return []

    angle_name = _phrase(selected.name, "Focused positioning")
    who_phrase = _phrase(selected.who_it_wins, _DEFAULT_WHO)
    give_up_phrase = _phrase(selected.gives_up, _DEFAULT_GIVE_UP)
    proof_phrase = _phrase(selected.required_proof, _DEFAULT_PROOF)
    rationale_excerpt = _excerpt(rationale, 160)

    faqs: list[ObjectionFAQ] = []
    for index, gap in enumerate(ranked_kept[:5], start=1):
        competitor = _phrase(gap.competitor_name, "the incumbent")
        gap_label = _gap_label(gap)
        quote_excerpt = _excerpt(gap.competitor_quote, 140)

        if gap.gap_type == GapType.credibility_gap:
            objection = (
                f"\"{quote_excerpt}\" — why should buyers trust {startup} "
                f"when {competitor} looks like this?"
            )
        elif gap.gap_type == GapType.undercut:
            objection = (
                f"\"{quote_excerpt}\" — how does {startup} justify its offer "
                f"against {competitor}?"
            )
        elif gap.gap_type == GapType.commodity_noise:
            objection = (
                f"\"{quote_excerpt}\" — doesn't that make {startup} just "
                f"another commodity option next to {competitor}?"
            )
        else:  # GapType.advantage
            objection = (
                f"\"{quote_excerpt}\" — why switch from {competitor} to "
                f"{startup}?"
            )

        gap_claim = claims_by_id.get(gap.claim_id)
        proof_claim = gap_claim or primary_claim
        if (
            proof_claim is not None
            and proof_claim.proof_level != ProofLevel.Proven
            and primary_claim is not None
            and primary_claim.proof_level == ProofLevel.Proven
        ):
            proof_claim = primary_claim
        evidence_quote = (
            _excerpt(proof_claim.exact_quote, 120)
            if proof_claim is not None
            else ""
        )

        response_parts = [
            _sentence(
                f"{startup} answers with {angle_name}: built for {who_phrase} "
                f"and explicitly giving up {give_up_phrase}"
            )
        ]
        if gap.founder_note:
            response_parts.append(
                _sentence(f"Founder note: {_one_line(gap.founder_note)}")
            )
        if evidence_quote:
            response_parts.append(
                _sentence(f"Startup evidence: \"{evidence_quote}\"")
            )
        if index == 1 and rationale_excerpt:
            response_parts.append(
                _sentence(f"Approved rationale: \"{rationale_excerpt}\"")
            )
        response_parts.append(
            _sentence(f"Proof we commit to: {proof_phrase}")
        )

        faqs.append(
            ObjectionFAQ(
                id=f"{audit.audit_id}-faq-{index:03d}",
                objection=objection,
                response=" ".join(part for part in response_parts if part),
                related_gap_ids=[gap.id],
            )
        )
    return faqs


def _build_experiments(
    audit: Audit,
    *,
    startup: str,
    selected: PositioningAngle,
    ranked_kept: list[CompetitorGap],
    rationale: str,
) -> list[Experiment]:
    angle_name = _phrase(selected.name, "Focused positioning")
    who_phrase = _phrase(selected.who_it_wins, _DEFAULT_WHO)
    proof_phrase = _phrase(selected.required_proof, _DEFAULT_PROOF)
    give_up_phrase = _phrase(selected.gives_up, _DEFAULT_GIVE_UP)
    rationale_excerpt = _excerpt(rationale, 120)

    top_kept = ranked_kept[0] if ranked_kept else None
    second_kept = ranked_kept[1] if len(ranked_kept) > 1 else top_kept
    top_competitor = (
        _phrase(top_kept.competitor_name, "the incumbent")
        if top_kept is not None
        else ""
    )
    top_gap_label = _gap_label(top_kept) if top_kept is not None else ""
    second_competitor = (
        _phrase(second_kept.competitor_name, "the incumbent")
        if second_kept is not None
        else ""
    )
    second_gap_label = _gap_label(second_kept) if second_kept is not None else ""

    # --- Experiment 1: message / cold outbound -----------------------------
    exp1_sample = 200
    exp1_pass = 8.0
    exp1_fail = 3.0
    if top_kept is not None:
        exp1_context = (
            f"against {top_competitor}'s {top_gap_label} "
        )
    else:
        exp1_context = ""
    exp1_hypothesis = (
        f"If we lead with \"{angle_name}\" {exp1_context}for {who_phrase}, "
        f"at least {exp1_pass:.1f}% of {exp1_sample} contacted prospects will "
        "reply positively within 7 days "
        "(metric: positive replies / prospects contacted; "
        f"pass threshold >= {exp1_pass:.1f}%, fail threshold <= {exp1_fail:.1f}%)."
    )
    exp1 = Experiment(
        id=f"{audit.audit_id}-exp-001",
        hypothesis=_one_line(exp1_hypothesis),
        channel="Cold outbound email",
        sample_size=exp1_sample,
        pass_threshold=exp1_pass,
        fail_threshold=exp1_fail,
        checklist_7_day=[
            f"Day 1: Build a list of {exp1_sample} prospects fitting: {who_phrase}.",
            f"Day 2: Draft the Direct and Challenger emails for \"{angle_name}\" using only kept evidence.",
            "Day 3: Send the first 100 emails and log every send and reply.",
            "Day 4: Send the remaining 100 emails and tag positive and negative replies.",
            f"Day 5: Follow up once with non-responders and record objections about {top_competitor or 'the incumbent'}.",
            f"Day 6: Compute positive replies divided by prospects contacted and compare with {exp1_pass:.1f}% pass / {exp1_fail:.1f}% fail.",
            "Day 7: Decide to scale, rewrite, or stop and record the decision against the audit trail.",
        ],
    )

    # --- Experiment 2: proof pack / discovery calls ------------------------
    exp2_sample = 40
    exp2_pass = 30.0
    exp2_fail = 10.0
    if top_kept is not None:
        exp2_focus = (
            f"the kept {top_gap_label} at {top_competitor} with \"{angle_name}\" evidence"
        )
    else:
        exp2_focus = (
            f"the {proof_phrase} behind \"{angle_name}\" with startup evidence"
        )
    exp2_hypothesis = (
        f"If we share a one-page proof pack answering {exp2_focus}, at least "
        f"{exp2_pass:.1f}% of {exp2_sample} qualified discovery calls will book "
        "a next-step meeting within 7 days "
        "(metric: meetings booked / calls completed; "
        f"pass threshold >= {exp2_pass:.1f}%, fail threshold <= {exp2_fail:.1f}%)."
    )
    founder_note = next(
        (_one_line(gap.founder_note) for gap in ranked_kept if gap.founder_note),
        "",
    )
    exp2 = Experiment(
        id=f"{audit.audit_id}-exp-002",
        hypothesis=_one_line(exp2_hypothesis),
        channel="Founder-led discovery calls with proof pack",
        sample_size=exp2_sample,
        pass_threshold=exp2_pass,
        fail_threshold=exp2_fail,
        checklist_7_day=[
            (
                f"Day 1: Write a one-page proof pack for \"{angle_name}\" with "
                f"the promised proof ({proof_phrase})"
                + (f" and founder note: {founder_note}" if founder_note else "")
                + "."
            ),
            f"Day 2: Book {exp2_sample} qualified discovery calls with prospects fitting: {who_phrase}.",
            "Day 3: Run the first 10 calls with the proof pack and capture verbatim objections.",
            "Day 4: Run 10 more calls and update the battlecard only from kept-gap feedback.",
            "Day 5: Run 10 more calls and log every booked next-step meeting.",
            f"Day 6: Run the final 10 calls and compute meetings booked divided by calls completed against {exp2_pass:.1f}% pass / {exp2_fail:.1f}% fail.",
            "Day 7: Decide to roll out, revise, or stop the proof pack and record the decision.",
        ],
    )

    # --- Experiment 3: offer / landing page --------------------------------
    exp3_sample = 150
    exp3_pass = 35.0
    exp3_fail = 15.0
    contrast = (
        f" and directly contrasts {second_competitor}'s {second_gap_label}"
        if second_kept is not None
        else ""
    )
    rationale_ref = (
        f" Rooted in the approved rationale: \"{rationale_excerpt}\"."
        if rationale_excerpt
        else ""
    )
    exp3_hypothesis = (
        f"If we publish a landing page for \"{angle_name}\" at {startup} that "
        f"explicitly gives up {give_up_phrase}{contrast}, at least "
        f"{exp3_pass:.1f}% of {exp3_sample} targeted visitors will request a "
        "demo within 7 days "
        "(metric: demo requests / visitors; "
        f"pass threshold >= {exp3_pass:.1f}%, fail threshold <= {exp3_fail:.1f}%)."
        + rationale_ref
    )
    exp3 = Experiment(
        id=f"{audit.audit_id}-exp-003",
        hypothesis=_one_line(exp3_hypothesis),
        channel="Targeted landing page + LinkedIn outreach",
        sample_size=exp3_sample,
        pass_threshold=exp3_pass,
        fail_threshold=exp3_fail,
        checklist_7_day=[
            f"Day 1: Draft the landing page promise from \"{angle_name}\", naming who it wins and what it gives up.",
            f"Day 2: Publish the page and define the {exp3_sample} targeted visitors to route to it.",
            "Day 3: Send the first 50 visitors through LinkedIn outreach tied to the kept evidence and log traffic.",
            "Day 4: Send the next 50 visitors and note which messages mention the trade-off or competitor contrast.",
            "Day 5: Send the final 50 visitors and respond to every demo request within one business day.",
            f"Day 6: Compute demo requests divided by visitors and compare with {exp3_pass:.1f}% pass / {exp3_fail:.1f}% fail.",
            "Day 7: Double down, revise the offer, or stop, and record the decision in the audit trail.",
        ],
    )

    return [exp1, exp2, exp3]


def _build_audit_trail(
    audit: Audit,
    decision: Any,
    selected: PositioningAngle,
    kept_gaps: list[CompetitorGap],
    rejected_gaps: list[CompetitorGap],
    pending_gaps: list[CompetitorGap],
) -> list[AuditTrailEntry]:
    base_time = utcnow()
    entries: list[AuditTrailEntry] = []

    def next_time():
        return base_time + timedelta(seconds=len(entries))

    for gap in audit.competitor_gaps:
        if gap.triage_status == TriageStatus.keep:
            event = "gap_kept"
            verb = "Kept"
        elif gap.triage_status == TriageStatus.reject:
            event = "gap_rejected"
            verb = "Rejected"
        else:
            event = "gap_pending"
            verb = "Pending (excluded from synthesis)"
        weight = _weight_value(gap)
        note = _one_line(gap.founder_note) if gap.founder_note else "none"
        summary = (
            f"{verb} gap {gap.id} — {gap.competitor_name} • "
            f"{gap.gap_type.value} • {gap.severity.value} severity • "
            f"weight={weight} • founder note: {note}"
        )
        entries.append(
            AuditTrailEntry(
                timestamp=next_time(),
                stage=AuditStage.gate1,
                event=event,
                summary=summary,
                details={
                    "gap_id": gap.id,
                    "competitor_name": gap.competitor_name,
                    "gap_type": gap.gap_type.value,
                    "severity": gap.severity.value,
                    "triage_status": gap.triage_status.value,
                    "user_weight": (
                        gap.user_weight.value
                        if gap.user_weight is not None
                        else None
                    ),
                    "founder_note": gap.founder_note,
                    "claim_id": gap.claim_id,
                    "source_chunk_id": gap.source_chunk_id,
                    "competitor_quote": gap.competitor_quote,
                },
            )
        )

    alternatives = [
        angle for angle in audit.positioning_angles if angle.id != selected.id
    ]
    rationale = _one_line(getattr(decision, "rationale", ""))
    angle_summary = (
        f"Selected angle '{selected.name}' ({selected.id}); rejected mutually "
        "exclusive alternatives: "
        f"{', '.join(angle.name for angle in alternatives) or 'none'}. "
        f"Rationale: {rationale}"
    )
    entries.append(
        AuditTrailEntry(
            timestamp=next_time(),
            stage=AuditStage.gate2,
            event="angle_selected",
            summary=angle_summary,
            details={
                "selected_angle_id": selected.id,
                "angle_name": selected.name,
                "who_it_wins": selected.who_it_wins,
                "required_proof": selected.required_proof,
                "gives_up": selected.gives_up,
                "conflicts_with": list(selected.conflicts_with),
                "rejected_alternative_angle_ids": [
                    angle.id for angle in alternatives
                ],
                "rejected_alternative_angle_names": [
                    angle.name for angle in alternatives
                ],
                "rationale": decision.rationale,
                "approved": bool(decision.approved),
            },
        )
    )

    entries.append(
        AuditTrailEntry(
            timestamp=next_time(),
            stage=AuditStage.gate2,
            event="gate2_approved",
            summary=(
                f"Gate 2 approved for angle '{selected.name}'; rationale "
                "accepted and Stage 4 synthesis unlocked."
            ),
            details={
                "selected_angle_id": selected.id,
                "rationale": decision.rationale,
                "approved": bool(decision.approved),
                "coach_feedback": decision.coach_feedback,
            },
        )
    )

    entries.append(
        AuditTrailEntry(
            timestamp=next_time(),
            stage=AuditStage.final,
            event="brief_synthesized",
            summary=(
                f"Brief synthesized from {len(kept_gaps)} kept gap(s); "
                f"{len(rejected_gaps)} rejected gap(s) excluded from hero "
                "variants, objection FAQ, and validation experiments."
            ),
            details={
                "selected_angle_id": selected.id,
                "kept_gap_ids": [gap.id for gap in kept_gaps],
                "rejected_gap_ids": [gap.id for gap in rejected_gaps],
                "pending_gap_ids": [gap.id for gap in pending_gaps],
                "kept_gap_count": len(kept_gaps),
                "rejected_gap_count": len(rejected_gaps),
                "pending_gap_count": len(pending_gaps),
            },
        )
    )
    return entries


def synthesize_brief(audit: Audit, decision: Any) -> AuditBrief:
    """Build the deterministic Stage 4 brief from kept evidence only.

    Raises ``ValueError`` when ``decision.selected_angle_id`` does not match
    an angle in ``audit.positioning_angles``.
    """
    selected = _selected_angle(audit, decision)
    startup = _phrase(audit.startup_name, "Our product")

    kept_gaps = [
        gap for gap in audit.competitor_gaps if gap.triage_status == TriageStatus.keep
    ]
    rejected_gaps = [
        gap
        for gap in audit.competitor_gaps
        if gap.triage_status == TriageStatus.reject
    ]
    pending_gaps = [
        gap
        for gap in audit.competitor_gaps
        if gap.triage_status == TriageStatus.pending
    ]
    ranked_kept = _rank_kept_gaps(kept_gaps)

    claims_by_id = {claim.id: claim for claim in audit.claims}
    proven_claims = [
        claim for claim in audit.claims if claim.proof_level == ProofLevel.Proven
    ]
    top_kept = ranked_kept[0] if ranked_kept else None
    top_kept_claim = claims_by_id.get(top_kept.claim_id) if top_kept else None

    proven_claim: Claim | None = None
    if top_kept_claim is not None and top_kept_claim.proof_level == ProofLevel.Proven:
        proven_claim = top_kept_claim
    else:
        linked_claim_ids = {gap.claim_id for gap in ranked_kept}
        proven_claim = next(
            (claim for claim in proven_claims if claim.id in linked_claim_ids),
            None,
        )
        if proven_claim is None and proven_claims:
            proven_claim = proven_claims[0]

    primary_claim = proven_claim or top_kept_claim or (
        audit.claims[0] if audit.claims else None
    )
    rationale = _one_line(getattr(decision, "rationale", ""))

    hero_variants = _build_hero_variants(
        audit,
        startup=startup,
        selected=selected,
        ranked_kept=ranked_kept,
        claims_by_id=claims_by_id,
        proven_claim=proven_claim,
        primary_claim=primary_claim,
    )
    objection_faq = _build_objection_faq(
        audit,
        startup=startup,
        selected=selected,
        ranked_kept=ranked_kept,
        claims_by_id=claims_by_id,
        primary_claim=primary_claim,
        rationale=rationale,
    )
    experiments = _build_experiments(
        audit,
        startup=startup,
        selected=selected,
        ranked_kept=ranked_kept,
        rationale=rationale,
    )
    decision_audit_trail = _build_audit_trail(
        audit,
        decision,
        selected,
        kept_gaps,
        rejected_gaps,
        pending_gaps,
    )
    bias_disclosures = _dedupe_strings(
        bias.detect_bias_disclosures(
            audit.source_chunks,
            audit.claims,
            audit.competitor_gaps,
        )
    )
    scores = scoring.compute_audit_scores(audit)

    return AuditBrief(
        audit_id=audit.audit_id,
        differentiation_score=scores.differentiation_score,
        proof_coverage_ratio=scores.proof_coverage_ratio,
        hero_variants=hero_variants,
        objection_faq=objection_faq,
        experiments=experiments,
        decision_audit_trail=decision_audit_trail,
        bias_disclosures=bias_disclosures,
    )


# ---------------------------------------------------------------------------
# Markdown rendering
# ---------------------------------------------------------------------------


def _md_cell(text: str) -> str:
    return _one_line(text).replace("|", "\\|")


def _blockquote(text: str) -> list[str]:
    lines = (text or "").splitlines() or [""]
    return [f"> {line}".rstrip() for line in lines]


def _resolve_selected_angle(
    audit: Audit,
    brief: AuditBrief,
) -> tuple[PositioningAngle | None, str]:
    decision = audit.gate2_decision
    rationale = ""
    selected: PositioningAngle | None = None
    if decision is not None:
        rationale = decision.rationale
        selected = next(
            (
                angle
                for angle in audit.positioning_angles
                if angle.id == decision.selected_angle_id
            ),
            None,
        )
    if selected is None and brief is not None:
        for entry in brief.decision_audit_trail:
            if entry.event != "angle_selected":
                continue
            angle_id = entry.details.get("selected_angle_id")
            if not rationale:
                rationale = str(entry.details.get("rationale") or "")
            selected = next(
                (
                    angle
                    for angle in audit.positioning_angles
                    if angle.id == angle_id
                ),
                None,
            )
            if selected is not None:
                break
    return selected, rationale


def render_brief_markdown(audit: Audit, brief: AuditBrief | None = None) -> str:
    """Render the final brief and evidence appendix as clean Markdown.

    Uses ``audit.brief`` when ``brief`` is omitted; raises ``ValueError`` when
    no brief exists. Rejected gaps are referenced only inside the Decision
    Audit Trail; the hero, FAQ, experiment, and evidence sections use kept
    gaps and startup claims only.
    """
    resolved_brief = brief if brief is not None else audit.brief
    if resolved_brief is None:
        raise ValueError(
            f"Audit '{audit.audit_id}' has no synthesized brief to render."
        )

    startup = _phrase(audit.startup_name, audit.audit_id)
    now = utcnow()
    selected_angle, rationale = _resolve_selected_angle(audit, resolved_brief)

    lines: list[str] = [
        f"# {startup} — Positioning Brief",
        "",
        f"**Audit ID:** `{audit.audit_id}`  ",
        f"**Generated:** {now.strftime('%Y-%m-%d %H:%M:%S')} UTC  ",
        f"**Stage:** {audit.stage.value}  ",
        f"**Demo audit:** {'yes' if audit.is_demo else 'no'}",
        "",
        "## Scores",
        "",
        f"- **Differentiation score:** {resolved_brief.differentiation_score:.2f} / 100",
        (
            "- **Proof coverage ratio:** "
            f"{resolved_brief.proof_coverage_ratio:.4f} "
            f"({resolved_brief.proof_coverage_ratio * 100:.1f}%)"
        ),
        "",
        "## Selected Positioning Angle",
        "",
    ]

    if selected_angle is not None:
        conflicts = ", ".join(selected_angle.conflicts_with) or "none"
        lines.extend(
            [
                f"- **Angle:** {selected_angle.name} (`{selected_angle.id}`)",
                f"- **Who it wins:** {selected_angle.who_it_wins}",
                f"- **Required proof:** {selected_angle.required_proof}",
                f"- **Gives up:** {selected_angle.gives_up}",
                f"- **Conflicts with:** {conflicts}",
                f"- **Founder rationale:** {_one_line(rationale) or 'Not recorded.'}",
            ]
        )
    else:
        lines.append("- No selected positioning angle recorded.")

    lines.extend(["", "## Hero Variants", ""])
    for variant in resolved_brief.hero_variants:
        tied = ", ".join(f"`{item}`" for item in variant.tied_findings) or "none"
        lines.extend(
            [
                f"### {variant.style.value}",
                "",
                f"**Headline:** {variant.headline}",
                "",
                f"**Subheadline:** {variant.subheadline}",
                "",
                f"**Tied findings:** {tied}",
                "",
            ]
        )

    lines.extend(["## Objection-Handling FAQ / Battlecard", ""])
    if resolved_brief.objection_faq:
        for faq in resolved_brief.objection_faq:
            related = ", ".join(f"`{gap_id}`" for gap_id in faq.related_gap_ids) or "none"
            lines.extend(
                [
                    f"### {faq.id}",
                    "",
                    f"- **Objection:** {faq.objection}",
                    f"- **Response:** {faq.response}",
                    f"- **Related kept gaps:** {related}",
                    "",
                ]
            )
    else:
        lines.extend(
            ["_No kept-gap objections were available for the battlecard._", ""]
        )

    lines.extend(["## Validation Experiments", ""])
    for index, experiment in enumerate(resolved_brief.experiments, start=1):
        lines.extend(
            [
                f"### {experiment.id}",
                "",
                f"- **Hypothesis:** {experiment.hypothesis}",
                f"- **Channel:** {experiment.channel}",
                f"- **Sample size:** {experiment.sample_size}",
                f"- **Pass threshold:** {experiment.pass_threshold}",
                f"- **Fail threshold:** {experiment.fail_threshold}",
                "- **7-day checklist:**",
            ]
        )
        for item in experiment.checklist_7_day:
            lines.append(f"  {item}")
        if index < len(resolved_brief.experiments):
            lines.append("")

    lines.extend(
        [
            "## Decision Audit Trail",
            "",
            "| Timestamp | Stage | Event | Summary |",
            "| --- | --- | --- | --- |",
        ]
    )
    if resolved_brief.decision_audit_trail:
        for entry in resolved_brief.decision_audit_trail:
            lines.append(
                "| "
                f"{entry.timestamp.isoformat()} | "
                f"{entry.stage.value} | "
                f"{entry.event} | "
                f"{_md_cell(entry.summary)} |"
            )
    else:
        lines.append("| — | — | — | No decision trail entries recorded. |")

    lines.extend(["", "## Bias & Responsible AI Disclosures", ""])
    if resolved_brief.bias_disclosures:
        for disclosure in resolved_brief.bias_disclosures:
            lines.append(f"- {_one_line(disclosure)}")
    else:
        lines.append("- No automated bias disclosures were triggered.")

    lines.extend(["", "## Evidence Appendix", "", "### Source Chunks", ""])
    if audit.source_chunks:
        for chunk in audit.source_chunks:
            source_label = chunk.source_url or "raw text source"
            lines.append(
                f"- **{chunk.id}** — role `{chunk.role.value}`, "
                f"page `{chunk.page_type.value}`, "
                f"captured {chunk.captured_at.isoformat()}, source: {source_label}"
            )
            lines.extend(_blockquote(chunk.text_snippet))
            lines.append("")
    else:
        lines.extend(["- No source chunks captured.", ""])

    lines.extend(["### Kept Gap Quotes", ""])
    kept_gaps = [
        gap for gap in audit.competitor_gaps if gap.triage_status == TriageStatus.keep
    ]
    if kept_gaps:
        for gap in kept_gaps:
            lines.append(
                f"- **{gap.id}** — {gap.competitor_name} "
                f"(`{gap.gap_type.value}`, {gap.severity.value} severity, "
                f"weight {_weight_value(gap)}): \"{_one_line(gap.competitor_quote)}\" "
                f"(source chunk `{gap.source_chunk_id}`)"
            )
    else:
        lines.append("- No kept competitor gaps.")

    lines.extend(["", "### Startup Claim Quotes", ""])
    if audit.claims:
        for claim in audit.claims:
            lines.append(
                f"- **{claim.id}** — category `{claim.category.value}`, "
                f"proof level `{claim.proof_level.value}`: "
                f"\"{_one_line(claim.exact_quote)}\" "
                f"(source chunk `{claim.source_chunk_id}`)"
            )
    else:
        lines.append("- No startup claims recorded.")

    lines.extend(
        [
            "",
            "---",
            "",
            "_Generated deterministically by Redline GTM from kept evidence, "
            "the selected positioning angle, and the approved Gate 2 rationale._",
            "",
        ]
    )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# PDF rendering (reportlab when available, pure-stdlib fallback otherwise)
# ---------------------------------------------------------------------------

_PDF_PAGE_WIDTH = 612.0  # US Letter, points
_PDF_PAGE_HEIGHT = 792.0
_PDF_MARGIN = 54.0


def _pdf_max_chars(size: float) -> int:
    usable_width = _PDF_PAGE_WIDTH - 2 * _PDF_MARGIN
    # Conservative average glyph width for Helvetica/Bold (~0.56 em).
    return max(12, int(usable_width / (size * 0.56)))


def _wrap_text(text: str, max_chars: int) -> list[str]:
    cleaned = _one_line(text)
    if not cleaned:
        return [""]
    words = cleaned.split(" ")
    lines: list[str] = []
    current = ""
    for word in words:
        while len(word) > max_chars:
            if current:
                lines.append(current)
                current = ""
            lines.append(word[:max_chars])
            word = word[max_chars:]
        if not word:
            continue
        if not current:
            current = word
        elif len(current) + 1 + len(word) <= max_chars:
            current += " " + word
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines or [""]


def _markdown_to_pdf_lines(markdown: str) -> list[tuple[str, float, bool]]:
    """Convert Markdown into wrapped ``(text, font_size, bold)`` lines."""
    styled: list[tuple[str, float, bool]] = []
    for raw_line in markdown.splitlines():
        line = raw_line.rstrip()
        if not line.strip():
            styled.append(("", 10.0, False))
            continue
        size = 10.0
        bold = False
        stripped = line.strip()
        if stripped.startswith("# "):
            line = stripped[2:].strip()
            size, bold = 16.0, True
        elif stripped.startswith("## "):
            line = stripped[3:].strip()
            size, bold = 13.0, True
        elif stripped.startswith("### "):
            line = stripped[4:].strip()
            size, bold = 11.0, True
        elif stripped.startswith("---"):
            continue
        elif stripped.startswith("|") and stripped.endswith("|"):
            cells = [cell.strip() for cell in stripped.strip("|").split("|")]
            if cells and all(
                cell and set(cell) <= {"-", ":", " "} for cell in cells
            ):
                continue
            line = " | ".join(cell for cell in cells if cell)
            size = 8.5
        line = line.replace("**", "").replace("`", "").replace("\\|", "|")
        line = _one_line(line)
        for wrapped in _wrap_text(line, _pdf_max_chars(size)):
            styled.append((wrapped, size, bold))
    return styled or [("", 10.0, False)]


def _pdf_line_height(size: float) -> float:
    return size * 1.4


def _pdf_safe_text(text: str) -> str:
    cleaned = (
        (text or "")
        .translate(_PDF_TEXT_TRANSLATION)
        .replace("\t", " ")
        .replace("\r", " ")
        .replace("\n", " ")
    )
    return cleaned.encode("latin-1", "replace").decode("latin-1")


def _pdf_escape(text: str) -> str:
    safe = _pdf_safe_text(text)
    return safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _render_pdf_reportlab(markdown: str) -> bytes:
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    styled = _markdown_to_pdf_lines(markdown)
    page_width, page_height = letter
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=letter, invariant=1)
    y = page_height - _PDF_MARGIN
    for text, size, bold in styled:
        line_height = _pdf_line_height(size)
        if text and y - line_height < _PDF_MARGIN:
            pdf.showPage()
            y = page_height - _PDF_MARGIN
        if text:
            pdf.setFont("Helvetica-Bold" if bold else "Helvetica", size)
            pdf.drawString(_PDF_MARGIN, y, _pdf_safe_text(text))
        y -= line_height
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def _render_pdf_stdlib(markdown: str) -> bytes:
    """Pure-stdlib minimal PDF writer (Helvetica, latin-1, word wrap, pages)."""
    styled = _markdown_to_pdf_lines(markdown)

    pages: list[list[tuple[float, float, str, float, bool]]] = [[]]
    y = _PDF_PAGE_HEIGHT - _PDF_MARGIN
    for text, size, bold in styled:
        line_height = _pdf_line_height(size)
        if text and y - line_height < _PDF_MARGIN:
            pages.append([])
            y = _PDF_PAGE_HEIGHT - _PDF_MARGIN
        if text:
            pages[-1].append((_PDF_MARGIN, y, text, size, bold))
        y -= line_height

    streams: list[bytes] = []
    for page_lines in pages:
        commands: list[str] = []
        for x, line_y, text, size, bold in page_lines:
            font = "/F2" if bold else "/F1"
            escaped = _pdf_escape(text)
            commands.append(
                f"BT {font} {size:.1f} Tf 1 0 0 1 {x:.1f} {line_y:.1f} Tm "
                f"({escaped}) Tj ET"
            )
        if not commands:
            commands.append("BT /F1 10 Tf 1 0 0 1 54 738 Tm ( ) Tj ET")
        streams.append("\n".join(commands).encode("latin-1", "replace"))

    page_count = len(streams)
    objects: list[bytes] = []

    # Object 1: Catalog
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    # Object 2: Pages
    kids = " ".join(f"{5 + 2 * index} 0 R" for index in range(page_count))
    objects.append(
        f"<< /Type /Pages /Kids [{kids}] /Count {page_count} >>".encode("ascii")
    )
    # Objects 3 and 4: built-in Type1 fonts
    objects.append(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
        b"/Encoding /WinAnsiEncoding >>"
    )
    objects.append(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold "
        b"/Encoding /WinAnsiEncoding >>"
    )
    # Page + content object pairs
    for index, stream in enumerate(streams):
        content_id = 6 + 2 * index
        objects.append(
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 "
                f"{int(_PDF_PAGE_WIDTH)} {int(_PDF_PAGE_HEIGHT)}] "
                "/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> "
                f"/Contents {content_id} 0 R >>"
            ).encode("ascii")
        )
        objects.append(
            b"<< /Length "
            + str(len(stream)).encode("ascii")
            + b" >>\nstream\n"
            + stream
            + b"\nendstream"
        )

    output = bytearray()
    output.extend(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = [0]
    for object_id, body in enumerate(objects, start=1):
        offsets.append(len(output))
        output.extend(f"{object_id} 0 obj\n".encode("ascii"))
        output.extend(body)
        output.extend(b"\nendobj\n")

    xref_offset = len(output)
    output.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    output.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    output.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF"
        ).encode("ascii")
    )
    return bytes(output)


def render_brief_pdf(audit: Audit, brief: AuditBrief | None = None) -> bytes:
    """Render the brief as valid PDF bytes.

    Uses reportlab when importable; otherwise falls back to a pure-stdlib PDF
    writer so no third-party PDF dependency is required at runtime.
    """
    markdown = render_brief_markdown(audit, brief)
    try:
        pdf_bytes = _render_pdf_reportlab(markdown).rstrip()
        if pdf_bytes.startswith(b"%PDF") and pdf_bytes.endswith(b"%%EOF"):
            return pdf_bytes
        logger.warning("reportlab produced unexpected PDF output; using stdlib writer.")
    except Exception:
        logger.info(
            "reportlab unavailable or failed; rendering PDF with stdlib writer.",
            exc_info=True,
        )
    return _render_pdf_stdlib(markdown)


def export_filename(audit_id: str, fmt: ExportFormat | str) -> str:
    """Return the download filename for a Markdown or PDF brief export."""
    if isinstance(fmt, ExportFormat):
        value = fmt.value
    else:
        value = str(fmt).strip().lower()
    if value in {"markdown", "md"}:
        extension = "md"
    elif value == "pdf":
        extension = "pdf"
    else:
        raise ValueError(
            f"Unsupported export format {fmt!r}; expected 'markdown' or 'pdf'."
        )
    safe_id = re.sub(r"[^A-Za-z0-9._-]+", "-", (audit_id or "").strip()).strip("-")
    safe_id = safe_id or "audit"
    return f"{safe_id}-brief.{extension}"
