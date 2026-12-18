import { createElement, type ReactNode } from "react";
import type {
  Audit,
  AuditStage,
  Claim,
  CompetitorGap,
  GapType,
  PageType,
  ProofLevel,
  SourceChunk,
  SourceRole,
} from "./types";

export function cn(
  ...values: Array<string | false | null | undefined>
): string {
  return values.filter(Boolean).join(" ");
}

// ---------------------------------------------------------------------------
// Stage / enum labels
// ---------------------------------------------------------------------------

export const STAGE_LABELS: Record<AuditStage, string> = {
  input: "Input",
  gate1: "Gate 1",
  gate2: "Gate 2",
  final: "Final",
};

export const ROLE_LABELS: Record<SourceRole, string> = {
  startup: "Startup",
  competitor: "Competitor",
  voc: "Voice of customer",
};

export const GAP_TYPE_LABELS: Record<GapType, string> = {
  commodity_noise: "Commodity noise",
  credibility_gap: "Credibility gap",
  undercut: "Undercut",
  advantage: "Competitor advantage",
};

export const PAGE_TYPE_LABELS: Record<PageType, string> = {
  landing: "Landing page",
  pricing: "Pricing page",
  docs: "Docs",
  reviews: "Reviews",
  other: "Page",
};

export const PROOF_LEVEL_LABELS: Record<ProofLevel, string> = {
  Proven: "Proven",
  Vague: "Vague",
  Unbacked: "Unbacked",
};

export function gapTypeLabel(value: GapType | string): string {
  return GAP_TYPE_LABELS[value as GapType] ?? humanize(String(value));
}

export function humanize(value: string): string {
  const spaced = value.replace(/[_-]+/g, " ").trim();
  if (!spaced) return value;
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

// ---------------------------------------------------------------------------
// Quoting / highlighting
// ---------------------------------------------------------------------------

interface TextRange {
  start: number;
  end: number;
}

/**
 * Safely highlight every occurrence of `quotes` inside `text` using plain
 * React text nodes and `<mark>` elements (never raw HTML). Ranges are merged
 * so overlapping quotes render as one continuous highlight.
 */
export function highlightQuotes(
  text: string,
  quotes: readonly (string | null | undefined)[],
  highlightClassName = "quote-highlight",
): ReactNode[] {
  const source = text ?? "";
  if (!source) return [""];

  const needles = Array.from(
    new Set(
      quotes
        .map((quote) => (quote ?? "").trim())
        .filter((quote) => quote.length >= 2),
    ),
  );
  if (needles.length === 0) return [source];

  const haystack = source.toLowerCase();
  const ranges: TextRange[] = [];

  for (const needle of needles) {
    const lowerNeedle = needle.toLowerCase();
    let cursor = 0;
    while (cursor <= haystack.length) {
      const index = haystack.indexOf(lowerNeedle, cursor);
      if (index === -1) break;
      ranges.push({ start: index, end: index + lowerNeedle.length });
      cursor = index + Math.max(lowerNeedle.length, 1);
    }
  }

  if (ranges.length === 0) return [source];

  ranges.sort((a, b) => a.start - b.start || b.end - a.end);
  const merged: TextRange[] = [];
  for (const range of ranges) {
    const last = merged[merged.length - 1];
    if (last && range.start <= last.end) {
      last.end = Math.max(last.end, range.end);
    } else {
      merged.push({ ...range });
    }
  }

  const nodes: ReactNode[] = [];
  let cursor = 0;
  merged.forEach((range, index) => {
    if (range.start > cursor) {
      nodes.push(source.slice(cursor, range.start));
    }
    nodes.push(
      createElement(
        "mark",
        {
          key: `quote-${index}-${range.start}`,
          className: highlightClassName,
        },
        source.slice(range.start, range.end),
      ),
    );
    cursor = range.end;
  });
  if (cursor < source.length) {
    nodes.push(source.slice(cursor));
  }
  return nodes;
}

// ---------------------------------------------------------------------------
// Formatting helpers
// ---------------------------------------------------------------------------

export function formatScore(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return Number.isInteger(value) ? String(value) : value.toFixed(1);
}

export function formatPercent(ratio: number | null | undefined): string {
  if (ratio === null || ratio === undefined || Number.isNaN(ratio)) return "—";
  const clamped = Math.min(1, Math.max(0, ratio));
  return `${Math.round(clamped * 100)}%`;
}

export function formatNumber(
  value: number | null | undefined,
  maximumFractionDigits = 2,
): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return new Intl.NumberFormat("en-US", {
    maximumFractionDigits,
  }).format(value);
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
  }).format(date);
}

export function formatTimestamp(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
    second: "2-digit",
  }).format(date);
}

export function clampPercent(value: number | null | undefined): number {
  if (value === null || value === undefined || Number.isNaN(value)) return 0;
  return Math.min(100, Math.max(0, value));
}

export function clampRatio(value: number | null | undefined): number {
  if (value === null || value === undefined || Number.isNaN(value)) return 0;
  return Math.min(1, Math.max(0, value));
}

export function differentiationDescriptor(score: number | null): string {
  if (score === null) return "—";
  if (score >= 70) return "High";
  if (score >= 45) return "Medium";
  if (score >= 25) return "Low";
  return "Very low";
}

export function proofDescriptor(ratio: number | null): string {
  if (ratio === null) return "—";
  if (ratio >= 0.75) return "Strong";
  if (ratio >= 0.5) return "Partial";
  if (ratio > 0) return "Low";
  return "None";
}

export function shortId(id: string, length = 8): string {
  if (id.length <= length) return id;
  return id.slice(0, length);
}

export function hostnameFromUrl(url: string | null | undefined): string {
  if (!url) return "";
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

// ---------------------------------------------------------------------------
// Audit lookups
// ---------------------------------------------------------------------------

export function findClaimById(
  audit: Audit,
  claimId: string,
): Claim | undefined {
  return audit.claims.find((claim) => claim.id === claimId);
}

export function findGapById(
  audit: Audit,
  gapId: string,
): CompetitorGap | undefined {
  return audit.competitor_gaps.find((gap) => gap.id === gapId);
}

/**
 * Infer a display name for competitor chunks. Chunks only store role/url, so
 * we borrow the competitor name from any gap that cites the chunk, or from a
 * matching submitted competitor source URL.
 */
export function chunkCompetitorName(
  audit: Audit,
  chunk: SourceChunk,
): string | null {
  if (chunk.role !== "competitor") return null;
  const gap = audit.competitor_gaps.find(
    (candidate) => candidate.source_chunk_id === chunk.id && candidate.competitor_name,
  );
  if (gap) return gap.competitor_name;
  if (chunk.source_url) {
    const source = audit.sources.find(
      (candidate) =>
        candidate.role === "competitor" &&
        candidate.source_url &&
        candidate.source_url === chunk.source_url,
    );
    if (source?.name) return source.name;
    return hostnameFromUrl(chunk.source_url) || null;
  }
  return null;
}

export interface FindingInfo {
  kind: "Claim" | "Gap" | "Angle" | "Reference";
  title: string;
  detail: string;
}

/** Resolve a `tied_findings` ID to human-readable evidence. */
export function resolveFinding(audit: Audit, id: string): FindingInfo {
  const claim = findClaimById(audit, id);
  if (claim) {
    return {
      kind: "Claim",
      title: `${claim.proof_level} ${humanize(claim.category)} claim`,
      detail: claim.text,
    };
  }
  const gap = findGapById(audit, id);
  if (gap) {
    return {
      kind: "Gap",
      title: `${gap.competitor_name} · ${gapTypeLabel(gap.gap_type)}`,
      detail: gap.competitor_quote,
    };
  }
  const angle = audit.positioning_angles.find((item) => item.id === id);
  if (angle) {
    return {
      kind: "Angle",
      title: "Positioning angle",
      detail: angle.name,
    };
  }
  return {
    kind: "Reference",
    title: "Referenced finding",
    detail: id,
  };
}

// ---------------------------------------------------------------------------
// Browser download helpers
// ---------------------------------------------------------------------------

export function downloadBlob(filename: string, blob: Blob): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.style.display = "none";
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function base64ToBlob(base64: string, mimeType: string): Blob {
  const binary = window.atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index += 1) {
    bytes[index] = binary.charCodeAt(index);
  }
  return new Blob([bytes.buffer as ArrayBuffer], { type: mimeType });
}

// ---------------------------------------------------------------------------
// Form helpers
// ---------------------------------------------------------------------------

export function normalizeUrl(value: string): string {
  const trimmed = value.trim();
  if (!trimmed) return trimmed;
  if (/^[a-z][a-z0-9+.-]*:\/\//i.test(trimmed)) return trimmed;
  return `https://${trimmed}`;
}
