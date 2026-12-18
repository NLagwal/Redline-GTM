"use client";

import type { AuditState } from "@/lib/types";
import { STAGE_LABELS, cn, formatDateTime, shortId } from "@/lib/utils";
import { Badge, Button, Spinner, type BadgeTone } from "./ui";

const STAGE_TONES: Record<AuditState["stage"], BadgeTone> = {
  input: "neutral",
  gate1: "amber",
  gate2: "red",
  final: "green",
};

export default function AuditList({
  audits,
  loading,
  loadingId,
  activeId,
  onSelect,
  onRefresh,
}: {
  audits: AuditState[];
  loading: boolean;
  loadingId?: string | null;
  activeId?: string | null;
  onSelect: (auditId: string) => void;
  onRefresh: () => void;
}) {
  return (
    <section
      aria-labelledby="saved-audits-heading"
      className="rounded-sm border border-ink/15 bg-paper-50 shadow-paper"
    >
      <div className="flex items-center justify-between gap-3 border-b border-ink/10 px-3.5 py-2.5">
        <h2
          id="saved-audits-heading"
          className="font-display text-lg text-ink"
        >
          Saved audits
          {audits.length > 0 ? (
            <span className="ml-2 font-mono text-xs font-normal text-ink-500">
              ({audits.length})
            </span>
          ) : null}
        </h2>
        <Button
          variant="ghost"
          size="sm"
          onClick={onRefresh}
          disabled={loading}
          aria-label="Refresh saved audits"
        >
          {loading ? <Spinner className="h-3.5 w-3.5" /> : null}
          Refresh
        </Button>
      </div>

      {loading && audits.length === 0 ? (
        <div className="space-y-2 p-3" aria-label="Loading saved audits">
          {[0, 1, 2].map((item) => (
            <div
              key={item}
              className="h-14 animate-pulse rounded-sm border border-ink/10 bg-paper-200/70"
            />
          ))}
        </div>
      ) : audits.length === 0 ? (
        <p className="px-3.5 py-4 text-sm text-ink-600">No saved audits.</p>
      ) : (
        <ul className="pane-scroll max-h-[420px] divide-y divide-ink/10 overflow-y-auto">
          {audits.map((audit) => {
            const isActive = activeId === audit.audit_id;
            const isLoading = loadingId === audit.audit_id;
            return (
              <li key={audit.audit_id}>
                <button
                  type="button"
                  onClick={() => onSelect(audit.audit_id)}
                  disabled={Boolean(loadingId)}
                  className={cn(
                    "group block w-full px-3.5 py-2.5 text-left transition-colors hover:bg-paper-200/70 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-redline disabled:cursor-wait disabled:opacity-60",
                    isActive && "bg-paper-200/60",
                  )}
                >
                  <div className="flex items-start justify-between gap-2">
                    <span className="min-w-0 truncate text-sm font-semibold text-ink">
                      {audit.startup_name || "Untitled audit"}
                    </span>
                    {isLoading ? (
                      <Spinner
                        className="mt-0.5 h-3.5 w-3.5 flex-none text-redline"
                        label="Loading audit"
                      />
                    ) : (
                      <span
                        aria-hidden="true"
                        className="mt-0.5 font-mono text-xs text-ink-400 transition-transform group-hover:translate-x-0.5 group-hover:text-redline-dark"
                      >
                        →
                      </span>
                    )}
                  </div>
                  <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                    <Badge tone={STAGE_TONES[audit.stage]}>
                      {STAGE_LABELS[audit.stage]}
                    </Badge>
                    {audit.is_demo ? <Badge tone="ink">Sample</Badge> : null}
                  </div>
                  {audit.competitor_names.length > 0 ? (
                    <p className="mt-1.5 truncate text-xs text-ink-600">
                      vs {audit.competitor_names.join(", ")}
                    </p>
                  ) : null}
                  <p className="mt-1 font-mono text-[10px] uppercase tracking-[0.08em] text-ink-400">
                    Updated {formatDateTime(audit.updated_at)} ·{" "}
                    {shortId(audit.audit_id, 12)}
                  </p>
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
