"""Gate 2 rationale coaching and positioning-angle exclusivity checks.

Gate 2 asks the founder to choose exactly one ``PositioningAngle`` and to
justify the trade-off in their own words. This module provides:

- ``validate_rationale_substance(rationale, audit=None) -> bool``: a
  deterministic minimum-substance check (no LLM). It rejects empty, short,
  or purely generic answers such as "sounds best", regardless of casing or
  punctuation, and requires both enough meaningful words and some specificity
  (buyer/segment, trade-off, proof, or reason marker). ``state_machine``
  resolves this exact function name lazily to guard the
  ``gate2 -> final`` transition.
- ``generic_rationale_feedback(angle=None) -> str``: the single pushback
  question returned when a rationale is not yet substantive.
- ``evaluate_gate2_rationale(audit, selected_angle_id, rationale)``: returns a
  ``CoachResult`` combining angle-selection validation, mutual-exclusivity
  checks, and the rationale substance verdict.
"""
from __future__ import annotations

import re

from pydantic import Field

from ..schemas import (
    Audit,
    PositioningAngle,
    StrictModel,
    ValidationIssue,
    ValidationSeverity,
)

#: The one pushback question shown when a Gate 2 rationale is generic.
GENERIC_RATIONALE_FEEDBACK = (
    "Which specific buyer segment are you accepting losing here?"
)

#: Minimum word count for a substantive Gate 2 rationale.
MIN_RATIONALE_WORDS = 6


class CoachResult(StrictModel):
    """Outcome of evaluating one Gate 2 angle selection + rationale."""

    approved: bool
    coach_feedback: str | None = None
    validation_issues: list[ValidationIssue] = Field(default_factory=list)


def generic_rationale_feedback(angle: PositioningAngle | None = None) -> str:
    """Return the single pushback question for a generic rationale.

    ``angle`` is accepted so callers can pass the chosen angle, but the
    question intentionally stays identical and single-sentence: PLAN §5 asks
    for exactly one pushback question with no extra question marks.
    """
    _ = angle
    return GENERIC_RATIONALE_FEEDBACK


# ---------------------------------------------------------------------------
# Rationale substance validation
# ---------------------------------------------------------------------------

_WORD_RE = re.compile(r"[a-z0-9]+(?:'[a-z0-9]+)?")
_MARKER_TEXT_RE = re.compile(r"[^a-z0-9%$]+")

# Words that carry no specificity on their own. Includes function words,
# hedges, generic praise, and generic nouns ("option", "business", ...).
# Domain words (buyer, segment, enterprise, deployment, pricing, proof, ...)
# are deliberately absent so they remain "meaningful".
_NON_SPECIFIC_WORDS = frozenset(
    {
        # function words / glue
        "i", "we", "you", "it", "this", "that", "these", "those", "the", "a",
        "an", "to", "of", "for", "in", "on", "at", "by", "with", "from", "and",
        "or", "but", "so", "as", "if", "then", "than", "is", "are", "was",
        "were", "be", "been", "being", "am", "do", "does", "did", "should",
        "would", "could", "can", "will", "may", "might", "must", "have", "has",
        "had", "me", "my", "our", "us", "their", "its", "your", "yours",
        "there", "here", "about", "over", "more", "most", "much", "many",
        "any", "all", "some", "which", "who", "what", "when", "where", "how",
        "why", "because", "since", "therefore", "thus", "hence", "given",
        "due", "based", "through", "into", "onto", "per", "vs", "versus",
        "while", "whereas", "unlike", "instead", "rather", "also", "too",
        "not", "no", "yes", "only", "both", "each", "every", "other", "others",
        "such", "own", "same", "again", "still", "even", "now", "today",
        "already", "yet", "ever", "never", "always", "often", "sometimes",
        "usually", "mostly", "mainly", "simply", "just", "very", "really",
        "quite", "basically", "actually", "totally", "honestly", "definitely",
        "probably", "maybe", "perhaps", "obviously", "clearly", "sure",
        "certainly", "ok", "okay", "fine",
        # generic evaluation / hedges
        "good", "better", "best", "great", "nice", "well", "bad", "worse",
        "worst", "strong", "weak", "solid", "simple", "easy", "easier",
        "easiest", "clear", "obvious", "important", "big", "small", "large",
        "new", "old", "right", "now", "lot", "lots", "bit", "stuff", "things",
        "thing", "way", "ways",
        # generic decision words
        "option", "options", "choice", "choices", "one", "ones", "pick",
        "picks", "picking", "picked", "choose", "chooses", "choosing", "chose",
        "chosen", "select", "selects", "selecting", "selected", "selection",
        "decide", "decides", "deciding", "decided", "decision", "prefer",
        "prefers", "preferred", "preference", "like", "likes", "liked",
        "liking", "love", "loves", "loved", "favor", "favors", "favored",
        "go", "goes", "going", "went", "make", "makes", "making", "made",
        "get", "gets", "getting", "got", "put", "puts", "take", "takes",
        "taking", "took", "use", "uses", "using", "used", "want", "wants",
        "wanting", "wanted", "need", "needs", "needing", "needed", "think",
        "thinks", "thinking", "thought", "believe", "believes", "believed",
        "feel", "feels", "feeling", "felt", "seem", "seems", "seeming",
        "seemed", "look", "looks", "looking", "looked", "sound", "sounds",
        "sounding", "sounded", "say", "says", "saying", "said", "tell",
        "tells", "telling", "told", "know", "knows", "knowing", "knew", "see",
        "sees", "seeing", "saw", "keep", "keeps", "keeping", "kept", "hold",
        "holds", "holding", "held", "let", "lets", "letting", "fit", "fits",
        "fitting", "suit", "suits", "suiting", "suited", "align", "aligns",
        "aligned", "aligning", "alignment", "resonate", "resonates",
        "resonated", "appeal", "appeals", "appealed", "work", "works",
        "worked", "working",
        # generic nouns
        "business", "businesses", "company", "companies", "firm", "firms",
        "product", "products", "platform", "platforms", "solution",
        "solutions", "service", "services", "offer", "offers", "offering",
        "offerings", "tool", "tools", "software", "app", "apps", "team",
        "teams", "people", "person", "users", "user", "customer", "customers",
        "everyone", "everything", "anything", "anyone", "something",
        "someone", "nothing", "nobody", "gut", "intuition", "instinct",
        "vibe", "vibes", "sense", "opinion", "guess",
        # vague strategic filler
        "vision", "future", "long", "term", "mission", "goal", "goals",
        "objective", "objectives", "matter", "matters", "thing",
    }
)

# Purely generic answers (normalized to lowercase words separated by spaces).
_GENERIC_PHRASES = frozenset(
    {
        "sounds best",
        "sounds good",
        "sound best",
        "sound good",
        "sounds better",
        "sounds right",
        "sounds fine",
        "looks good",
        "look good",
        "looks best",
        "look best",
        "looks right",
        "looks fine",
        "feels right",
        "feel right",
        "it feels right",
        "feels best",
        "feels good",
        "seems best",
        "seems good",
        "seems right",
        "seems fine",
        "best option",
        "best choice",
        "best one",
        "best overall",
        "the best option",
        "the best one",
        "this is better",
        "it is better",
        "this is best",
        "it is best",
        "i like it",
        "i like this",
        "we like it",
        "we like this",
        "i prefer it",
        "i prefer this",
        "just pick it",
        "just pick this",
        "go with it",
        "go with this",
        "let's go with it",
        "lets go with it",
        "why not",
        "i think so",
        "i guess so",
        "whatever works",
        "either is fine",
        "obviously the best",
        "clearly the best",
        "it seems best",
        "it looks good",
        "it sounds good",
        "this one is best",
        "that one is best",
    }
)

_BUYER_MARKER_RE = re.compile(
    r"\b(?:buyers?|customers?|segments?|markets?|teams?|smbs?|smb|startups?|"
    r"enterprises?|mid\s*market|midmarket|icp|personas?|users?|reps?|sales|"
    r"founders?|regulated|budget\s*conscious|price\s*sensitive|developers?|"
    r"operators?|companies|company|businesses?|business|organizations?|orgs?|"
    r"verticals?|industr(?:y|ies)|accounts?|champions?|decision\s*makers?|"
    r"stakeholders?|prospects?|leads?|enterprise\s*teams?)\b"
)
_TRADEOFF_MARKER_RE = re.compile(
    r"\b(?:accept(?:s|ed|ing)?|lose(?:s|ing|t)?|los(?:e|es|ing)|sacrific(?:e|es|ed|ing)|"
    r"give up|giving up|gives up|gave up|trade(?:s|d|ing)?|trade\s*offs?|"
    r"drop(?:s|ped|ping)?|forego(?:es|ing)?|forgo(?:es|ing)?|"
    r"abandon(?:s|ed|ing)?|ignor(?:e|es|ed|ing)|skip(?:s|ped|ping)?|"
    r"reject(?:s|ed|ing)?|deprioriti[sz](?:e|es|ed|ing)|"
    r"prioriti[sz](?:e|es|ed|ing)|focus(?:es|ed|ing)? on|instead of|"
    r"rather than|versus|vs|over|against|target(?:s|ed|ing)?|"
    r"aim(?:s|ed|ing)? at|go(?:es|ing)? after|leave(?:s|ing)?|"
    r"not for|exclude(?:s|d|ing)?|cater(?:s|ing)? to|choose(?:s|ing)? .* over)\b"
)
_PROOF_MARKER_RE = re.compile(
    r"\b(?:proof|prove[sdn]?|proving|evidence|data|benchmarks?|benchmarked|"
    r"certif(?:ied|ication|ications)?|soc\s*2|soc2|gdpr|hipaa|iso\s*27001|"
    r"audits?|case stud(?:y|ies)|references?|pilots?|tests?|tested|testing|"
    r"metrics?|numbers?|percent|faster|fastest|speed|slower|cheaper|cheapest|"
    r"costs?|pricing|price[sd]?|sla|uptime|security|compliance|compliant|"
    r"deploy(?:s|ed|ing|ment|ments)?|implementation|onboarding|"
    r"integrations?|time to value|roi|revenue|conversion|churn|retention|"
    r"quotes?|trust center)\b|\d"
)
_REASON_MARKER_RE = re.compile(
    r"\b(?:because|since|therefore|thus|hence|given|due to|based on|"
    r"as a result|so that|so we|so our|so they|so it|which means|means we|"
    r"lets us|enables?|in order to|reason|rationale|why|wins?|winning|won|"
    r"beats?|beating|outperform(?:s|ed|ing)?|differentiat(?:e|es|ed|ing|ion)|"
    r"defensible|advantage|thesis|logic|constraint|mandate|strategy|strategic|"
    r"wedge|position(?:s|ed|ing)?|trade\s*offs?|bets?|betting)\b"
)


def _word_tokens(text: str) -> list[str]:
    """Lowercase word tokens, folding curly apostrophes to straight ones."""
    normalized = (text or "").replace("\u2019", "'").replace("\u2018", "'").lower()
    return _WORD_RE.findall(normalized)


def _marker_text(text: str) -> str:
    """Lowercase text with punctuation normalized to single spaces."""
    folded = (text or "").replace("\u2019", "'").replace("\u2018", "'").lower()
    return re.sub(r"\s+", " ", _MARKER_TEXT_RE.sub(" ", folded)).strip()


def _audit_specific_terms(audit: Audit | None) -> list[str]:
    """Names/IDs from the audit that count as specificity when mentioned."""
    if audit is None:
        return []
    terms: set[str] = set()
    for gap in audit.competitor_gaps:
        name = (gap.competitor_name or "").strip().lower()
        if len(name) >= 3:
            terms.add(name)
    for angle in audit.positioning_angles:
        name = _marker_text(angle.name)
        if len(name) >= 3:
            terms.add(name)
        angle_id = (angle.id or "").strip().lower()
        if len(angle_id) >= 3:
            terms.add(angle_id)
    return sorted(terms)


def _has_specificity(text: str, tokens: list[str], audit: Audit | None) -> bool:
    """True when the rationale names a buyer/trade-off/proof/reason marker."""
    marker_text = _marker_text(text)
    for pattern in (
        _BUYER_MARKER_RE,
        _TRADEOFF_MARKER_RE,
        _PROOF_MARKER_RE,
        _REASON_MARKER_RE,
    ):
        if pattern.search(marker_text):
            return True
    # Mentioning an actual competitor or positioning angle from the audit is
    # also concrete, even if it lacks a generic marker word.
    for term in _audit_specific_terms(audit):
        if " " in term:
            if term in marker_text:
                return True
        elif term in tokens:
            return True
    return False


def validate_rationale_substance(rationale: str, audit: Audit | None = None) -> bool:
    """Return True when ``rationale`` is a substantive Gate 2 justification.

    Deterministic rules:

    1. At least ``MIN_RATIONALE_WORDS`` (6) words.
    2. Not a purely generic answer ("sounds best", "looks good", "i like it",
       etc.) regardless of casing or punctuation.
    3. At least two meaningful (non-filler, non-generic) tokens.
    4. At least one specificity signal: a buyer/segment mention, a trade-off
       marker, a proof/numeric marker, a reason marker, or a named competitor
       / positioning angle from ``audit``.

    The check is intentionally tolerant of phrasing: any reasonable sentence
    that names a buyer and/or trade-off passes.
    """
    text = (rationale or "").strip()
    if not text:
        return False
    tokens = _word_tokens(text)
    if len(tokens) < MIN_RATIONALE_WORDS:
        return False
    bare = " ".join(tokens)
    if bare in _GENERIC_PHRASES:
        return False
    meaningful = [token for token in tokens if token not in _NON_SPECIFIC_WORDS]
    if len(meaningful) < 2:
        return False
    return _has_specificity(text, tokens, audit)


# ---------------------------------------------------------------------------
# Angle selection and mutual-exclusivity validation
# ---------------------------------------------------------------------------


def _validate_angle_selection(
    audit: Audit,
    selected_angle_id: str,
) -> tuple[PositioningAngle | None, list[ValidationIssue]]:
    """Return the one selected angle plus any exclusivity findings."""
    requested = selected_angle_id if isinstance(selected_angle_id, str) else str(selected_angle_id)
    matches = [angle for angle in audit.positioning_angles if angle.id == requested]
    if len(matches) != 1:
        available = [angle.id for angle in audit.positioning_angles]
        return None, [
            ValidationIssue(
                code="invalid_angle_selection",
                message=(
                    f"selected_angle_id {requested!r} must exactly match one of "
                    f"the audit's {len(available)} positioning angle(s): "
                    f"{', '.join(available) or 'none available'}."
                ),
                severity=ValidationSeverity.error,
                entity_type="positioning_angle",
                entity_id=requested,
                field="selected_angle_id",
                details={
                    "selected_angle_id": requested,
                    "available_angle_ids": available,
                },
            )
        ]

    selected = matches[0]
    issues: list[ValidationIssue] = []
    other_ids = {
        angle.id for angle in audit.positioning_angles if angle.id != selected.id
    }
    conflicts = list(selected.conflicts_with or [])

    if selected.id in conflicts:
        issues.append(
            ValidationIssue(
                code="angle_conflict_self_reference",
                message=(
                    f"Positioning angle '{selected.id}' lists itself in "
                    "conflicts_with; a selection cannot conflict with itself."
                ),
                severity=ValidationSeverity.warning,
                entity_type="positioning_angle",
                entity_id=selected.id,
                field="conflicts_with",
                details={"conflicts_with": conflicts},
            )
        )

    for conflict_id in conflicts:
        if conflict_id == selected.id:
            continue
        if conflict_id not in other_ids:
            issues.append(
                ValidationIssue(
                    code="angle_conflict_unknown_reference",
                    message=(
                        f"Positioning angle '{selected.id}' declares conflict "
                        f"with unknown angle '{conflict_id}'."
                    ),
                    severity=ValidationSeverity.warning,
                    entity_type="positioning_angle",
                    entity_id=selected.id,
                    field="conflicts_with",
                    details={
                        "unknown_conflict_id": conflict_id,
                        "available_angle_ids": sorted(other_ids),
                    },
                )
            )

    if not conflicts and other_ids:
        issues.append(
            ValidationIssue(
                code="angle_conflicts_not_declared",
                message=(
                    f"Positioning angle '{selected.id}' declares no "
                    "conflicts_with entries; selecting this single angle still "
                    "rejects the other candidate angles."
                ),
                severity=ValidationSeverity.info,
                entity_type="positioning_angle",
                entity_id=selected.id,
                field="conflicts_with",
                details={"available_angle_ids": sorted(other_ids)},
            )
        )

    return selected, issues


def evaluate_gate2_rationale(
    audit: Audit,
    selected_angle_id: str,
    rationale: str,
) -> CoachResult:
    """Evaluate one Gate 2 angle selection and rationale.

    - Invalid ``selected_angle_id`` returns ``approved=False`` with a
      ``validation_issues`` entry whose ``code`` is
      ``invalid_angle_selection`` (carries no coach question; the route
      rejects it as a bad request).
    - A short or generic rationale returns ``approved=False`` and
      ``coach_feedback`` equal to the single pushback question
      "Which specific buyer segment are you accepting losing here?" plus a
      ``generic_rationale`` validation issue.
    - A valid selection with a substantive rationale returns
      ``approved=True`` and ``coach_feedback=None``. Mutual-exclusivity
      findings are reported as non-blocking issues; a valid selection is not
      rejected merely because ``conflicts_with`` is empty.
    """
    selected, issues = _validate_angle_selection(audit, selected_angle_id)
    if selected is None:
        return CoachResult(
            approved=False,
            coach_feedback=None,
            validation_issues=issues,
        )

    if not validate_rationale_substance(rationale, audit):
        issues.append(
            ValidationIssue(
                code="generic_rationale",
                message=(
                    "Gate 2 rationale is too short or generic; state the "
                    "specific buyer segment being given up and why the "
                    "trade-off is worth it."
                ),
                severity=ValidationSeverity.warning,
                entity_type="gate2_decision",
                entity_id=selected.id,
                field="rationale",
                details={
                    "selected_angle_id": selected.id,
                    "min_words": MIN_RATIONALE_WORDS,
                },
            )
        )
        return CoachResult(
            approved=False,
            coach_feedback=generic_rationale_feedback(selected),
            validation_issues=issues,
        )

    return CoachResult(
        approved=True,
        coach_feedback=None,
        validation_issues=issues,
    )


__all__ = [
    "CoachResult",
    "GENERIC_RATIONALE_FEEDBACK",
    "MIN_RATIONALE_WORDS",
    "evaluate_gate2_rationale",
    "generic_rationale_feedback",
    "validate_rationale_substance",
]
