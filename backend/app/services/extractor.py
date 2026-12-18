"""Stage 2 extraction for Redline GTM: claims, gaps, and positioning angles.

Public API
----------
``extract_audit(audit_id, chunks, *, settings=None, provider=None)``
    Extract startup ``Claim`` records, competitor ``CompetitorGap`` records,
    and 2-4 mutually exclusive ``PositioningAngle`` candidates from Stage 1
    ``SourceChunk`` records. The LLM provider path demands strict JSON matching
    ``claims`` / ``competitor_gaps`` / ``positioning_angles``; payloads are
    parsed with ``extra="forbid"`` Pydantic models, verified by
    ``citation_guard``, and reconciled against generated claim IDs. Any
    provider error, invalid JSON, schema failure, or unusable extraction falls
    back to the offline deterministic heuristic extractor and records a
    ``llm_fallback_heuristic`` ``ValidationIssue``.

Deterministic heuristic rules (offline, no network, zero paid APIs)
-------------------------------------------------------------------
- Claims are selected only from ``SourceRole.startup`` chunks. A sentence
  qualifies when it carries a numeric/proof token or a value/marketing claim
  keyword. ``proof_level`` is ``Proven`` when the sentence contains a concrete
  verification cue (percentage, currency, certification, SLA, benchmark/case
  study, customer count, or number+unit), ``Vague`` when it relies on marketing
  adjectives without proof, and ``Unbacked`` otherwise. Quotes are exact
  substrings of the referenced chunk, capped at 240 characters.
- Competitor gaps are selected only from ``SourceRole.competitor`` chunks and
  tied to a generated startup claim. Sentences matching weakness/pricing/
  limitation keywords become gaps; each competitor chunk always yields at
  least one gap when it has extractable text (falling back to its first
  meaningful sentence as low-severity ``commodity_noise``).
- Positioning angles are derived from detected claim categories and gap
  patterns: ``Fastest Path to Value``, ``Proof-First Challenger``,
  ``Enterprise-Ready Specialist``, and ``Price-Smart Operator``. Every
  generated angle declares all other generated angle IDs in ``conflicts_with``.
- ``citation_guard.filter_valid_claims`` / ``filter_valid_gaps`` verify every
  quote against its chunk; invalid claims and gaps are dropped and their issues
  are returned. ``bias.detect_bias_disclosures`` runs on the final evidence.

This module never asks an LLM to invent numeric scores; Stage 2 scoring lives
in ``scoring.py``.
"""
from __future__ import annotations

import json
import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Annotated, Any
from urllib.parse import urlparse

from pydantic import Field, StringConstraints, model_validator

from ..config import LLMProviderName, Settings, get_settings
from ..schemas import (
    Claim,
    ClaimCategory,
    CompetitorGap,
    GapType,
    PageType,
    PositioningAngle,
    ProofLevel,
    Severity,
    SourceChunk,
    SourceRole,
    StrictModel,
    ValidationIssue,
    ValidationSeverity,
)
from . import bias, citation_guard
from . import providers as provider_registry
from .providers import (
    EXTRACTION_CONTEXT_CLOSE,
    EXTRACTION_CONTEXT_OPEN,
    DeterministicHeuristicProvider,
    LLMProvider,
)

logger = logging.getLogger(__name__)


def get_provider(
    settings: Settings | None = None,
    provider: str | LLMProviderName | None = None,
) -> LLMProvider:
    """Resolve a provider through ``providers.get_provider`` (patchable seam)."""
    return provider_registry.get_provider(settings, provider)


#: Quotes are capped at this many characters and must remain verbatim.
MAX_QUOTE_LENGTH = 240

_MIN_CLAIM_SENTENCE_CHARS = 15
_MIN_GAP_SENTENCE_CHARS = 12

EXTRACTION_SYSTEM_PROMPT = (
    "You are an evidence extraction analyst for a GTM positioning audit. "
    "Work only from the supplied source chunks and return a single JSON object "
    "with exactly the keys claims, competitor_gaps, and positioning_angles.\n"
    "Rules:\n"
    "1. Claims come only from chunks with role 'startup' and must be concrete "
    "value claims; assign category (speed|cost|compliance|roi|ux|other) and "
    "proof_level (Proven|Vague|Unbacked) from the evidence in the sentence.\n"
    "2. Competitor gaps come only from chunks with role 'competitor'; each gap "
    "quotes a weakness, limitation, pricing condition, or generic/commodity "
    "claim and references one generated claim_id.\n"
    "3. Every exact_quote and competitor_quote must be a verbatim substring of "
    "its source_chunk_id's text_snippet (max 240 characters). Never paraphrase "
    "quotes, never merge fragments with ellipses, and do not wrap quotes in "
    "quotation marks or markdown.\n"
    "4. Positioning angles are 2-4 distinct, mutually exclusive strategic "
    "trade-offs derived from the claims and gaps; each states who it wins, the "
    "proof it requires, and what it gives up.\n"
    "5. Do not assign IDs to claims, gaps, or angles, and do not compute or "
    "return numeric scores.\n"
    "6. Output JSON only - no markdown fences, commentary, or extra keys."
)

EXTRACTION_SCHEMA_HINT = """Required JSON shape (all fields required, no extra keys):
{
  "claims": [
    {
      "text": "string",
      "category": "speed" | "cost" | "compliance" | "roi" | "ux" | "other",
      "proof_level": "Proven" | "Vague" | "Unbacked",
      "source_chunk_id": "string (startup chunk id)",
      "exact_quote": "string verbatim substring of source chunk"
    }
  ],
  "competitor_gaps": [
    {
      "claim_id": "string, e.g. '<audit_id>-claim-001'",
      "competitor_name": "string",
      "gap_type": "commodity_noise" | "credibility_gap" | "undercut" | "advantage",
      "competitor_quote": "string verbatim substring of competitor chunk",
      "source_chunk_id": "string (competitor chunk id)",
      "severity": "High" | "Medium" | "Low"
    }
  ],
  "positioning_angles": [
    {
      "name": "string",
      "who_it_wins": "string",
      "required_proof": "string",
      "gives_up": "string"
    }
  ]
}
Enums are case-sensitive. Return 2-4 distinct positioning_angles. Keep every
quote <= 240 characters. Do not include id, triage_status, or score fields."""

_NonEmptyText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1)
]

# ---------------------------------------------------------------------------
# Text splitting and classification patterns
# ---------------------------------------------------------------------------

_SENTENCE_SPLIT_RE = re.compile(
    r'(?<=[.!?])\s+|(?<=[.!?]["\'”’)\]])\s+|\n+'
)

_NUMERIC_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9])\d+(?:[.,]\d+)?|[%$€£]")

_CLAIM_VALUE_RE = re.compile(
    r"\b(?:"
    r"faster|fastest|fast|quicker?|quickly|slower|"
    r"seconds?|minutes?|hours?|days?|weeks?|months?|"
    r"deploy(?:s|ed|ment|ments)?|go(?:es)? live|onboard(?:ing)?|implementation|"
    r"saves?|saved|saving|savings|reduce[ds]?|increase[ds]?|lower|"
    r"pricing|prices?|priced|costs?|fees?|billed|annual(?:ly)?|"
    r"per[- ]?(?:user|seat|month|year|record)|"
    r"roi|revenue|pipeline|forecast\w*|growth|conversion|churn|productivity|"
    r"benchmark|"
    r"uptime|sla|certified|certification|compliance|soc ?2|hipaa|gdpr|"
    r"iso ?27001|pci|fedramp|security|encryption|penetration|trust center|"
    r"intuitive|easy|simple|delightful|modern|dashboard\w*|workflow\w*|"
    r"automation|integrations?|prebuilt|"
    r"unlike|compared|versus|guarantee[ds]?|free|trial"
    r")\b",
    re.IGNORECASE,
)

_MARKETING_RE = re.compile(
    r"(?:\b(?:"
    r"best[- ]in[- ]class|world[- ]class|world'?s|industry[- ]leading|leading|"
    r"unmatched|unrivaled|cutting[- ]edge|next[- ]generation|revolutionary|"
    r"game[- ]chang(?:er|ing)|seamless(?:ly)?|robust|powerful|delightful|"
    r"intuitive|modern|enterprise[- ]grade|best|most|great|superior|"
    r"easy(?:[- ]to[- ]use)?|simple|cleaner|better|affordable|scalable|"
    r"reliable|trusted|loved|innovative|ai[- ]powered|"
    r"state[- ]of[- ]the[- ]art|effortless|frictionless"
    r")\b|\bless than\b|\bmore than\b)",
    re.IGNORECASE,
)

_PERCENT_RE = re.compile(r"\b\d+(?:\.\d+)?\s?%")
_CURRENCY_RE = re.compile(
    r"[$€£]\s?\d|\b\d+(?:\.\d+)?\s?(?:usd|dollars?|eur|euros?|gbp)\b",
    re.IGNORECASE,
)
_CERT_RE = re.compile(
    r"\b(?:soc ?2(?:\s+type\s+(?:i|ii))?|soc2|hipaa|gdpr|iso ?27001|"
    r"pci[- ]?dss|fedramp|ccpa)\b",
    re.IGNORECASE,
)
_SLA_RE = re.compile(r"\b(?:uptime|sla)\b", re.IGNORECASE)
_CASE_PROOF_RE = re.compile(
    r"\b(?:case stud(?:y|ies)|benchmark(?:s|ed)?|verified reviews?|"
    r"customer reviews?|survey|study|named customers?)\b",
    re.IGNORECASE,
)
_CUSTOMER_COUNT_RE = re.compile(
    r"\b\d[\d,.]*\+?\s+(?:customers?|clients?|teams?|companies|users?|reps?|"
    r"accounts?)\b",
    re.IGNORECASE,
)
_NUMBER_UNIT_RE = re.compile(
    r"\b\d[\d,.]*\+?\s*[- ]?(?:days?|hours?|minutes?|seconds?|weeks?|months?|"
    r"years?|records?|seats?|users?|reps?|milliseconds?|ms|x|times?)\b",
    re.IGNORECASE,
)

_COMPLIANCE_RE = re.compile(
    r"\b(?:soc ?2|soc2|hipaa|gdpr|iso ?27001|pci[- ]?dss|fedramp|ccpa|"
    r"compliance|compliant|certif(?:ied|ication)|uptime|sla|penetration test\w*|"
    r"encryption|encrypted|audit log\w*|trust center|nda|role[- ]based access|"
    r"access control\w*|security|data protection|privacy)\b",
    re.IGNORECASE,
)
_COST_RE = re.compile(
    r"(?:[$€£]\s?\d|\b(?:pricing|prices?|priced|costs?|fees?|billed|billing|"
    r"annual(?:ly)?|budget|cheap(?:er|est)?|expensive|affordable|free trial|"
    r"per[- ]?(?:user|seat|record|hour|year)|/user|/month|seats?|"
    r"contracts?|discount)\b)",
    re.IGNORECASE,
)
_SPEED_RE = re.compile(
    r"\b(?:fast(?:er|est)?|quick(?:er|ly)?|speed(?:s|y)?|instant(?:ly)?|"
    r"seconds?|minutes?|deploy(?:s|ed|ment|ments)?|go(?:es)? live|go[- ]live|"
    r"onboard(?:ing)?|implementation|time to value|same[- ]day|real[- ]time)\b",
    re.IGNORECASE,
)
_UX_RE = re.compile(
    r"\b(?:intuitive|easy|ease|simple|simplicity|delightful|modern|dashboard\w*|"
    r"workflows?|automation|automate[ds]?|integrations?|prebuilt|views?|"
    r"experience|user[- ]friendly|interface|mobile|clean(?:er)?|visual|"
    r"templates?|lead scoring|ai features?|usability|ux)\b",
    re.IGNORECASE,
)
_ROI_RE = re.compile(
    r"\b(?:roi|return on investment|revenue|pipeline|forecast\w*|saves?|saved|"
    r"saving|savings|reduce[ds]?|reduction|increase[ds]?|growth|conversion|"
    r"churn|productivity|efficiency|margin|profit\w*|benchmark|median)\b",
    re.IGNORECASE,
)
_TIME_UNIT_RE = re.compile(
    r"\b\d+(?:\.\d+)?\s*[- ]?(?:days?|hours?|minutes?|seconds?|weeks?|"
    r"months?|years?)\b",
    re.IGNORECASE,
)

_GAP_KEYWORD_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\bonly\b",
        r"\brequires?\b",
        r"\brequired\b",
        r"\bmissing\b",
        r"\blacks?\b",
        r"\blimit(?:ed|s|ation|ations)?\b",
        r"\bexpensiv(?:e|er|est)\b",
        r"\bper[- ]?(?:seat|user|month|year|hour|record)\b",
        r"\bper\b",
        r"/user\b",
        r"/month\b",
        r"\benterprises?\b",
        r"\bdemos?\b",
        r"\bcontracts?\b",
        r"\bannual(?:ly)?\b",
        r"\bsetup\b",
        r"\bset up\b",
        r"\bcomplex\b",
        r"\bslow(?:s|ed|ing)?\b",
        r"\badd[- ]?ons?\b",
        r"\bseats?\b",
        r"\bminimum\b",
        r"\bwaitlist\b",
        r"\bcontact sales\b",
        r"\bpricing\b",
        r"\bprices?\b",
        r"\bpriced\b",
        r"\bcosts?\b",
        r"\bbilled\b",
        r"\btiers?\b",
        r"\bno free\b",
        r"\bno\b",
        r"\bconfiguration[- ]heavy\b",
        r"\bmanual\b",
        r"\bspreadsheets?\b",
        r"\bbasic\b",
        r"\bcommodity\b",
        r"\bnot dependable\b",
        r"\brather than\b",
        r"\bcompared with\b",
        r"\bbut\b",
        r"\btakes? (?:days|weeks|months)\b",
        r"\bhigher than\b",
        r"\bmuch higher\b",
        r"\brises?\b",
        r"\bheadcount\b",
        r"\bintegrators?\b",
        r"\bconsultants?\b",
        r"\bre-?test\b",
        r"\badmin\b",
        r"\bunder nda\b",
        r"\btied to\b",
        r"\bvendor review\b",
        r"\bprocurement\b",
        r"\bshared responsibility\b",
        r"\basked for\b",
        r"\bcame up short\b",
        r"\bforced?\b",
        r"\bpowerful once configured\b",
        r"\bfree trial\b",
        r"\bwithout\b",
        r"\bcan'?t\b",
        r"\bcannot\b",
        r"\bunlike\b",
    )
)

_UNDERCUT_RE = re.compile(
    r"(?:[$€£]\s?\d|\b(?:"
    r"pricing|prices?|priced|costs?|billed|annual(?:ly)?|expensive|"
    r"higher than|much higher|rises?|"
    r"per[- ]?(?:seat|user|hour|month|year|record)|/user|/month|add[- ]?ons?|"
    r"per\b|seats?|tiers?|requires?|required|missing|lacks?|limited|limitations?|"
    r"complex|configuration[- ]heavy|manual|spreadsheets?|basic|slow|"
    r"not dependable|no free plan|no free|minimum|waitlist|contact sales|"
    r"contracts?|under nda|tied to|admin|re-?test|forced|custom|integrators?|"
    r"consultants?|headcount|implementation timeline|cost of ownership|only|"
    r"takes? (?:days|weeks|months)|harder to maintain|came up short|limits?|"
    r"restricted"
    r")\b)",
    re.IGNORECASE,
)

_COMMODITY_RE = re.compile(
    r"\b(?:commodity|lead scoring|email templates?|generic|boilerplate|"
    r"off[- ]the[- ]shelf|stock features?)\b",
    re.IGNORECASE,
)

_CREDIBILITY_RE = re.compile(
    r"\b(?:under nda|nda|vendor review|procurement|shared responsibility|"
    r"asked for|came up short|more detailed compliance evidence|usually ask for|"
    r"world'?s #?1|world'?s|#1|industry[- ]leading|best[- ]in[- ]class|"
    r"unmatched|unrivaled|world[- ]class|unproven|not independently|"
    r"no (?:public )?proof|unsubstantiated|trust us|"
    r"reports? (?:is|are) available|self[- ]reported|claims? without)\b",
    re.IGNORECASE,
)

_ADVANTAGE_RE = re.compile(
    r"\b(?:unlike|versus|vs\.?|whereas|while (?:we|our|the startup)|"
    r"we (?:offer|provide|deliver|include)|"
    r"our (?:platform|product|team|pricing)|switch(?:ing)? from|"
    r"compared to (?:us|our))\b",
    re.IGNORECASE,
)

_HIGH_SEVERITY_RE = re.compile(
    r"\b(?:only|requires?|required|missing|limited|expensive|much higher|"
    r"priced separately|add[- ]?ons?|per[- ]?(?:hour|seat|user)|/user|"
    r"implementation timeline|configuration[- ]heavy|manual|spreadsheets?|"
    r"slow|not dependable|no free plan|came up short|under nda|tied to|"
    r"vendor review|procurement|minimum|waitlist|contact sales|"
    r"harder to maintain|cost of ownership|headcount|integrators?|"
    r"consultants?|failed?|lacks?)\b",
    re.IGNORECASE,
)

_GENERIC_HEADINGS = frozenset(
    {
        "pricing",
        "price",
        "plans",
        "plan",
        "features",
        "feature",
        "overview",
        "setup",
        "security",
        "compliance",
        "support",
        "integrations",
        "results",
        "benefits",
        "faq",
        "pros",
        "cons",
        "note",
        "example",
        "summary",
        "details",
        "key points",
    }
)

_GENERIC_TITLE_WORDS = _GENERIC_HEADINGS | {
    "home",
    "product",
    "products",
    "compare",
    "comparison",
    "reviews",
    "review",
    "landing",
    "docs",
    "documentation",
    "blog",
    "about",
    "contact",
    "demo",
    "crm",
}

_KNOWN_BRAND_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Salesforce", re.compile(r"\bsalesforce\b", re.IGNORECASE)),
    ("Pipedrive", re.compile(r"\bpipedrive\b", re.IGNORECASE)),
    ("HubSpot", re.compile(r"\bhubspot\b", re.IGNORECASE)),
    ("Zoho", re.compile(r"\bzoho\b", re.IGNORECASE)),
    (
        "Microsoft Dynamics",
        re.compile(r"\b(?:microsoft\s+)?dynamics(?:\s*365)?\b", re.IGNORECASE),
    ),
    ("Freshsales", re.compile(r"\bfreshsales\b", re.IGNORECASE)),
    ("Monday.com", re.compile(r"\bmonday\.com\b", re.IGNORECASE)),
    ("Copper", re.compile(r"\bcopper\b", re.IGNORECASE)),
    ("Close", re.compile(r"\bclose\s+crm\b", re.IGNORECASE)),
    ("Insightly", re.compile(r"\binsightly\b", re.IGNORECASE)),
    ("SugarCRM", re.compile(r"\bsugarcrm\b", re.IGNORECASE)),
    ("Nutshell", re.compile(r"\bnutshell\b", re.IGNORECASE)),
    ("Keap", re.compile(r"\bkeap\b", re.IGNORECASE)),
    ("ActiveCampaign", re.compile(r"\bactivecampaign\b", re.IGNORECASE)),
    ("Intercom", re.compile(r"\bintercom\b", re.IGNORECASE)),
    ("Zendesk", re.compile(r"\bzendesk\b", re.IGNORECASE)),
    ("ServiceNow", re.compile(r"\bservicenow\b", re.IGNORECASE)),
    ("Oracle", re.compile(r"\boracle\b", re.IGNORECASE)),
    ("SAP", re.compile(r"\bsap\b", re.IGNORECASE)),
    ("Stripe", re.compile(r"\bstripe\b", re.IGNORECASE)),
    ("Asana", re.compile(r"\basana\b", re.IGNORECASE)),
    ("Notion", re.compile(r"\bnotion\b", re.IGNORECASE)),
    ("Jira", re.compile(r"\bjira\b", re.IGNORECASE)),
    ("Atlassian", re.compile(r"\batlassian\b", re.IGNORECASE)),
)

_ANGLE_ORDER: tuple[str, ...] = ("fastest", "proof", "enterprise", "price")

_ANGLE_DEFINITIONS: dict[str, dict[str, str]] = {
    "fastest": {
        "name": "Fastest Path to Value",
        "who_it_wins": (
            "Buyers who need measurable time-to-value fast and will trade "
            "configuration depth for speed."
        ),
        "required_proof": (
            "Dated deployment and time-to-value evidence from named customers"
        ),
        "gives_up": (
            "Enterprise buyers who need deep customisation, long "
            "implementations, and dedicated account teams."
        ),
    },
    "proof": {
        "name": "Proof-First Challenger",
        "who_it_wins": (
            "Skeptical buyers who do not trust marketing claims and want "
            "verified proof before they commit."
        ),
        "required_proof": (
            "Independent verification for every headline claim: certifications, "
            "benchmark methodology, and named customer references"
        ),
        "gives_up": (
            "Buyers who prize brand prestige and broad feature lists over "
            "verified evidence."
        ),
    },
    "enterprise": {
        "name": "Enterprise-Ready Specialist",
        "who_it_wins": (
            "Regulated and mid-market teams that need security and compliance "
            "controls ready on day one."
        ),
        "required_proof": (
            "A current SOC 2 Type II or equivalent report, penetration-testing "
            "evidence, and access-control documentation available without an "
            "enterprise-tier upgrade"
        ),
        "gives_up": (
            "Price-sensitive small teams that only need a lightweight pipeline "
            "and no procurement review."
        ),
    },
    "price": {
        "name": "Price-Smart Operator",
        "who_it_wins": (
            "Budget-conscious operators who want predictable per-seat pricing "
            "with no hidden add-on fees."
        ),
        "required_proof": (
            "A transparent pricing schedule and effective-cost comparison"
        ),
        "gives_up": (
            "Enterprise buyers who need bespoke contracts, custom procurement, "
            "and dedicated support."
        ),
    },
}

_FASTEST_GAP_TOKENS = (
    "deploy",
    "implementation",
    "setup",
    "onboard",
    "time to value",
    "days",
    "weeks",
    "months",
    "configuration",
)
_ENTERPRISE_GAP_TOKENS = (
    "compliance",
    "soc 2",
    "soc2",
    "security",
    "uptime",
    "sla",
    "nda",
    "enterprise",
    "sso",
    "permissions",
    "penetration",
    "gdpr",
    "hipaa",
)
_PRICE_GAP_TOKENS = (
    "pricing",
    "$",
    "per seat",
    "per user",
    "/user",
    "/month",
    "add-on",
    "annual",
    "billed",
    "cost",
    "per hour",
    "seat",
    "tier",
)


# ---------------------------------------------------------------------------
# Strict raw provider payload models
# ---------------------------------------------------------------------------


class RawClaim(StrictModel):
    """One claim as returned by a provider before deterministic ID assignment."""

    text: _NonEmptyText
    category: ClaimCategory
    proof_level: ProofLevel
    source_chunk_id: _NonEmptyText
    exact_quote: _NonEmptyText


class RawCompetitorGap(StrictModel):
    """One competitor gap as returned by a provider before ID assignment."""

    claim_id: _NonEmptyText
    competitor_name: _NonEmptyText
    gap_type: GapType
    competitor_quote: _NonEmptyText
    source_chunk_id: _NonEmptyText
    severity: Severity


class RawPositioningAngle(StrictModel):
    """One candidate positioning angle before deterministic ID assignment."""

    name: _NonEmptyText
    who_it_wins: _NonEmptyText
    required_proof: _NonEmptyText
    gives_up: _NonEmptyText


class RawExtraction(StrictModel):
    """Strict three-key JSON payload expected from every provider."""

    claims: list[RawClaim]
    competitor_gaps: list[RawCompetitorGap]
    positioning_angles: list[RawPositioningAngle] = Field(min_length=2, max_length=4)

    @model_validator(mode="after")
    def _distinct_angle_names(self) -> RawExtraction:
        names = [angle.name.strip().lower() for angle in self.positioning_angles]
        if len(set(names)) != len(names):
            raise ValueError("positioning_angles names must be distinct.")
        return self


class ExtractionResult(StrictModel):
    """Stage 2 extraction output returned by ``extract_audit``."""

    claims: list[Claim] = Field(default_factory=list)
    competitor_gaps: list[CompetitorGap] = Field(default_factory=list)
    positioning_angles: list[PositioningAngle] = Field(default_factory=list)
    validation_issues: list[ValidationIssue] = Field(default_factory=list)
    bias_disclosures: list[str] = Field(default_factory=list)
    provider_used: str


@dataclass
class _AttemptOutcome:
    """Internal result of one provider extraction attempt."""

    claims: list[Claim] = field(default_factory=list)
    gaps: list[CompetitorGap] = field(default_factory=list)
    angles: list[PositioningAngle] = field(default_factory=list)
    issues: list[ValidationIssue] = field(default_factory=list)
    error: str | None = None


# ---------------------------------------------------------------------------
# Small deterministic helpers
# ---------------------------------------------------------------------------


def _short_error(exc: BaseException) -> str:
    text = str(exc).strip() or exc.__class__.__name__
    return text[:300]


def _has_alnum(text: str) -> bool:
    return any(char.isalnum() for char in text or "")


def _dedupe_key(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def _ordered_unique(values: Sequence[str]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for value in values:
        cleaned = value.strip()
        if not cleaned or cleaned in seen:
            continue
        seen.add(cleaned)
        ordered.append(cleaned)
    return ordered


def _join_names(names: Sequence[str]) -> str:
    if not names:
        return ""
    if len(names) == 1:
        return names[0]
    return ", ".join(names[:-1]) + " and " + names[-1]


def _truncate_at_word(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text.strip()
    cut = text[:limit]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    shortened = cut.strip() or text[:limit].strip()
    return shortened


def _cap_quote(text: str) -> str:
    stripped = text.strip()
    if len(stripped) <= MAX_QUOTE_LENGTH:
        return stripped
    return _truncate_at_word(stripped, MAX_QUOTE_LENGTH)


def _shorten_quote(text: str, limit: int) -> str:
    stripped = text.strip()
    if len(stripped) <= limit:
        return stripped
    cut = _truncate_at_word(stripped, limit)
    return cut.rstrip(" ,;:-") + "..."


def _iter_sentences(text: str) -> list[str]:
    """Split chunk text into trimmed sentence/line pieces.

    Splitting only consumes whitespace delimiters, so every returned sentence
    is an exact substring of ``text`` and can be quoted verbatim.
    """
    if not text or not text.strip():
        return []
    sentences: list[str] = []
    for part in _SENTENCE_SPLIT_RE.split(text):
        sentence = part.strip()
        if not sentence or not _has_alnum(sentence):
            continue
        sentences.append(sentence)
    return sentences


def _starts_lowercase(sentence: str) -> bool:
    for char in sentence:
        if char.isalpha():
            return char.islower()
    return False


def _looks_like_title(sentence: str) -> bool:
    stripped = sentence.strip()
    if not stripped or len(stripped) > 100:
        return False
    if stripped.endswith((".", "!", "?")):
        return False
    if any(separator in stripped for separator in (" — ", " – ", " - ", " | ")):
        return True
    if ": " in stripped and len(stripped) <= 80:
        head = stripped.split(": ", 1)[0].strip().lower()
        if head and head not in _GENERIC_HEADINGS:
            return True
    return False


def _is_claim_candidate(sentence: str) -> bool:
    if len(sentence) < _MIN_CLAIM_SENTENCE_CHARS:
        return False
    if _starts_lowercase(sentence) or _looks_like_title(sentence):
        return False
    if _NUMERIC_TOKEN_RE.search(sentence):
        return True
    if _CLAIM_VALUE_RE.search(sentence):
        return True
    return bool(_MARKETING_RE.search(sentence))


def _is_gap_candidate(sentence: str) -> bool:
    if len(sentence) < _MIN_GAP_SENTENCE_CHARS:
        return False
    if _starts_lowercase(sentence) or _looks_like_title(sentence):
        return False
    return any(pattern.search(sentence) for pattern in _GAP_KEYWORD_PATTERNS)


def _quote_for_chunk(text: str, chunk_text: str) -> str:
    """Return a verbatim <=240-char quote from ``chunk_text`` or ``""``."""
    candidate = _cap_quote(text)
    if not candidate or not _has_alnum(candidate):
        return ""
    if candidate not in chunk_text:
        return ""
    return candidate


def _classify_category(sentence: str) -> ClaimCategory:
    if _COMPLIANCE_RE.search(sentence):
        return ClaimCategory.compliance
    if _COST_RE.search(sentence):
        return ClaimCategory.cost
    if _SPEED_RE.search(sentence):
        return ClaimCategory.speed
    if _UX_RE.search(sentence):
        return ClaimCategory.ux
    if _ROI_RE.search(sentence):
        return ClaimCategory.roi
    if _TIME_UNIT_RE.search(sentence):
        return ClaimCategory.speed
    return ClaimCategory.other


def _has_proof_cue(sentence: str) -> bool:
    return any(
        pattern.search(sentence)
        for pattern in (
            _PERCENT_RE,
            _CURRENCY_RE,
            _CERT_RE,
            _SLA_RE,
            _CASE_PROOF_RE,
            _CUSTOMER_COUNT_RE,
            _NUMBER_UNIT_RE,
        )
    )


def _classify_proof(sentence: str) -> ProofLevel:
    if _has_proof_cue(sentence):
        return ProofLevel.Proven
    if _MARKETING_RE.search(sentence):
        return ProofLevel.Vague
    return ProofLevel.Unbacked


def _classify_gap_type(sentence: str) -> GapType:
    if _ADVANTAGE_RE.search(sentence):
        return GapType.advantage
    if _CREDIBILITY_RE.search(sentence):
        return GapType.credibility_gap
    if _COMMODITY_RE.search(sentence):
        return GapType.commodity_noise
    if _UNDERCUT_RE.search(sentence):
        return GapType.undercut
    return GapType.commodity_noise


def _classify_severity(sentence: str, gap_type: GapType) -> Severity:
    length = len(sentence)
    strong = bool(_HIGH_SEVERITY_RE.search(sentence))
    if gap_type == GapType.commodity_noise:
        return Severity.Medium if strong and length >= 140 else Severity.Low
    if gap_type == GapType.credibility_gap:
        if strong or length >= 160:
            return Severity.High
        return Severity.Medium if length >= 80 else Severity.Low
    if strong or length >= 160:
        return Severity.High
    return Severity.Medium


# ---------------------------------------------------------------------------
# Competitor name inference
# ---------------------------------------------------------------------------


def _infer_competitor_name(chunk: SourceChunk, ordinal: int) -> str:
    """Infer a deterministic competitor display name for one chunk.

    Prefers the ``source_url`` host (matching known SaaS brands when possible),
    then a known brand mentioned in the snippet, then the title before a
    separator, then ``Competitor {ordinal}``.
    """
    if chunk.source_url:
        parsed = urlparse(chunk.source_url)
        host = (parsed.netloc or "").lower()
        if "@" in host:
            host = host.rsplit("@", 1)[-1]
        host = host.split(":", 1)[0]
        if host.startswith("www."):
            host = host[4:]
        if host:
            first_label = host.split(".", 1)[0]
            for canonical, pattern in _KNOWN_BRAND_PATTERNS:
                if pattern.search(first_label):
                    return canonical
            return host
    for canonical, pattern in _KNOWN_BRAND_PATTERNS:
        if pattern.search(chunk.text_snippet):
            return canonical
    first_line = next(
        (line.strip() for line in chunk.text_snippet.splitlines() if line.strip()),
        "",
    )
    if first_line:
        candidates: list[tuple[int, str]] = []
        for delimiter in (" — ", " – ", " - ", " | ", ": "):
            index = first_line.find(delimiter)
            if index > 0:
                candidates.append((index, first_line[:index].strip()))
        if candidates:
            _, head = min(candidates, key=lambda item: (item[0], len(item[1])))
            normalized = head.strip(" -–—|:").strip()
            if (
                2 <= len(normalized) <= 60
                and normalized.lower() not in _GENERIC_TITLE_WORDS
                and any(char.isalpha() for char in normalized)
            ):
                return normalized
    return f"Competitor {ordinal}"


# ---------------------------------------------------------------------------
# Heuristic raw payload generation
# ---------------------------------------------------------------------------


def _first_meaningful_quote(text: str) -> str:
    sentences = _iter_sentences(text)
    for sentence in sentences:
        if _looks_like_title(sentence) or _starts_lowercase(sentence):
            continue
        quote = _quote_for_chunk(sentence, text)
        if quote:
            return quote
    for sentence in sentences:
        quote = _quote_for_chunk(sentence, text)
        if quote:
            return quote
    return _quote_for_chunk(text, text)


def _fallback_gap_sentence(text: str) -> str:
    sentences = _iter_sentences(text)
    for sentence in sentences:
        if _looks_like_title(sentence) or _starts_lowercase(sentence):
            continue
        if len(sentence) >= _MIN_GAP_SENTENCE_CHARS:
            return sentence
    for sentence in sentences:
        return sentence
    return text.strip()


def _select_claim_id_for_gap(
    sentence: str,
    claim_items: Sequence[Mapping[str, str]],
) -> str | None:
    if not claim_items:
        return None
    category = _classify_category(sentence).value
    for item in claim_items:
        if item.get("category") == category:
            return item.get("claim_id")
    return claim_items[0].get("claim_id")


def _first_claim_quote(
    claims: Sequence[Mapping[str, str]],
    *,
    category: str | None = None,
    proven_only: bool = False,
) -> str:
    for item in claims:
        if category is not None and item.get("category") != category:
            continue
        if proven_only and item.get("proof_level") != ProofLevel.Proven.value:
            continue
        quote = str(item.get("exact_quote") or "").strip()
        if quote:
            return quote
    return ""


def _tailor_angle(
    key: str,
    *,
    competitors_text: str,
    claim_examples: Mapping[str, str],
    proven_example: str,
) -> dict[str, str]:
    base = _ANGLE_DEFINITIONS[key]
    required = base["required_proof"]
    if key == "fastest":
        example = claim_examples.get(
            ClaimCategory.speed.value
        ) or claim_examples.get(ClaimCategory.roi.value, "")
    elif key == "proof":
        example = proven_example or claim_examples.get(
            ClaimCategory.compliance.value, ""
        )
    elif key == "enterprise":
        example = claim_examples.get(ClaimCategory.compliance.value, "")
    else:
        example = claim_examples.get(ClaimCategory.cost.value, "")
    if example:
        required = (
            f"{required}; your claim \"{_shorten_quote(example, 90)}\" must be "
            "independently verifiable"
        )
    if competitors_text:
        required = f"{required}; be ready to show it against {competitors_text}"
    return {
        "name": base["name"],
        "who_it_wins": base["who_it_wins"],
        "required_proof": required.rstrip(".") + ".",
        "gives_up": base["gives_up"],
    }


def _build_angle_payloads(
    claims: Sequence[Mapping[str, str]],
    gaps: Sequence[Mapping[str, str]],
) -> list[dict[str, str]]:
    categories = [str(item.get("category") or "") for item in claims]
    gap_types = [str(item.get("gap_type") or "") for item in gaps]
    gap_quotes = [str(item.get("competitor_quote") or "").lower() for item in gaps]
    proven_count = sum(
        1
        for item in claims
        if item.get("proof_level") == ProofLevel.Proven.value
    )
    competitor_names = _ordered_unique(
        [
            str(item.get("competitor_name") or "")
            for item in gaps
            if str(item.get("competitor_name") or "").strip()
        ]
    )
    competitors_text = _join_names(competitor_names[:3])

    fastest_gap_boost = sum(
        1
        for quote in gap_quotes
        if any(token in quote for token in _FASTEST_GAP_TOKENS)
    )
    enterprise_gap_boost = sum(
        1
        for quote in gap_quotes
        if any(token in quote for token in _ENTERPRISE_GAP_TOKENS)
    )
    price_gap_boost = sum(
        1
        for quote in gap_quotes
        if any(token in quote for token in _PRICE_GAP_TOKENS)
    )
    scores = {
        "fastest": (
            2 * categories.count(ClaimCategory.speed.value)
            + categories.count(ClaimCategory.roi.value)
            + 2 * fastest_gap_boost
        ),
        "proof": (
            3 * gap_types.count(GapType.credibility_gap.value)
            + gap_types.count(GapType.commodity_noise.value)
            + (2 if proven_count else 0)
            + (1 if claims else 0)
        ),
        "enterprise": (
            3 * categories.count(ClaimCategory.compliance.value)
            + 2 * enterprise_gap_boost
        ),
        "price": (
            3 * categories.count(ClaimCategory.cost.value)
            + 2 * price_gap_boost
        ),
    }

    selected = [key for key in _ANGLE_ORDER if scores[key] > 0]
    if not selected:
        selected = ["fastest", "proof"]
    else:
        for key in _ANGLE_ORDER:
            if len(selected) >= 2:
                break
            if key not in selected:
                selected.append(key)
        selected = [key for key in _ANGLE_ORDER if key in selected]

    claim_examples: dict[str, str] = {}
    for category in (
        ClaimCategory.speed,
        ClaimCategory.cost,
        ClaimCategory.compliance,
        ClaimCategory.roi,
        ClaimCategory.ux,
        ClaimCategory.other,
    ):
        quote = _first_claim_quote(
            claims, category=category.value, proven_only=True
        ) or _first_claim_quote(claims, category=category.value)
        if quote:
            claim_examples[category.value] = quote
    proven_example = _first_claim_quote(claims, proven_only=True)

    return [
        _tailor_angle(
            key,
            competitors_text=competitors_text,
            claim_examples=claim_examples,
            proven_example=proven_example,
        )
        for key in selected[:4]
    ]


def heuristic_extract_payload(
    audit_id: str,
    chunks: Sequence[SourceChunk],
) -> dict[str, Any]:
    """Run the offline deterministic extractor and return a raw payload dict.

    The returned dict matches ``RawExtraction`` exactly (``claims``,
    ``competitor_gaps``, ``positioning_angles``) so it flows through the same
    strict validation and citation verification as LLM output. Claim IDs
    ``<audit_id>-claim-NNN`` are assigned in returned order and referenced by
    the generated competitor gaps.
    """
    chunk_list = list(chunks)
    startup_chunks = [c for c in chunk_list if c.role == SourceRole.startup]
    competitor_chunks = [c for c in chunk_list if c.role == SourceRole.competitor]

    claim_items: list[dict[str, str]] = []
    seen_claims: set[str] = set()
    for chunk in startup_chunks:
        for sentence in _iter_sentences(chunk.text_snippet):
            if not _is_claim_candidate(sentence):
                continue
            key = _dedupe_key(sentence)
            if key in seen_claims:
                continue
            quote = _quote_for_chunk(sentence, chunk.text_snippet)
            if not quote:
                continue
            seen_claims.add(key)
            claim_items.append(
                {
                    "text": quote,
                    "category": _classify_category(quote).value,
                    "proof_level": _classify_proof(quote).value,
                    "source_chunk_id": chunk.id,
                    "exact_quote": quote,
                }
            )
    if startup_chunks and not claim_items:
        for chunk in startup_chunks:
            quote = _first_meaningful_quote(chunk.text_snippet)
            if not quote:
                continue
            claim_items.append(
                {
                    "text": quote,
                    "category": _classify_category(quote).value,
                    "proof_level": _classify_proof(quote).value,
                    "source_chunk_id": chunk.id,
                    "exact_quote": quote,
                }
            )
            break

    claims_payload: list[dict[str, str]] = []
    for index, item in enumerate(claim_items, start=1):
        item["claim_id"] = f"{audit_id}-claim-{index:03d}"
        claims_payload.append(
            {
                "text": item["text"],
                "category": item["category"],
                "proof_level": item["proof_level"],
                "source_chunk_id": item["source_chunk_id"],
                "exact_quote": item["exact_quote"],
            }
        )

    gap_payload: list[dict[str, str]] = []
    seen_gaps: set[str] = set()
    for ordinal, chunk in enumerate(competitor_chunks, start=1):
        competitor_name = _infer_competitor_name(chunk, ordinal)
        sentences = _iter_sentences(chunk.text_snippet)
        candidates = [s for s in sentences if _is_gap_candidate(s)]
        used_fallback = not candidates
        if used_fallback:
            fallback_sentence = _fallback_gap_sentence(chunk.text_snippet)
            if fallback_sentence:
                candidates = [fallback_sentence]
        for sentence in candidates:
            key = f"{competitor_name.strip().lower()}::{_dedupe_key(sentence)}"
            if key in seen_gaps:
                continue
            quote = _quote_for_chunk(sentence, chunk.text_snippet)
            if not quote:
                continue
            claim_id = _select_claim_id_for_gap(quote, claim_items)
            if claim_id is None:
                continue
            seen_gaps.add(key)
            if used_fallback:
                gap_type = GapType.commodity_noise
                severity = Severity.Low
            else:
                gap_type = _classify_gap_type(quote)
                severity = _classify_severity(quote, gap_type)
            gap_payload.append(
                {
                    "claim_id": claim_id,
                    "competitor_name": competitor_name,
                    "gap_type": gap_type.value,
                    "competitor_quote": quote,
                    "source_chunk_id": chunk.id,
                    "severity": severity.value,
                }
            )

    angle_payload = _build_angle_payloads(claims_payload, gap_payload)
    return {
        "claims": claims_payload,
        "competitor_gaps": gap_payload,
        "positioning_angles": angle_payload,
    }


# ---------------------------------------------------------------------------
# Context encoding/decoding and prompt construction
# ---------------------------------------------------------------------------


def chunks_from_context(
    audit_id: str,
    raw_chunks: Sequence[Mapping[str, Any]],
) -> list[SourceChunk]:
    """Rebuild ``SourceChunk`` records from the prompt's context block."""
    chunks: list[SourceChunk] = []
    for index, raw in enumerate(raw_chunks, start=1):
        if not isinstance(raw, Mapping):
            continue
        snippet = str(raw.get("text_snippet") or "")
        if not snippet:
            continue
        try:
            role = SourceRole(str(raw.get("role") or SourceRole.startup.value))
            page_type = PageType(str(raw.get("page_type") or PageType.other.value))
        except ValueError:
            continue
        source_url_raw = raw.get("source_url")
        source_url = str(source_url_raw).strip() if source_url_raw else None
        chunk_id = str(raw.get("id") or f"{audit_id}-chunk-{index:03d}")
        chunks.append(
            SourceChunk(
                id=chunk_id,
                audit_id=audit_id,
                role=role,
                source_url=source_url or None,
                page_type=page_type,
                text_snippet=snippet,
            )
        )
    return chunks


def build_user_prompt(audit_id: str, chunks: Sequence[SourceChunk]) -> str:
    """Build the user prompt with chunk IDs and verbatim chunk text."""
    context = {
        "audit_id": audit_id,
        "chunks": [
            {
                "id": chunk.id,
                "role": chunk.role.value,
                "source_url": chunk.source_url,
                "page_type": chunk.page_type.value,
                "text_snippet": chunk.text_snippet,
            }
            for chunk in chunks
        ],
    }
    context_json = json.dumps(context, ensure_ascii=False, separators=(",", ":"))
    return (
        f"Audit ID: {audit_id}\n"
        "Extract positioning evidence from the source chunks below.\n"
        "Claims are numbered in the order you return them: "
        f"'{audit_id}-claim-001', '{audit_id}-claim-002', and so on. "
        "Every competitor_gap.claim_id must reference one of those IDs.\n"
        "Copy exact_quote and competitor_quote verbatim from the referenced "
        "chunk's text_snippet (substring, at most "
        f"{MAX_QUOTE_LENGTH} characters).\n"
        "Never invent quotes, facts, or chunk IDs. Do not compute numeric "
        "scores.\n\n"
        f"SOURCE CHUNKS:\n{EXTRACTION_CONTEXT_OPEN}\n{context_json}\n{EXTRACTION_CONTEXT_CLOSE}\n"
    )


# ---------------------------------------------------------------------------
# Payload validation, materialization, and reconciliation
# ---------------------------------------------------------------------------


def _has_role_text(chunks: Sequence[SourceChunk], role: SourceRole) -> bool:
    return any(
        chunk.role == role and _has_alnum(chunk.text_snippet) for chunk in chunks
    )


def _validate_raw_coverage(raw: RawExtraction, chunks: Sequence[SourceChunk]) -> None:
    if _has_role_text(chunks, SourceRole.startup) and not raw.claims:
        raise ValueError(
            "Extraction returned no claims for the supplied startup chunks."
        )
    if (
        raw.claims
        and _has_role_text(chunks, SourceRole.competitor)
        and not raw.competitor_gaps
    ):
        raise ValueError(
            "Extraction returned no competitor gaps for the supplied competitor "
            "chunks."
        )


async def _generate_raw_payload(
    provider: LLMProvider,
    audit_id: str,
    chunks: Sequence[SourceChunk],
) -> RawExtraction:
    user_prompt = build_user_prompt(audit_id, chunks)
    data = await provider.generate_json(
        EXTRACTION_SYSTEM_PROMPT,
        user_prompt,
        EXTRACTION_SCHEMA_HINT,
    )
    if not isinstance(data, dict):
        raise ValueError("Provider returned a non-object JSON payload.")
    raw = RawExtraction.model_validate(data)
    _validate_raw_coverage(raw, chunks)
    return raw


def _materialize_payload(
    audit_id: str,
    raw: RawExtraction,
) -> tuple[list[Claim], list[CompetitorGap], list[PositioningAngle]]:
    claims = [
        Claim(
            id=f"{audit_id}-claim-{index:03d}",
            text=item.text,
            category=item.category,
            proof_level=item.proof_level,
            source_chunk_id=item.source_chunk_id,
            exact_quote=_cap_quote(item.exact_quote),
        )
        for index, item in enumerate(raw.claims, start=1)
    ]
    gaps = [
        CompetitorGap(
            id=f"{audit_id}-gap-{index:03d}",
            claim_id=item.claim_id,
            competitor_name=item.competitor_name,
            gap_type=item.gap_type,
            competitor_quote=_cap_quote(item.competitor_quote),
            source_chunk_id=item.source_chunk_id,
            severity=item.severity,
        )
        for index, item in enumerate(raw.competitor_gaps, start=1)
    ]
    angle_ids = [
        f"{audit_id}-angle-{index}"
        for index in range(1, len(raw.positioning_angles) + 1)
    ]
    angles = [
        PositioningAngle(
            id=angle_id,
            name=item.name,
            who_it_wins=item.who_it_wins,
            required_proof=item.required_proof,
            gives_up=item.gives_up,
            conflicts_with=[other for other in angle_ids if other != angle_id],
        )
        for angle_id, item in zip(angle_ids, raw.positioning_angles, strict=True)
    ]
    return claims, gaps, angles


def _filter_claims_by_role(
    claims: Sequence[Claim],
    chunks_by_id: Mapping[str, SourceChunk],
) -> tuple[list[Claim], list[ValidationIssue]]:
    kept: list[Claim] = []
    issues: list[ValidationIssue] = []
    for claim in claims:
        chunk = chunks_by_id.get(claim.source_chunk_id)
        if chunk is not None and chunk.role != SourceRole.startup:
            issues.append(
                ValidationIssue(
                    code="claim_source_role_mismatch",
                    message=(
                        f"Claim '{claim.id}' references chunk '{chunk.id}' with "
                        f"role '{chunk.role.value}'; claims must come from "
                        "startup chunks."
                    ),
                    severity=ValidationSeverity.error,
                    entity_type="claim",
                    entity_id=claim.id,
                    field="source_chunk_id",
                    details={
                        "source_chunk_id": chunk.id,
                        "role": chunk.role.value,
                    },
                )
            )
            continue
        kept.append(claim)
    return kept, issues


def _filter_gaps_by_role(
    gaps: Sequence[CompetitorGap],
    chunks_by_id: Mapping[str, SourceChunk],
) -> tuple[list[CompetitorGap], list[ValidationIssue]]:
    kept: list[CompetitorGap] = []
    issues: list[ValidationIssue] = []
    for gap in gaps:
        chunk = chunks_by_id.get(gap.source_chunk_id)
        if chunk is not None and chunk.role != SourceRole.competitor:
            issues.append(
                ValidationIssue(
                    code="gap_source_role_mismatch",
                    message=(
                        f"Competitor gap '{gap.id}' references chunk '{chunk.id}' "
                        f"with role '{chunk.role.value}'; gaps must come from "
                        "competitor chunks."
                    ),
                    severity=ValidationSeverity.error,
                    entity_type="competitor_gap",
                    entity_id=gap.id,
                    field="source_chunk_id",
                    details={
                        "source_chunk_id": chunk.id,
                        "role": chunk.role.value,
                    },
                )
            )
            continue
        kept.append(gap)
    return kept, issues


def _reconcile_gap_claims(
    gaps: Sequence[CompetitorGap],
    claims: Sequence[Claim],
) -> tuple[list[CompetitorGap], list[ValidationIssue]]:
    if not gaps:
        return [], []
    issues: list[ValidationIssue] = []
    if not claims:
        for gap in gaps:
            issues.append(
                ValidationIssue(
                    code="gap_without_claim",
                    message=(
                        f"Competitor gap '{gap.id}' cannot be tied to a startup "
                        "claim because no valid claim was extracted."
                    ),
                    severity=ValidationSeverity.warning,
                    entity_type="competitor_gap",
                    entity_id=gap.id,
                    field="claim_id",
                    details={"claim_id": gap.claim_id},
                )
            )
        return [], issues
    valid_claim_ids = {claim.id for claim in claims}
    fallback_claim_id = claims[0].id
    reconciled: list[CompetitorGap] = []
    for gap in gaps:
        if gap.claim_id in valid_claim_ids:
            reconciled.append(gap)
            continue
        updated = gap.model_copy(update={"claim_id": fallback_claim_id})
        reconciled.append(updated)
        issues.append(
            ValidationIssue(
                code="gap_claim_reference_reassigned",
                message=(
                    f"Competitor gap '{gap.id}' referenced claim "
                    f"'{gap.claim_id}' which was not extracted; reassigned to "
                    f"'{fallback_claim_id}'."
                ),
                severity=ValidationSeverity.warning,
                entity_type="competitor_gap",
                entity_id=gap.id,
                field="claim_id",
                details={
                    "requested_claim_id": gap.claim_id,
                    "claim_id": fallback_claim_id,
                },
            )
        )
    return reconciled, issues


_REPAIR_STOPWORDS = frozenset(
    {
        "about", "after", "all", "also", "and", "any", "are", "but", "can",
        "for", "from", "has", "have", "into", "its", "more", "not", "our",
        "out", "that", "the", "their", "them", "then", "there", "these",
        "they", "this", "was", "were", "will", "with", "you", "your",
    }
)


def _repair_tokens(text: str) -> set[str]:
    return {
        token
        for token in re.findall(r"[a-z0-9]+", citation_guard.normalize_text(text))
        if len(token) >= 3 and token not in _REPAIR_STOPWORDS
    }


def _best_window_ratio(needle: str, haystack: str) -> float:
    """Best SequenceMatcher ratio of ``needle`` against equal-length windows."""
    if not needle or not haystack:
        return 0.0
    if needle in haystack:
        return 1.0
    if len(needle) >= len(haystack):
        return SequenceMatcher(None, needle, haystack, autojunk=False).ratio()
    step = max(1, len(needle) // 6)
    best = 0.0
    for start in range(0, len(haystack) - len(needle) + 1, step):
        ratio = SequenceMatcher(
            None, needle, haystack[start : start + len(needle)], autojunk=False
        ).ratio()
        if ratio > best:
            best = ratio
            if best >= 0.999:
                break
    return best


def _ground_quote(
    quote: str,
    *,
    preferred_chunk_id: str,
    candidate_chunks: Sequence[SourceChunk],
) -> tuple[str, SourceChunk, str] | None:
    """Find a citation-valid grounding for an LLM-produced quote.

    The returned quote is either the original model quote verified against a
    chunk, a trimmed fragment, or an exact substring that is already present in
    a chunk (never a synthesized quote). Returns ``None`` when the model quote
    cannot be grounded confidently.
    """
    ordered: list[SourceChunk] = []
    seen: set[str] = set()
    for chunk in candidate_chunks:
        if chunk.id == preferred_chunk_id:
            ordered.append(chunk)
            seen.add(chunk.id)
    for chunk in candidate_chunks:
        if chunk.id not in seen:
            ordered.append(chunk)

    stripped = quote.strip()
    for chunk in ordered:
        check = citation_guard.verify_quote(stripped, chunk.text_snippet)
        if check.matched:
            if chunk.id == preferred_chunk_id:
                return stripped, chunk, "direct"
            return stripped, chunk, "reassigned"

    cleaned = stripped.strip("`*_ ").strip()
    variants: list[str] = []
    if cleaned and cleaned != stripped:
        variants.append(cleaned)
    for part in re.split(r"(?:\.{3,}|\u2026|\n+)", cleaned):
        part = part.strip().strip("`*_ \"'\u201c\u201d\u2018\u2019").strip()
        if len(part) >= 12 and part not in variants:
            variants.append(part)
    for variant in variants:
        for chunk in ordered:
            check = citation_guard.verify_quote(variant, chunk.text_snippet)
            if check.matched:
                return variant, chunk, "trimmed"

    q_norm = citation_guard.normalize_text(cleaned or stripped)
    if not q_norm:
        return None
    q_tokens = _repair_tokens(cleaned or stripped)
    best: tuple[float, str, SourceChunk] | None = None
    for chunk in ordered:
        for sentence in _iter_sentences(chunk.text_snippet):
            if len(sentence) < 12:
                continue
            s_norm = citation_guard.normalize_text(sentence)
            if not s_norm:
                continue
            score = max(
                _best_window_ratio(q_norm, s_norm),
                _best_window_ratio(s_norm, q_norm),
            )
            s_tokens = _repair_tokens(sentence)
            overlap = (
                len(q_tokens & s_tokens) / len(q_tokens) if q_tokens else 0.0
            )
            if not (score >= 0.82 or (score >= 0.66 and overlap >= 0.34)):
                continue
            grounded = _cap_quote(sentence)
            if not grounded or not citation_guard.verify_quote(
                grounded, chunk.text_snippet
            ).matched:
                continue
            rank = score + overlap * 0.2
            if best is None or rank > best[0]:
                best = (rank, grounded, chunk)
    if best is not None:
        return best[1], best[2], "source_sentence"
    return None


def _repair_claim_citations(
    claims: Sequence[Claim],
    chunks_by_id: Mapping[str, SourceChunk],
) -> tuple[list[Claim], list[ValidationIssue]]:
    candidates = [
        chunk for chunk in chunks_by_id.values() if chunk.role == SourceRole.startup
    ]
    repaired: list[Claim] = []
    issues: list[ValidationIssue] = []
    for claim in claims:
        grounded = _ground_quote(
            claim.exact_quote,
            preferred_chunk_id=claim.source_chunk_id,
            candidate_chunks=candidates,
        )
        if grounded is None:
            repaired.append(claim)
            continue
        quote, chunk, method = grounded
        if chunk.id == claim.source_chunk_id and quote == claim.exact_quote.strip():
            repaired.append(claim)
            continue
        updated = claim.model_copy(
            update={"source_chunk_id": chunk.id, "exact_quote": quote}
        )
        repaired.append(updated)
        issues.append(
            ValidationIssue(
                code="llm_citation_repaired",
                message=(
                    f"LLM claim '{claim.id}' quote was re-grounded to chunk "
                    f"'{chunk.id}' ({method})."
                ),
                severity=ValidationSeverity.warning,
                entity_type="claim",
                entity_id=claim.id,
                field="exact_quote",
                details={
                    "method": method,
                    "original_source_chunk_id": claim.source_chunk_id,
                    "source_chunk_id": chunk.id,
                    "original_quote": claim.exact_quote,
                    "quote": quote,
                },
            )
        )
    return repaired, issues


def _repair_gap_citations(
    gaps: Sequence[CompetitorGap],
    chunks_by_id: Mapping[str, SourceChunk],
) -> tuple[list[CompetitorGap], list[ValidationIssue]]:
    candidates = [
        chunk for chunk in chunks_by_id.values() if chunk.role == SourceRole.competitor
    ]
    repaired: list[CompetitorGap] = []
    issues: list[ValidationIssue] = []
    for gap in gaps:
        grounded = _ground_quote(
            gap.competitor_quote,
            preferred_chunk_id=gap.source_chunk_id,
            candidate_chunks=candidates,
        )
        if grounded is None:
            repaired.append(gap)
            continue
        quote, chunk, method = grounded
        if (
            chunk.id == gap.source_chunk_id
            and quote == gap.competitor_quote.strip()
        ):
            repaired.append(gap)
            continue
        updated = gap.model_copy(
            update={"source_chunk_id": chunk.id, "competitor_quote": quote}
        )
        repaired.append(updated)
        issues.append(
            ValidationIssue(
                code="llm_citation_repaired",
                message=(
                    f"LLM competitor gap '{gap.id}' quote was re-grounded to "
                    f"chunk '{chunk.id}' ({method})."
                ),
                severity=ValidationSeverity.warning,
                entity_type="competitor_gap",
                entity_id=gap.id,
                field="competitor_quote",
                details={
                    "method": method,
                    "original_source_chunk_id": gap.source_chunk_id,
                    "source_chunk_id": chunk.id,
                    "original_quote": gap.competitor_quote,
                    "quote": quote,
                },
            )
        )
    return repaired, issues


def _chunks_by_id(chunks: Sequence[SourceChunk]) -> dict[str, SourceChunk]:
    mapping: dict[str, SourceChunk] = {}
    for chunk in chunks:
        mapping.setdefault(chunk.id, chunk)
    return mapping


def _fallback_issue(
    audit_id: str,
    *,
    requested_provider: str,
    reason: str,
) -> ValidationIssue:
    return ValidationIssue(
        code="llm_fallback_heuristic",
        message=(
            f"LLM provider '{requested_provider}' was unavailable or failed "
            f"({reason}); fell back to the offline deterministic heuristic "
            "extractor."
        ),
        severity=ValidationSeverity.warning,
        entity_type="audit",
        entity_id=audit_id,
        field="provider",
        details={"requested_provider": requested_provider, "reason": reason},
    )


def _heuristic_failure_issue(audit_id: str, error: str) -> ValidationIssue:
    return ValidationIssue(
        code="heuristic_extraction_failed",
        message=(
            "Deterministic heuristic extraction failed unexpectedly: " f"{error}"
        ),
        severity=ValidationSeverity.error,
        entity_type="audit",
        entity_id=audit_id,
        field="provider_used",
        details={"error": error},
    )


# ---------------------------------------------------------------------------
# Provider attempt orchestration
# ---------------------------------------------------------------------------


async def _attempt_extraction(
    audit_id: str,
    chunks: list[SourceChunk],
    chunks_by_id: Mapping[str, SourceChunk],
    provider: LLMProvider,
) -> _AttemptOutcome:
    try:
        raw = await _generate_raw_payload(provider, audit_id, chunks)
        claims, gaps, angles = _materialize_payload(audit_id, raw)
        claims, claim_repair_issues = _repair_claim_citations(claims, chunks_by_id)
        gaps, gap_repair_issues = _repair_gap_citations(gaps, chunks_by_id)
        valid_claims, claim_issues = citation_guard.filter_valid_claims(
            claims, chunks_by_id
        )
        valid_gaps, gap_issues = citation_guard.filter_valid_gaps(
            gaps, chunks_by_id
        )
        valid_claims, claim_role_issues = _filter_claims_by_role(
            valid_claims, chunks_by_id
        )
        valid_gaps, gap_role_issues = _filter_gaps_by_role(
            valid_gaps, chunks_by_id
        )
        valid_gaps, reconcile_issues = _reconcile_gap_claims(
            valid_gaps, valid_claims
        )
    except Exception as exc:
        return _AttemptOutcome(error=_short_error(exc))

    issues = [
        *claim_repair_issues,
        *gap_repair_issues,
        *claim_issues,
        *gap_issues,
        *claim_role_issues,
        *gap_role_issues,
        *reconcile_issues,
    ]
    # Remote output must provide usable evidence; otherwise the caller falls
    # back to the deterministic heuristic extractor.
    if not isinstance(provider, DeterministicHeuristicProvider):
        if _has_role_text(chunks, SourceRole.startup) and not valid_claims:
            return _AttemptOutcome(
                error="No citation-valid startup claims were extracted."
            )
        if (
            valid_claims
            and _has_role_text(chunks, SourceRole.competitor)
            and not valid_gaps
        ):
            return _AttemptOutcome(
                error="No citation-valid competitor gaps were extracted."
            )
    return _AttemptOutcome(
        claims=valid_claims,
        gaps=valid_gaps,
        angles=angles,
        issues=issues,
    )


async def extract_audit(
    audit_id: str,
    chunks: list[SourceChunk],
    *,
    settings: Settings | None = None,
    provider: str | LLMProviderName | None = None,
) -> ExtractionResult:
    """Extract claims, competitor gaps, and positioning angles for an audit.

    Resolves ``provider`` via ``get_provider`` (explicit argument, then
    ``demo`` when ``settings.demo_mode`` is true, then
    ``settings.llm_provider``). A remote provider failure, invalid JSON,
    schema violation, or citation-unusable result triggers one deterministic
    heuristic retry and records ``llm_fallback_heuristic``; the offline path is
    also used directly for ``heuristic`` / ``demo`` providers. Every returned
    claim and gap has passed ``citation_guard`` verification, gaps reference a
    surviving claim ID, angles list every other generated angle ID in
    ``conflicts_with``, and ``bias_disclosures`` is computed from the final
    evidence.
    """
    resolved_settings = settings or get_settings()
    chunk_list = list(chunks)
    chunks_by_id = _chunks_by_id(chunk_list)
    provider_obj = get_provider(resolved_settings, provider)
    issues: list[ValidationIssue] = []
    if (
        isinstance(provider_obj, DeterministicHeuristicProvider)
        and provider_obj.fallback_reason
    ):
        issues.append(
            _fallback_issue(
                audit_id,
                requested_provider=provider_obj.fallback_from or provider_obj.name,
                reason=provider_obj.fallback_reason,
            )
        )
    used_provider = provider_obj.name
    outcome = await _attempt_extraction(
        audit_id, chunk_list, chunks_by_id, provider_obj
    )
    if outcome.error is not None:
        if isinstance(provider_obj, DeterministicHeuristicProvider):
            issues.append(_heuristic_failure_issue(audit_id, outcome.error))
            return ExtractionResult(
                claims=[],
                competitor_gaps=[],
                positioning_angles=[],
                validation_issues=issues,
                bias_disclosures=bias.detect_bias_disclosures(chunk_list, [], []),
                provider_used=used_provider,
            )
        logger.warning(
            "Provider %s extraction failed for audit %s (%s); falling back to "
            "the deterministic heuristic extractor.",
            provider_obj.name,
            audit_id,
            outcome.error,
        )
        issues.append(
            _fallback_issue(
                audit_id,
                requested_provider=provider_obj.name,
                reason=outcome.error,
            )
        )
        fallback_provider = DeterministicHeuristicProvider()
        used_provider = fallback_provider.name
        outcome = await _attempt_extraction(
            audit_id, chunk_list, chunks_by_id, fallback_provider
        )
        if outcome.error is not None:
            issues.append(_heuristic_failure_issue(audit_id, outcome.error))
            return ExtractionResult(
                claims=[],
                competitor_gaps=[],
                positioning_angles=[],
                validation_issues=issues,
                bias_disclosures=bias.detect_bias_disclosures(chunk_list, [], []),
                provider_used=used_provider,
            )
    validation_issues = [*issues, *outcome.issues]
    bias_disclosures = bias.detect_bias_disclosures(
        chunk_list, outcome.claims, outcome.gaps
    )
    return ExtractionResult(
        claims=outcome.claims,
        competitor_gaps=outcome.gaps,
        positioning_angles=outcome.angles,
        validation_issues=validation_issues,
        bias_disclosures=bias_disclosures,
        provider_used=used_provider,
    )


__all__ = [
    "EXTRACTION_SCHEMA_HINT",
    "EXTRACTION_SYSTEM_PROMPT",
    "ExtractionResult",
    "MAX_QUOTE_LENGTH",
    "RawClaim",
    "RawCompetitorGap",
    "RawExtraction",
    "RawPositioningAngle",
    "build_user_prompt",
    "chunks_from_context",
    "extract_audit",
    "heuristic_extract_payload",
]
