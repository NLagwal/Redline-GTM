"use client";

import { useState } from "react";
import type {
  Audit,
  Claim,
  CompetitorGap,
  GapTriageUpdateRequest,
  Severity,
  TriageStatus,
  Weight,
} from "@/lib/types";
import { cn, gapTypeLabel } from "@/lib/utils";
import { Badge, Button, Spinner, type BadgeTone } from "./ui";

const WEIGHTS: Weight[] = ["High", "Medium", "Low"];

const SEVERITY_TONES: Record<Severity, BadgeTone> = {
  High: "red-on-ink",
  Medium: "amber-on-ink",
  Low: "on-ink",
};

const STATUS_LABELS: Record<TriageStatus, string> = {
  pending: "Pending",
  keep: "Kept",
  reject: "Rejected",
};

const STATUS_TONES: Record<TriageStatus, BadgeTone> = {
  pending: "amber-on-ink",
  keep: "green-on-ink",
  reject: "red-on-ink",
};

const STATUS_EDGE: Record<TriageStatus, string> = {
  pending: "border-l-ochre-light",
  keep: "border-l-moss-light",
  reject: "border-l-redline-light",
};

function GapCard({
  index,
  gap,
  claim,
  busy,
  onPatch,
}: {
  index: number;
  gap: CompetitorGap;
  claim: Claim | undefined;
  busy: string | null;
  onPatch: (
    gapId: string,
    patch: GapTriageUpdateRequest,
  ) => Promise<boolean>;
}) {
  const [noteDraft, setNoteDraft] = useState(gap.founder_note ?? "");
  const anyBusy = busy !== null;
  const isThisGapBusy = busy === `gap:${gap.id}`;

  const storedNote = (gap.founder_note ?? "").trim();
  const trimmedDraft = noteDraft.trim();
  const noteDirty = trimmedDraft !== storedNote;
  const noteSaved = !noteDirty && storedNote.length > 0;

  async function saveNote() {
    if (anyBusy || !noteDirty) return;
    const ok = await onPatch(gap.id, {
      founder_note: trimmedDraft ? trimmedDraft : null,
    });
    if (ok) {
      setNoteDraft(trimmedDraft);
    }
  }

  return (
    <li
      className={cn(
        "rounded-sm border border-l-4 border-paper/15 bg-ink-800/60 p-4",
        STATUS_EDGE[gap.triage_status],
      )}
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-mono text-[11px] font-bold text-paper-400">
            {String(index + 1).padStart(2, "0")}
          </span>
          <h3 className="font-display text-xl leading-tight text-paper-50">
            {gap.competitor_name}
          </h3>
          <Badge tone="red-on-ink">{gapTypeLabel(gap.gap_type)}</Badge>
          <Badge tone={SEVERITY_TONES[gap.severity]}>
            {gap.severity}
          </Badge>
        </div>
        <Badge tone={STATUS_TONES[gap.triage_status]}>
          {STATUS_LABELS[gap.triage_status]}
        </Badge>
      </div>

      {claim ? (
        <p className="mt-2.5 text-xs leading-relaxed text-paper-300">
          <span className="font-mono uppercase tracking-[0.08em] text-paper-400">
            Claim
          </span>
          {" · "}
          <span className="text-paper-200">{claim.text}</span>{" "}
          <Badge tone="on-ink" className="align-middle">
            {claim.proof_level}
          </Badge>
        </p>
      ) : (
        <p className="mt-2.5 font-mono text-[10px] uppercase tracking-[0.08em] text-paper-400">
          Missing claim {gap.claim_id}
        </p>
      )}

      <blockquote className="mt-3 rounded-sm border border-paper/10 border-l-2 border-l-redline-bright bg-ink-950/70 px-3 py-2.5">
        <p className="text-sm leading-relaxed text-paper-100">
          “{gap.competitor_quote}”
        </p>
        <footer className="mt-1.5 font-mono text-[10px] uppercase tracking-[0.08em] text-paper-400">
          {gap.source_chunk_id}
        </footer>
      </blockquote>

      <div className="mt-4 flex flex-wrap items-center gap-2">
        <span className="font-mono text-[10px] uppercase tracking-[0.12em] text-paper-300">
          Verdict
        </span>
        <Button
          variant={gap.triage_status === "keep" ? "keep" : "on-ink"}
          size="sm"
          aria-pressed={gap.triage_status === "keep"}
          disabled={anyBusy}
          onClick={() => {
            if (gap.triage_status !== "keep") {
              void onPatch(gap.id, { triage_status: "keep" });
            }
          }}
        >
          <span aria-hidden="true">✓</span> Keep
        </Button>
        <Button
          variant={gap.triage_status === "reject" ? "reject" : "on-ink"}
          size="sm"
          aria-pressed={gap.triage_status === "reject"}
          disabled={anyBusy}
          onClick={() => {
            if (gap.triage_status !== "reject") {
              void onPatch(gap.id, { triage_status: "reject" });
            }
          }}
        >
          <span aria-hidden="true">✕</span> Reject
        </Button>
        {isThisGapBusy ? (
          <Spinner
            className="h-3.5 w-3.5 text-paper-100"
            label="Saving gap update"
          />
        ) : null}
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-2">
        <span className="font-mono text-[10px] uppercase tracking-[0.12em] text-paper-300">
          Weight
        </span>
        <div
          role="group"
          aria-label={`Evidence weight for ${gap.competitor_name} — ${gapTypeLabel(gap.gap_type)}`}
          className="inline-flex overflow-hidden rounded-sm border border-paper/25"
        >
          {WEIGHTS.map((weight) => {
            const active = gap.user_weight === weight;
            return (
              <button
                key={weight}
                type="button"
                aria-pressed={active}
                disabled={anyBusy}
                onClick={() => {
                  if (!active) {
                    void onPatch(gap.id, { user_weight: weight });
                  }
                }}
                className={cn(
                  "border-r border-paper/25 px-2.5 py-1 font-mono text-[11px] font-semibold uppercase tracking-[0.08em] transition-colors last:border-r-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-redline-light disabled:cursor-wait disabled:opacity-50",
                  active
                    ? "bg-paper-100 text-ink"
                    : "bg-transparent text-paper-100 hover:bg-paper/10",
                )}
              >
                {weight}
              </button>
            );
          })}
        </div>
        {gap.user_weight ? (
          <button
            type="button"
            disabled={anyBusy}
            onClick={() => {
              void onPatch(gap.id, { user_weight: null });
            }}
            className="rounded-sm px-1.5 py-0.5 font-mono text-[10px] uppercase tracking-[0.08em] text-paper-300 underline decoration-paper/30 underline-offset-2 hover:text-paper-50 disabled:cursor-wait disabled:opacity-50"
          >
            Clear
          </button>
        ) : (
          <span className="font-mono text-[10px] uppercase tracking-[0.08em] text-paper-400">
            Unset
          </span>
        )}
      </div>

      <div className="mt-3">
        <label
          htmlFor={`gap-note-${gap.id}`}
          className="mb-1.5 block font-mono text-[10px] uppercase tracking-[0.12em] text-paper-300"
        >
          Note
        </label>
        <textarea
          id={`gap-note-${gap.id}`}
          rows={2}
          value={noteDraft}
          disabled={anyBusy}
          onChange={(event) => setNoteDraft(event.target.value)}
          placeholder="Why keep or reject"
          className="field-dark resize-y"
        />
        <div className="mt-1.5 flex flex-wrap items-center gap-3">
          <Button
            variant="on-ink"
            size="sm"
            disabled={anyBusy || !noteDirty}
            onClick={() => {
              void saveNote();
            }}
          >
            {isThisGapBusy ? (
              <>
                <Spinner className="h-3.5 w-3.5" label="Saving note" />
                Saving…
              </>
            ) : (
              "Save"
            )}
          </Button>
          <span
            aria-live="polite"
            className={cn(
              "font-mono text-[10px] uppercase tracking-[0.08em]",
              noteSaved ? "text-moss-light" : "text-ochre-light",
            )}
          >
            {noteSaved ? "Saved" : noteDirty ? "Unsaved" : ""}
          </span>
        </div>
      </div>
    </li>
  );
}

export default function Gate1DecisionPane({
  audit,
  busy,
  onPatchGap,
  onAdvance,
}: {
  audit: Audit;
  busy: string | null;
  onPatchGap: (
    gapId: string,
    patch: GapTriageUpdateRequest,
  ) => Promise<boolean>;
  onAdvance: () => void;
}) {
  const gaps = audit.competitor_gaps;
  const total = gaps.length;
  const triagedCount = gaps.filter(
    (gap) => gap.triage_status !== "pending",
  ).length;
  const pendingCount = total - triagedCount;
  const keptCount = gaps.filter((gap) => gap.triage_status === "keep").length;
  const rejectedCount = gaps.filter(
    (gap) => gap.triage_status === "reject",
  ).length;
  const allTriaged = pendingCount === 0;
  const canAdvance = allTriaged && busy === null;
  const claimsById = new Map(audit.claims.map((claim) => [claim.id, claim]));
  const progress = total === 0 ? 100 : (triagedCount / total) * 100;

  return (
    <section
      aria-labelledby="gate1-decision-heading"
      className="on-ink pane-scroll-dark border border-ink bg-ink p-5 text-paper-100 shadow-paper sm:p-6 lg:sticky lg:top-4 lg:max-h-[calc(100vh-2rem)] lg:overflow-y-auto"
    >
      <h2
        id="gate1-decision-heading"
        className="font-display text-2xl text-paper-50 sm:text-3xl"
      >
        Gate 1 · Triage
      </h2>

      <div className="mt-4 rounded-sm border border-paper/15 bg-ink-900 p-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="font-mono text-[11px] uppercase tracking-[0.12em] text-paper-200">
            {triagedCount} / {total} gaps triaged
          </span>
          <Badge tone={allTriaged ? "green-on-ink" : "amber-on-ink"}>
            {allTriaged
              ? "Gate 1 ready"
              : `${pendingCount} pending`}
          </Badge>
        </div>
        <div
          role="progressbar"
          aria-label="Gate 1 triage progress"
          aria-valuemin={0}
          aria-valuemax={Math.max(total, 1)}
          aria-valuenow={triagedCount}
          className="mt-2 h-2 overflow-hidden rounded-sm border border-paper/10 bg-paper/15"
        >
          <div
            className="h-full bg-redline-bright transition-[width] duration-300"
            style={{ width: `${progress}%` }}
          />
        </div>
        <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 font-mono text-[10px] uppercase tracking-[0.08em] text-paper-300">
          <span>{keptCount} kept</span>
          <span>{rejectedCount} rejected</span>
          <span>{pendingCount} pending</span>
        </div>
      </div>

      {gaps.length === 0 ? (
        <p className="mt-4 rounded-sm border border-dashed border-paper/25 bg-ink-900/60 px-3 py-4 text-sm text-paper-200">
          No gaps.
        </p>
      ) : (
        <ul className="mt-4 space-y-4">
          {gaps.map((gap, index) => (
            <GapCard
              key={gap.id}
              index={index}
              gap={gap}
              claim={claimsById.get(gap.claim_id)}
              busy={busy}
              onPatch={onPatchGap}
            />
          ))}
        </ul>
      )}

      <div className="mt-6 border-t border-paper/15 pt-4">
        <Button
          variant="on-ink-solid"
          size="lg"
          className="w-full"
          disabled={!canAdvance}
          onClick={onAdvance}
        >
          {busy === "advance" ? (
            <>
              <Spinner label="Advancing to Gate 2" />
              Advancing…
            </>
          ) : (
            "Advance to Gate 2 →"
          )}
        </Button>
      </div>
    </section>
  );
}
