"use client";

import { useState } from "react";
import { describeError, exportAudit } from "@/lib/api";
import type {
  Audit,
  AuditStage,
  HeroVariantStyle,
} from "@/lib/types";
import {
  STAGE_LABELS,
  base64ToBlob,
  clampPercent,
  clampRatio,
  cn,
  differentiationDescriptor,
  downloadBlob,
  formatDateTime,
  formatNumber,
  formatPercent,
  formatScore,
  formatTimestamp,
  gapTypeLabel,
  proofDescriptor,
  resolveFinding,
} from "@/lib/utils";
import {
  Badge,
  Button,
  ErrorBanner,
  ScoreBar,
  Spinner,
  ValidationIssueList,
  type BadgeTone,
} from "./ui";

const HERO_STYLES: Record<
  HeroVariantStyle,
  { edge: string; badge: BadgeTone }
> = {
  Direct: { edge: "border-t-ink", badge: "ink" },
  Challenger: { edge: "border-t-redline", badge: "red-solid" },
  "Proof-led": { edge: "border-t-moss", badge: "green-solid" },
};

const STAGE_TONES: Record<AuditStage, BadgeTone> = {
  input: "neutral",
  gate1: "amber",
  gate2: "red",
  final: "green",
};

function formatDetailValue(value: unknown): string {
  if (value === null) return "null";
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") {
    return String(value);
  }
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

function SectionIntro({ title, id }: { title: string; id: string }) {
  return (
    <div className="border-b border-ink/15 pb-3">
      <h2 id={id} className="font-display text-2xl text-ink sm:text-3xl">
        {title}
      </h2>
    </div>
  );
}

export default function FinalBrief({
  audit,
  busy,
  onStartNew,
  onReloadDemo,
  onReloadAudit,
}: {
  audit: Audit;
  busy: string | null;
  onStartNew: () => void;
  onReloadDemo: () => void;
  onReloadAudit: () => void;
}) {
  const [exporting, setExporting] = useState<"markdown" | "pdf" | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);
  const [checkedItems, setCheckedItems] = useState<Record<string, boolean>>({});

  const brief = audit.brief;

  if (!brief) {
    return (
      <section className="mx-auto max-w-2xl border border-ink/15 bg-paper-50 p-6 shadow-paper sm:p-8">
        <h1 className="font-display text-3xl text-ink">Brief unavailable</h1>
        <div className="mt-5 flex flex-wrap gap-3">
          <Button
            variant="primary"
            onClick={onReloadAudit}
            disabled={busy !== null}
          >
            {busy === "reload" ? (
              <>
                <Spinner label="Reloading audit" />
                Reloading…
              </>
            ) : (
              "Reload"
            )}
          </Button>
          <Button variant="secondary" onClick={onStartNew}>
            New audit
          </Button>
        </div>
      </section>
    );
  }

  const selectedAngle =
    audit.positioning_angles.find(
      (angle) => angle.id === audit.gate2_decision?.selected_angle_id,
    ) ?? null;
  const rationale = audit.gate2_decision?.rationale ?? "";
  const keptGaps = audit.competitor_gaps.filter(
    (gap) => gap.triage_status === "keep",
  );
  const rejectedGaps = audit.competitor_gaps.filter(
    (gap) => gap.triage_status === "reject",
  );
  const gapById = new Map(audit.competitor_gaps.map((gap) => [gap.id, gap]));
  const issueCount = audit.validation_issues.length;
  const actionBusy = exporting !== null || busy !== null;

  async function handleExport(format: "markdown" | "pdf") {
    if (exporting || !brief) return;
    setExporting(format);
    setExportError(null);
    try {
      const response = await exportAudit(audit.audit_id, format);
      if (format === "markdown") {
        if (!response.markdown) {
          throw new Error("Missing Markdown data.");
        }
        const filename =
          response.filename ||
          `redline-${audit.audit_id}-brief.md`;
        downloadBlob(
          filename,
          new Blob([response.markdown], {
            type: "text/markdown;charset=utf-8",
          }),
        );
      } else {
        if (!response.pdf_base64) {
          throw new Error("Missing PDF data.");
        }
        let blob: Blob;
        try {
          blob = base64ToBlob(response.pdf_base64, "application/pdf");
        } catch {
          throw new Error("Invalid PDF data.");
        }
        const filename =
          response.filename ||
          `redline-${audit.audit_id}-brief.pdf`;
        downloadBlob(filename, blob);
      }
    } catch (error) {
      setExportError(describeError(error));
    } finally {
      setExporting(null);
    }
  }

  return (
    <div className="space-y-8">
      {/* Brief header + actions */}
      <header className="border border-ink/15 bg-paper-50 p-5 shadow-paper sm:p-7">
        <div className="flex flex-wrap items-center gap-2">
          <span className="ml-auto flex flex-wrap items-center gap-2">
            {audit.is_demo ? <Badge tone="ink">Sample</Badge> : null}
            <Badge tone="green">Gate 2 approved</Badge>
          </span>
        </div>
        <div className="mt-3 grid gap-5 lg:grid-cols-12 lg:items-end">
          <div className="lg:col-span-7">
            <h1 className="font-display text-3xl leading-[1.05] tracking-[-0.015em] text-ink sm:text-4xl">
              {audit.startup_name || "Startup"} — brief
            </h1>
            <p className="mt-2 font-mono text-[10px] uppercase tracking-[0.1em] text-ink-400">
              {audit.audit_id} · {formatDateTime(audit.updated_at)}
            </p>
          </div>
          <div className="flex flex-wrap gap-2 lg:col-span-5 lg:justify-end">
            <Button
              variant="ink"
              onClick={() => void handleExport("markdown")}
              disabled={actionBusy}
            >
              {exporting === "markdown" ? (
                <>
                  <Spinner label="Preparing Markdown export" />
                  Exporting…
                </>
              ) : (
                "Markdown"
              )}
            </Button>
            <Button
              variant="primary"
              onClick={() => void handleExport("pdf")}
              disabled={actionBusy}
            >
              {exporting === "pdf" ? (
                <>
                  <Spinner label="Preparing PDF export" />
                  Exporting…
                </>
              ) : (
                "PDF"
              )}
            </Button>
          </div>
        </div>

        <ErrorBanner
          message={exportError}
          onDismiss={() => setExportError(null)}
          className="mt-4"
        />

        <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-ink/10 pt-4">
          <Button variant="secondary" size="sm" onClick={onStartNew}>
            New audit
          </Button>
          <Button
            variant="ghost"
            size="sm"
            onClick={onReloadDemo}
            disabled={busy !== null}
          >
            {busy === "demo" ? (
              <>
                <Spinner className="h-3.5 w-3.5" label="Reloading sample" />
                Loading…
              </>
            ) : (
              "Reload sample"
            )}
          </Button>
        </div>
      </header>

      {/* Scores */}
      <section aria-labelledby="brief-scores-heading">
        <SectionIntro title="Scores" id="brief-scores-heading" />
        <dl className="mt-4 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <div className="border border-ink/15 bg-paper-50 p-4 shadow-paper">
            <dt className="kicker text-ink-500">Differentiation score</dt>
            <dd className="mt-2 flex items-baseline gap-1.5">
              <span className="font-display text-4xl leading-none text-ink">
                {formatScore(brief.differentiation_score)}
              </span>
              <span className="font-mono text-xs text-ink-400">/ 100</span>
            </dd>
            <ScoreBar
              className="mt-3"
              value={clampPercent(brief.differentiation_score)}
              label="Differentiation score"
              tone="red"
            />
            <dd className="mt-2 font-mono text-[10px] uppercase tracking-[0.08em] text-ink-600">
              {differentiationDescriptor(brief.differentiation_score)} ·{" "}
              {keptGaps.length} kept
            </dd>
          </div>

          <div className="border border-ink/15 bg-paper-50 p-4 shadow-paper">
            <dt className="kicker text-ink-500">Proof coverage</dt>
            <dd className="mt-2 flex items-baseline gap-1.5">
              <span className="font-display text-4xl leading-none text-ink">
                {formatPercent(brief.proof_coverage_ratio)}
              </span>
              <span className="font-mono text-xs text-ink-400">
                proven / claims
              </span>
            </dd>
            <ScoreBar
              className="mt-3"
              value={clampRatio(brief.proof_coverage_ratio) * 100}
              label="Proof coverage ratio"
              tone="green"
            />
            <dd className="mt-2 font-mono text-[10px] uppercase tracking-[0.08em] text-ink-600">
              {proofDescriptor(brief.proof_coverage_ratio)} ·{" "}
              {audit.claims.filter((claim) => claim.proof_level === "Proven").length}{" "}
              / {audit.claims.length}
            </dd>
          </div>

          <div className="border border-ink/15 bg-paper-50 p-4 shadow-paper">
            <dt className="kicker text-ink-500">Evidence kept vs rejected</dt>
            <dd className="mt-2 flex items-baseline gap-2">
              <span className="font-display text-4xl leading-none text-moss-dark">
                {keptGaps.length}
              </span>
              <span className="font-mono text-xs text-ink-400">kept</span>
              <span className="font-display text-2xl leading-none text-ink-400">
                / {rejectedGaps.length}
              </span>
              <span className="font-mono text-xs text-ink-400">rejected</span>
            </dd>
          </div>

          <div className="border border-ink/15 bg-paper-50 p-4 shadow-paper">
            <dt className="kicker text-ink-500">Angle</dt>
            <dd className="mt-2 font-display text-xl leading-tight text-ink">
              {selectedAngle?.name ?? "—"}
            </dd>
            {selectedAngle?.who_it_wins ? (
              <p className="mt-2 text-xs leading-relaxed text-ink-600">
                {selectedAngle.who_it_wins}
              </p>
            ) : null}
          </div>
        </dl>
      </section>

      {/* Selected angle */}
      <section
        aria-labelledby="brief-angle-heading"
        className="on-ink border border-ink bg-ink p-5 text-paper-100 shadow-paper sm:p-7"
      >
        <h2
          id="brief-angle-heading"
          className="font-display text-2xl text-paper-50 sm:text-3xl"
        >
          {selectedAngle?.name ?? "Positioning angle"}
        </h2>
        {selectedAngle ? (
          <dl className="mt-4 grid gap-4 border-t border-paper/15 pt-4 md:grid-cols-3">
            <div>
              <dt className="font-mono text-[10px] uppercase tracking-[0.12em] text-paper-400">
                Who it wins
              </dt>
              <dd className="mt-1 text-sm leading-relaxed text-paper-100">
                {selectedAngle.who_it_wins}
              </dd>
            </div>
            <div>
              <dt className="font-mono text-[10px] uppercase tracking-[0.12em] text-paper-400">
                Proof required
              </dt>
              <dd className="mt-1 text-sm leading-relaxed text-paper-100">
                {selectedAngle.required_proof}
              </dd>
            </div>
            <div>
              <dt className="font-mono text-[10px] uppercase tracking-[0.12em] text-redline-light">
                Gives up
              </dt>
              <dd className="mt-1 text-sm leading-relaxed text-paper-100">
                {selectedAngle.gives_up}
              </dd>
            </div>
          </dl>
        ) : null}
        {rationale ? (
          <blockquote className="mt-5 border-l-2 border-redline-bright bg-ink-900/70 px-4 py-3">
            <p className="font-display text-lg leading-snug text-paper-50">
              “{rationale}”
            </p>
            <footer className="mt-1.5 font-mono text-[10px] uppercase tracking-[0.1em] text-paper-400">
              Rationale
            </footer>
          </blockquote>
        ) : null}
      </section>

      {/* Hero variants */}
      <section aria-labelledby="hero-variants-heading">
        <SectionIntro title="Hero variants" id="hero-variants-heading" />
        {brief.hero_variants.length === 0 ? (
          <p className="mt-4 rounded-sm border border-dashed border-ink/25 px-4 py-4 text-sm text-ink-500">
            No hero variants.
          </p>
        ) : (
          <div className="mt-4 grid gap-4 lg:grid-cols-3">
            {brief.hero_variants.map((variant, index) => {
              const style = HERO_STYLES[variant.style] ?? {
                edge: "border-t-ink",
                badge: "ink" as BadgeTone,
              };
              return (
                <article
                  key={variant.id}
                  className={cn(
                    "flex flex-col border border-ink/15 border-t-4 bg-paper-50 p-5 shadow-paper",
                    style.edge,
                  )}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <Badge tone={style.badge}>{variant.style}</Badge>
                    <span className="font-mono text-[10px] uppercase tracking-[0.1em] text-ink-400">
                      Variant {String(index + 1).padStart(2, "0")}
                    </span>
                  </div>
                  <h3 className="mt-4 font-display text-2xl leading-[1.12] text-ink">
                    {variant.headline}
                  </h3>
                  <p className="mt-2.5 text-sm leading-relaxed text-ink-700">
                    {variant.subheadline}
                  </p>
                  <div className="mt-4 border-t border-ink/10 pt-3">
                    <p className="kicker text-ink-500">
                      Tied findings ({variant.tied_findings.length})
                    </p>
                    {variant.tied_findings.length === 0 ? (
                      <p className="mt-2 text-xs text-ink-500">
                        No tied findings.
                      </p>
                    ) : (
                      <ul className="mt-2 space-y-2.5">
                        {variant.tied_findings.map((findingId, findingIndex) => {
                          const finding = resolveFinding(audit, findingId);
                          return (
                            <li
                              key={`${findingId}-${findingIndex}`}
                              className="border-l-2 border-ink/20 pl-2.5"
                            >
                              <p className="font-mono text-[10px] uppercase tracking-[0.08em] text-redline-dark">
                                {finding.kind} · {finding.title}
                              </p>
                              <p className="mt-0.5 line-clamp-3 text-xs leading-relaxed text-ink-700">
                                {finding.detail}
                              </p>
                            </li>
                          );
                        })}
                      </ul>
                    )}
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </section>

      {/* Objection FAQ */}
      <section aria-labelledby="objection-faq-heading">
        <SectionIntro title="Objection FAQ" id="objection-faq-heading" />
        {brief.objection_faq.length === 0 ? (
          <p className="mt-4 rounded-sm border border-dashed border-ink/25 px-4 py-4 text-sm text-ink-500">
            No FAQ entries.
          </p>
        ) : (
          <ul className="mt-4 grid gap-4 md:grid-cols-2">
            {brief.objection_faq.map((item, index) => (
              <li
                key={item.id}
                className="border border-ink/15 bg-paper-50 p-5 shadow-paper"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="kicker text-redline-dark">
                    Objection {String(index + 1).padStart(2, "0")}
                  </span>
                  <span
                    aria-hidden="true"
                    className="font-display text-2xl leading-none text-ink/20"
                  >
                    Q
                  </span>
                </div>
                <h3 className="mt-2 font-display text-xl leading-snug text-ink">
                  {item.objection}
                </h3>
                <p className="mt-2.5 border-l-2 border-moss/50 pl-3 text-sm leading-relaxed text-ink-800">
                  {item.response}
                </p>
                {item.related_gap_ids.length > 0 ? (
                  <div className="mt-4 border-t border-ink/10 pt-3">
                    <p className="kicker text-ink-500">Kept gaps</p>
                    <ul className="mt-2 flex flex-wrap gap-1.5">
                      {item.related_gap_ids.map((gapId) => {
                        const gap = gapById.get(gapId);
                        return (
                          <li key={gapId}>
                            <Badge tone="green">
                              {gap
                                ? `${gap.competitor_name} · ${gapTypeLabel(gap.gap_type)}`
                                : gapId}
                            </Badge>
                          </li>
                        );
                      })}
                    </ul>
                  </div>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* Validation experiments */}
      <section aria-labelledby="experiments-heading">
        <SectionIntro title="Experiments" id="experiments-heading" />
        {brief.experiments.length === 0 ? (
          <p className="mt-4 rounded-sm border border-dashed border-ink/25 px-4 py-4 text-sm text-ink-500">
            No experiments.
          </p>
        ) : (
          <div className="mt-4 grid gap-4 lg:grid-cols-3">
            {brief.experiments.map((experiment, experimentIndex) => (
              <article
                key={experiment.id}
                className="flex flex-col border border-ink/15 bg-paper-50 p-5 shadow-paper"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="kicker text-redline-dark">
                    Experiment {String(experimentIndex + 1).padStart(2, "0")}
                  </span>
                  <Badge tone="outline">{experiment.channel}</Badge>
                </div>
                <h3 className="mt-3 font-display text-lg leading-snug text-ink">
                  {experiment.hypothesis}
                </h3>

                <dl className="mt-4 grid grid-cols-3 gap-2 border-y border-ink/10 py-3">
                  <div>
                    <dt className="font-mono text-[10px] uppercase tracking-[0.1em] text-ink-500">
                      Sample
                    </dt>
                    <dd className="mt-1 font-display text-xl leading-none text-ink">
                      n = {formatNumber(experiment.sample_size, 0)}
                    </dd>
                  </div>
                  <div>
                    <dt className="font-mono text-[10px] uppercase tracking-[0.1em] text-moss-dark">
                      Pass if
                    </dt>
                    <dd className="mt-1 font-display text-xl leading-none text-moss-dark">
                      ≥ {formatNumber(experiment.pass_threshold)}
                    </dd>
                  </div>
                  <div>
                    <dt className="font-mono text-[10px] uppercase tracking-[0.1em] text-redline-dark">
                      Fail if
                    </dt>
                    <dd className="mt-1 font-display text-xl leading-none text-redline-dark">
                      ≤ {formatNumber(experiment.fail_threshold)}
                    </dd>
                  </div>
                </dl>

                <div className="mt-4">
                  <p className="kicker text-ink-500">7-day checklist</p>
                  <ul className="mt-2 space-y-2">
                    {experiment.checklist_7_day.map((step, stepIndex) => {
                      const checkKey = `${experimentIndex}:${stepIndex}`;
                      const inputId = `check-${experimentIndex}-${stepIndex}`;
                      const isChecked = Boolean(checkedItems[checkKey]);
                      return (
                        <li key={checkKey} className="flex items-start gap-2.5">
                          <input
                            id={inputId}
                            type="checkbox"
                            checked={isChecked}
                            onChange={() =>
                              setCheckedItems((current) => ({
                                ...current,
                                [checkKey]: !current[checkKey],
                              }))
                            }
                            className="mt-0.5 h-4 w-4 flex-none cursor-pointer accent-redline"
                          />
                          <label
                            htmlFor={inputId}
                            className={cn(
                              "cursor-pointer text-xs leading-relaxed text-ink-700",
                              isChecked && "text-ink-400 line-through",
                            )}
                          >
                            {step}
                          </label>
                        </li>
                      );
                    })}
                  </ul>
                </div>
              </article>
            ))}
          </div>
        )}
      </section>

      {/* Decision audit trail */}
      <section aria-labelledby="audit-trail-heading">
        <SectionIntro title="Audit trail" id="audit-trail-heading" />
        {brief.decision_audit_trail.length === 0 ? (
          <p className="mt-4 rounded-sm border border-dashed border-ink/25 px-4 py-4 text-sm text-ink-500">
            No entries.
          </p>
        ) : (
          <ol className="mt-4 space-y-4 border-l-2 border-ink/15 pl-5">
            {brief.decision_audit_trail.map((entry, index) => {
              const detailKeys = Object.keys(entry.details ?? {});
              return (
                <li
                  key={`${entry.timestamp}-${entry.event}-${index}`}
                  className="relative"
                >
                  <span
                    aria-hidden="true"
                    className="absolute left-[-1.25rem] top-1.5 h-2.5 w-2.5 -translate-x-1/2 rounded-full border-2 border-paper-50 bg-redline"
                  />
                  <div className="flex flex-wrap items-center gap-2">
                    <time
                      dateTime={entry.timestamp}
                      className="font-mono text-[11px] text-ink-500"
                    >
                      {formatTimestamp(entry.timestamp)}
                    </time>
                    <Badge tone={STAGE_TONES[entry.stage] ?? "neutral"}>
                      {STAGE_LABELS[entry.stage] ?? entry.stage}
                    </Badge>
                    <Badge tone="outline">{entry.event}</Badge>
                  </div>
                  <p className="mt-1.5 text-sm leading-relaxed text-ink-800">
                    {entry.summary}
                  </p>
                  {detailKeys.length > 0 ? (
                    <details className="mt-2">
                      <summary className="cursor-pointer font-mono text-[10px] uppercase tracking-[0.08em] text-ink-500 hover:text-ink-700">
                        Details ({detailKeys.length})
                      </summary>
                      <dl className="mt-1.5 grid gap-1.5 rounded-sm border border-ink/10 bg-paper-100/60 p-3 font-mono text-[11px] text-ink-700">
                        {detailKeys.map((key) => (
                          <div
                            key={key}
                            className="grid gap-0.5 sm:grid-cols-[minmax(0,11rem)_1fr] sm:gap-3"
                          >
                            <dt className="break-all text-ink-500">{key}</dt>
                            <dd className="break-words text-ink-800">
                              {formatDetailValue(entry.details[key])}
                            </dd>
                          </div>
                        ))}
                      </dl>
                    </details>
                  ) : null}
                </li>
              );
            })}
          </ol>
        )}
      </section>

      {/* Bias disclosures */}
      <section aria-labelledby="bias-heading">
        <SectionIntro title="Disclosures" id="bias-heading" />
        <div className="mt-4 border border-ochre/30 border-l-4 border-l-ochre bg-ochre-light/60 p-5">
          {brief.bias_disclosures.length === 0 ? (
            <p className="text-sm text-ink-800">No disclosures.</p>
          ) : (
            <>
              <ul className="space-y-2.5">
                {brief.bias_disclosures.map((disclosure, index) => (
                  <li
                    key={index}
                    className="flex gap-2.5 text-sm leading-relaxed text-ink-800"
                  >
                    <span
                      aria-hidden="true"
                      className="mt-0.5 flex h-5 w-5 flex-none items-center justify-center rounded-full border border-ochre/50 bg-paper-50 font-mono text-[10px] font-bold text-ochre-dark"
                    >
                      {index + 1}
                    </span>
                    <span>{disclosure}</span>
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      </section>

      {/* Validation issues */}
      {issueCount > 0 ? (
        <section aria-labelledby="final-flags-heading">
          <SectionIntro
            title={`Validation flags (${issueCount})`}
            id="final-flags-heading"
          />
          <ValidationIssueList
            issues={audit.validation_issues}
            className="mt-4"
          />
        </section>
      ) : null}

      {/* Footer actions */}
      <div className="flex flex-wrap items-center gap-3 border-t-2 border-ink/15 pt-6">
        <Button variant="primary" onClick={onStartNew}>
          New audit
        </Button>
        <Button
          variant="secondary"
          onClick={onReloadDemo}
          disabled={busy !== null}
        >
          {busy === "demo" ? (
            <>
              <Spinner className="h-3.5 w-3.5" label="Reloading sample" />
              Loading…
            </>
          ) : (
            "Reload sample"
          )}
        </Button>
        <Button
          variant="ghost"
          onClick={onReloadAudit}
          disabled={busy !== null}
        >
          {busy === "reload" ? (
            <>
              <Spinner className="h-3.5 w-3.5" label="Reloading audit" />
              Refreshing…
            </>
          ) : (
            "Refresh"
          )}
        </Button>
      </div>
    </div>
  );
}
