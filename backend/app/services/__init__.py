"""Service-layer modules for Redline GTM (ingestion, analysis, gates, synthesis)."""

from .scraper import (
    IngestionResult,
    ScrapeResult,
    chunk_text,
    ingest_sources,
    scrape_source,
)

__all__ = [
    "IngestionResult",
    "ScrapeResult",
    "chunk_text",
    "ingest_sources",
    "scrape_source",
]
