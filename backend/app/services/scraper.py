"""Stage 1 ingestion: fetch, clean, and chunk sources for analysis.

Public API:
- ``scrape_source`` fetches (or accepts raw) one source and returns a
  ``ScrapeResult``.
- ``ingest_sources`` runs ingestion across every source for an audit,
  renumbering chunk IDs globally so each chunk ID in the audit is unique.
- ``chunk_text`` splits cleaned text into overlapping ``SourceChunk`` records
  without altering their interior text, so Stage 2's citation guard can verify
  verbatim quotes as substrings of ``SourceChunk.text_snippet``.
"""
from __future__ import annotations

import asyncio
import html
import logging
import os
import re
from typing import Any

import httpx
from pydantic import Field

from ..config import Settings, get_settings
from ..schemas import (
    PageType,
    SourceChunk,
    SourceInput,
    SourceRole,
    StrictModel,
    ValidationIssue,
    ValidationSeverity,
)

logger = logging.getLogger(__name__)

_BROWSER_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
_DEFAULT_CHROME_PATH = "/usr/sbin/google-chrome-stable"

# Primary extraction shorter than this triggers the headless Playwright fallback.
_MIN_EXTRACTED_CHARS = 200
# Fragments shorter than this are not worth an LLM extraction pass.
_MIN_CHUNK_CHARS = 20

_BOILERPLATE_TAGS = (
    "script",
    "style",
    "nav",
    "header",
    "footer",
    "noscript",
    "iframe",
    "svg",
    "form",
)
_BOILERPLATE_MARKERS = ("cookie", "consent", "banner", "nav", "footer", "header")
_BLOCK_TAGS = frozenset(
    {
        "address", "article", "aside", "blockquote", "br", "dd", "div",
        "dl", "dt", "figcaption", "figure", "h1", "h2", "h3", "h4", "h5",
        "h6", "hr", "li", "main", "ol", "p", "pre", "section", "table",
        "tbody", "td", "tfoot", "th", "thead", "tr", "ul",
    }
)
_SENTENCE_END_RE = re.compile(r"[.!?](?=\s)")
_HTML_HINT_RE = re.compile(
    r"<\s*/?\s*(?:!doctype\s+html|html|head|body|div|p|span|a|ul|ol|li|h[1-6]|"
    r"section|article|main|header|footer|nav|script|style|table|tr|td|th|br|hr|"
    r"meta|link|form|iframe|svg|noscript|title|strong|em|b|i|blockquote|code|pre|"
    r"img|figure|figcaption|button|label|input|select|textarea)\b",
    re.IGNORECASE,
)
_LINE_WHITESPACE_RE = re.compile(r"[ \t\f\v]+")
_BLANK_LINES_RE = re.compile(r"\n{3,}")
_TAG_STRIP_RE = re.compile(r"<[^>]+>")

try:  # lxml is a declared backend dependency; keep a degraded fallback path.
    from lxml import html as lxml_html
except ImportError:  # pragma: no cover - exercised only without lxml
    lxml_html = None  # type: ignore[assignment]


class ScrapeResult(StrictModel):
    """Result of scraping one source: chunks plus any ingestion issues."""

    chunks: list[SourceChunk] = Field(default_factory=list)
    issues: list[ValidationIssue] = Field(default_factory=list)
    used_fallback: bool = False
    fetch_method: str | None = None


class IngestionResult(StrictModel):
    """Aggregate result of ingesting every source in one audit."""

    chunks: list[SourceChunk] = Field(default_factory=list)
    issues: list[ValidationIssue] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Cleaning and extraction
# ---------------------------------------------------------------------------


def _normalize_whitespace(text: str) -> str:
    """Collapse noisy whitespace while keeping paragraph/line boundaries."""
    if not text:
        return ""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u00a0", " ").replace("\u200b", "").replace("\ufeff", "")
    lines = [
        _LINE_WHITESPACE_RE.sub(" ", line).strip() for line in text.split("\n")
    ]
    joined = "\n".join(lines)
    joined = _BLANK_LINES_RE.sub("\n\n", joined)
    return joined.strip()


def _extract_with_lxml(raw_html: str) -> str:
    """Extract readable text from HTML with boilerplate stripped."""
    if not raw_html or not raw_html.strip():
        return ""
    if lxml_html is None:
        stripped = _TAG_STRIP_RE.sub(" ", raw_html)
        return _normalize_whitespace(html.unescape(stripped))
    try:
        document = lxml_html.document_fromstring(raw_html)
    except Exception:
        stripped = _TAG_STRIP_RE.sub(" ", raw_html)
        return _normalize_whitespace(html.unescape(stripped))

    for tag in _BOILERPLATE_TAGS:
        for element in list(document.xpath(f"//{tag}")):
            if (
                element.getparent() is not None
                and element.getroottree().getroot() is document
            ):
                element.drop_tree()

    for element in list(document.iter()):
        if element is document or element.getparent() is None:
            continue
        if element.getroottree().getroot() is not document:
            continue
        marker = f"{element.get('class') or ''} {element.get('id') or ''}".lower()
        if marker.strip() and any(
            token in marker for token in _BOILERPLATE_MARKERS
        ):
            element.drop_tree()

    root = document.body if document.body is not None else document
    parts: list[str] = []

    def _walk(element: Any) -> None:
        tag = element.tag if isinstance(element.tag, str) else ""
        tag = tag.lower()
        is_block = tag in _BLOCK_TAGS
        if is_block:
            parts.append("\n")
        if element.text:
            parts.append(element.text)
        for child in element:
            _walk(child)
            if child.tail:
                parts.append(child.tail)
            else:
                # Keep adjacent inline nodes (e.g. <span>Foo</span><span>Bar</span>)
                # from concatenating into "FooBar".
                parts.append(" ")
        if is_block:
            parts.append("\n")

    try:
        _walk(root)
    except Exception:  # pragma: no cover - defensive against malformed trees
        return ""
    return _normalize_whitespace(html.unescape("".join(parts)))


def _extract_with_trafilatura(raw_html: str) -> str | None:
    """Run trafilatura if installed; return None when it cannot be used."""
    try:
        import trafilatura  # type: ignore[import-not-found]
    except Exception:
        return None
    try:
        extracted = trafilatura.extract(
            raw_html,
            include_comments=False,
            include_tables=True,
            favor_recall=True,
        )
    except Exception:
        logger.warning(
            "trafilatura extraction failed; falling back to lxml.", exc_info=True
        )
        return ""
    if not extracted:
        return ""
    return _normalize_whitespace(html.unescape(extracted))


def _extract_primary(raw_html: str) -> tuple[str, str | None]:
    """Extract readable text with trafilatura first, then lxml."""
    trafilatura_text = _extract_with_trafilatura(raw_html)
    if trafilatura_text:
        return trafilatura_text, "trafilatura"
    lxml_text = _extract_with_lxml(raw_html)
    if lxml_text:
        return lxml_text, "lxml"
    return "", None


def _clean_raw_text(raw_text: str) -> str:
    """Clean user-pasted text, parsing it as HTML only when tags are present."""
    if not raw_text:
        return ""
    if _HTML_HINT_RE.search(raw_text):
        return _extract_with_lxml(raw_text)
    return _normalize_whitespace(html.unescape(raw_text))


# ---------------------------------------------------------------------------
# Chunking
# ---------------------------------------------------------------------------


def _choose_chunk_end(text: str, start: int, max_chars: int) -> int:
    """Pick the best end offset within ``start + max_chars``."""
    text_len = len(text)
    hard_limit = min(text_len, start + max_chars)
    if hard_limit >= text_len:
        return text_len
    window = text[start:hard_limit]
    minimum = max(_MIN_CHUNK_CHARS, max_chars // 4)

    paragraph_index = window.rfind("\n\n")
    if paragraph_index >= minimum:
        return start + paragraph_index

    line_index = window.rfind("\n")
    if line_index >= minimum:
        return start + line_index

    sentence_end = -1
    for match in _SENTENCE_END_RE.finditer(window):
        sentence_end = match.end()
    if sentence_end >= minimum:
        return start + sentence_end

    word_index = max(window.rfind(" "), window.rfind("\n"), window.rfind("\t"))
    if word_index > 0:
        return start + word_index

    return hard_limit


def _iter_chunk_spans(
    text: str, max_chars: int, overlap_chars: int
) -> list[tuple[int, int]]:
    """Return contiguous ``(start, end)`` spans covering ``text``."""
    length = len(text)
    if length == 0:
        return []
    overlap = max(0, min(overlap_chars, max_chars // 2))
    spans: list[tuple[int, int]] = []
    start = 0
    while start < length:
        end = _choose_chunk_end(text, start, max_chars)
        if end <= start:
            end = min(length, start + max_chars)
        spans.append((start, end))
        if end >= length:
            break

        next_start = end - overlap
        if next_start <= start:
            next_start = end
        elif (
            0 < next_start < length
            and not text[next_start].isspace()
            and not text[next_start - 1].isspace()
        ):
            # Do not begin an overlapping chunk mid-word.
            word_start = next_start
            while word_start > 0 and not text[word_start - 1].isspace():
                word_start -= 1
            next_start = word_start if word_start > start else end
        while next_start < end and text[next_start].isspace():
            next_start += 1
        if next_start <= start:
            next_start = end
        start = next_start
    return spans


def chunk_text(
    text: str,
    *,
    audit_id: str,
    role: SourceRole,
    source_url: str | None,
    page_type: PageType,
    max_chars: int = 1200,
    overlap_chars: int = 120,
) -> list[SourceChunk]:
    """Split text into overlapping chunks at paragraph/sentence boundaries.

    Each ``text_snippet`` is an exact substring of ``text`` (only outer
    boundary whitespace is stripped), so verbatim quotes from a chunk remain
    verifiable by the citation guard.
    """
    if max_chars <= 0:
        raise ValueError("max_chars must be positive.")
    if overlap_chars < 0:
        raise ValueError("overlap_chars must be non-negative.")
    if not text or not text.strip():
        return []

    snippets: list[str] = []
    for start, end in _iter_chunk_spans(text, max_chars, overlap_chars):
        snippet = text[start:end].strip()
        if len(snippet) >= _MIN_CHUNK_CHARS:
            snippets.append(snippet)

    chunks: list[SourceChunk] = []
    for index, snippet in enumerate(snippets, start=1):
        chunks.append(
            SourceChunk(
                id=f"{audit_id}-chunk-{index:03d}",
                audit_id=audit_id,
                role=role,
                source_url=(source_url or "").strip() or None,
                page_type=page_type,
                text_snippet=snippet,
            )
        )
    return chunks


# ---------------------------------------------------------------------------
# Fetching
# ---------------------------------------------------------------------------


def _short_error(exc: Exception) -> str:
    text = str(exc).strip() or exc.__class__.__name__
    return text[:300]


def _source_label(source: SourceInput) -> str:
    return (
        (source.name or "").strip()
        or (source.source_url or "").strip()
        or source.role.value
    )


def _make_issue(
    code: str,
    message: str,
    *,
    severity: ValidationSeverity = ValidationSeverity.warning,
    entity_type: str = "source",
    entity_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> ValidationIssue:
    return ValidationIssue(
        code=code,
        message=message,
        severity=severity,
        entity_type=entity_type,
        entity_id=entity_id,
        details=details or {},
    )


async def _fetch_html(url: str, timeout_seconds: float) -> str:
    headers = {
        "User-Agent": _BROWSER_USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    timeout = httpx.Timeout(timeout_seconds)
    async with httpx.AsyncClient(
        follow_redirects=True, timeout=timeout, headers=headers
    ) as client:
        response = await client.get(url)
        response.raise_for_status()
        return response.text


def _playwright_available() -> bool:
    try:
        import playwright.async_api  # type: ignore[import-not-found]  # noqa: F401
    except Exception:
        return False
    return True


def _resolve_chrome_executable() -> str | None:
    env_path = (os.getenv("CHROME_PATH") or "").strip()
    if env_path:
        return env_path
    if os.path.exists(_DEFAULT_CHROME_PATH):
        return _DEFAULT_CHROME_PATH
    return None


async def _fetch_html_with_playwright(url: str, timeout_seconds: float) -> str:
    from playwright.async_api import async_playwright  # type: ignore[import-not-found]

    launch_kwargs: dict[str, Any] = {
        "headless": True,
        "args": ["--no-sandbox"],
    }
    executable_path = _resolve_chrome_executable()
    if executable_path:
        launch_kwargs["executable_path"] = executable_path

    timeout_ms = max(1000, int(timeout_seconds * 1000))
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(**launch_kwargs)
        try:
            page = await browser.new_page(user_agent=_BROWSER_USER_AGENT)
            await page.goto(url, wait_until="networkidle", timeout=timeout_ms)
            return await page.content()
        finally:
            await browser.close()


# ---------------------------------------------------------------------------
# Public scrape / ingest entry points
# ---------------------------------------------------------------------------


async def _scrape_raw_text(source: SourceInput, audit_id: str) -> ScrapeResult:
    cleaned = await asyncio.to_thread(_clean_raw_text, source.raw_text or "")
    issues: list[ValidationIssue] = []
    label = _source_label(source)
    if not cleaned:
        issues.append(
            _make_issue(
                "empty_content",
                f"Raw text source {label!r} contained no usable content.",
                severity=ValidationSeverity.error,
                entity_id=label,
                details={"name": source.name, "role": source.role.value},
            )
        )
        return ScrapeResult(
            chunks=[], issues=issues, used_fallback=False, fetch_method="raw_text"
        )

    chunks = await asyncio.to_thread(
        chunk_text,
        cleaned,
        audit_id=audit_id,
        role=source.role,
        source_url=None,
        page_type=source.page_type,
    )
    if not chunks:
        issues.append(
            _make_issue(
                "empty_content",
                f"Raw text source {label!r} was too short to produce any chunks.",
                severity=ValidationSeverity.error,
                entity_id=label,
                details={
                    "name": source.name,
                    "role": source.role.value,
                    "cleaned_chars": len(cleaned),
                },
            )
        )
    return ScrapeResult(
        chunks=chunks, issues=issues, used_fallback=False, fetch_method="raw_text"
    )


async def _scrape_url(
    source: SourceInput, audit_id: str, settings: Settings
) -> ScrapeResult:
    url = (source.source_url or "").strip()
    label = _source_label(source)
    timeout_seconds = float(settings.scrape_timeout_seconds)
    issues: list[ValidationIssue] = []
    used_fallback = False
    fetch_method: str | None = None

    try:
        raw_html = await _fetch_html(url, timeout_seconds)
    except Exception as exc:
        issues.append(
            _make_issue(
                "scrape_failed",
                f"Failed to fetch {url}: {_short_error(exc)}",
                severity=ValidationSeverity.error,
                entity_id=label,
                details={
                    "url": url,
                    "error_type": exc.__class__.__name__,
                    "error": _short_error(exc),
                },
            )
        )
        return ScrapeResult(
            chunks=[], issues=issues, used_fallback=False, fetch_method=None
        )

    text, method = await asyncio.to_thread(_extract_primary, raw_html)
    fetch_method = method

    if len(text) < _MIN_EXTRACTED_CHARS:
        if not _playwright_available():
            issues.append(
                _make_issue(
                    "playwright_unavailable",
                    "Extracted content was empty or shorter than 200 characters "
                    "and Playwright is not available for the headless fallback.",
                    severity=ValidationSeverity.warning,
                    entity_id=label,
                    details={
                        "url": url,
                        "extracted_chars": len(text),
                        "primary_method": method,
                    },
                )
            )
        else:
            try:
                rendered_html = await _fetch_html_with_playwright(
                    url, timeout_seconds
                )
            except Exception as exc:
                logger.warning(
                    "Playwright fallback failed for %s: %s", url, _short_error(exc)
                )
                issues.append(
                    _make_issue(
                        "scrape_failed",
                        f"Playwright fallback failed for {url}: {_short_error(exc)}",
                        severity=ValidationSeverity.warning,
                        entity_id=label,
                        details={
                            "url": url,
                            "stage": "playwright_fallback",
                            "error_type": exc.__class__.__name__,
                            "error": _short_error(exc),
                        },
                    )
                )
            else:
                fallback_text, fallback_method = await asyncio.to_thread(
                    _extract_primary, rendered_html
                )
                if fallback_text and len(fallback_text) >= len(text):
                    used_fallback = True
                    text = fallback_text
                    fetch_method = (
                        f"playwright+{fallback_method}"
                        if fallback_method
                        else "playwright"
                    )
                    issues.append(
                        _make_issue(
                            "playwright_fallback_used",
                            "Primary extraction returned little or no content; "
                            "headless Playwright fallback supplied the text.",
                            severity=ValidationSeverity.info,
                            entity_id=label,
                            details={
                                "url": url,
                                "primary_method": method,
                                "fallback_method": fallback_method,
                                "fallback_chars": len(fallback_text),
                            },
                        )
                    )

    if not text:
        issues.append(
            _make_issue(
                "empty_content",
                f"No readable text could be extracted from {url}.",
                severity=ValidationSeverity.error,
                entity_id=label,
                details={"url": url, "fetch_method": fetch_method},
            )
        )
        return ScrapeResult(
            chunks=[],
            issues=issues,
            used_fallback=used_fallback,
            fetch_method=fetch_method,
        )

    chunks = await asyncio.to_thread(
        chunk_text,
        text,
        audit_id=audit_id,
        role=source.role,
        source_url=url,
        page_type=source.page_type,
    )
    if not chunks:
        issues.append(
            _make_issue(
                "empty_content",
                f"Extracted text from {url} was too short to produce any chunks.",
                severity=ValidationSeverity.error,
                entity_id=label,
                details={
                    "url": url,
                    "extracted_chars": len(text),
                    "fetch_method": fetch_method,
                },
            )
        )
    return ScrapeResult(
        chunks=chunks,
        issues=issues,
        used_fallback=used_fallback,
        fetch_method=fetch_method,
    )


async def scrape_source(
    source: SourceInput,
    audit_id: str,
    settings: Settings | None = None,
) -> ScrapeResult:
    """Scrape one source into cleaned, chunked ``SourceChunk`` records.

    Raw-text sources skip the network entirely. URL sources fetch with httpx,
    extract readable text with trafilatura (or lxml), and fall back to headless
    Playwright when the primary extraction yields fewer than 200 characters.
    Failures are reported as ``ValidationIssue`` records, never raised.
    """
    if source.is_raw_text:
        return await _scrape_raw_text(source, audit_id)
    resolved_settings = settings or get_settings()
    return await _scrape_url(source, audit_id, resolved_settings)


async def ingest_sources(
    audit_id: str,
    sources: list[SourceInput],
    settings: Settings | None = None,
) -> IngestionResult:
    """Ingest every source in order and renumber chunk IDs globally.

    A failure on one source never aborts ingestion: it becomes a
    ``ValidationIssue`` and the remaining sources are still processed.
    """
    resolved_settings = settings or get_settings()
    all_chunks: list[SourceChunk] = []
    all_issues: list[ValidationIssue] = []

    for index, source in enumerate(sources):
        label = _source_label(source)
        try:
            result = await scrape_source(source, audit_id, resolved_settings)
        except Exception as exc:  # defensive: one bad source never aborts ingestion
            logger.exception("Unexpected ingestion failure for source %s", label)
            all_issues.append(
                _make_issue(
                    "scrape_failed",
                    f"Unexpected error while ingesting source {label}: "
                    f"{_short_error(exc)}",
                    severity=ValidationSeverity.error,
                    entity_id=label,
                    details={
                        "source_index": index,
                        "error_type": exc.__class__.__name__,
                        "error": _short_error(exc),
                    },
                )
            )
            continue

        all_chunks.extend(result.chunks)
        for issue in result.issues:
            all_issues.append(
                issue.model_copy(
                    update={"details": {**issue.details, "source_index": index}}
                )
            )

    renumbered: list[SourceChunk] = []
    for chunk_index, chunk in enumerate(all_chunks, start=1):
        renumbered.append(
            chunk.model_copy(
                update={
                    "id": f"{audit_id}-chunk-{chunk_index:03d}",
                    "audit_id": audit_id,
                }
            )
        )

    return IngestionResult(chunks=renumbered, issues=all_issues)
