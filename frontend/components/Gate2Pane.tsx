"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import type { Audit } from "@/lib/types";
import {
  clampPercent,
  clampRatio,
  cn,
  differentiationDescriptor,
  formatPercent,
  formatScore,
  gapTypeLabel,
  humanize,
  proofDescriptor,
} from "@/lib/utils";
import {
  Badge,
  Button,
  ScoreBar,
  Spinner,
  type BadgeTone,
} from "./ui";

const WEIGHT_BADGE: Record<string, BadgeTone> = {
  High: "ink",
  Medium: "outline",
  Low: "neutral",
};

export default function Gate2Pane({
  audit,
  busy,
  onSubmitDecision,
}: {
  audit: Audit;
  busy: string | null;
  onSubmitDecision: (
    selectedAngleId: string,
    rationale: string,
  ) => Promise<void>;
}) {
  const angles = audit.positioning_angles;
  const initialDecision = audit.gate2_decision;
  const [selectedId, setSelectedId] = useState<string>(() => {
    const initial = initialDecision?.selected_angle_id ?? "";
    return angles.some((angle) => angle.id === initial) ? initial : "";
  });
  const [rationale, setRationale] = useState(
    initialDecision?.rationale ?? "",
  );

  const locked = busy !== null;
  const isSubmitting = busy === "gate2";
  const angleNameById = new Map(angles.map((angle) => [angle.id, angle.name]));

  const pendingCount = audit.competitor_gaps.filter(
    (gap) => gap.triage_status === "pending",
  ).length;
  const keptGaps = audit.competitor_gaps.filter(
    (gap) => gap.triage_status === "keep",
  );
  const rejectedGaps = audit.competitor_gaps.filter(
    (gap) => gap.triage_status === "reject",
  );
  const provenClaims = audit.claims.filter(
    (claim) => claim.proof_level === "Proven",
  );
  const unprovenClaims = audit.claims.filter(
    (claim) => claim.proof_level !== "Proven",
  );

  const coachFeedback =
    initialDecision && !initialDecision.approved
      ? initialDecision.coach_feedback ||
        "Which specific buyer segment are you accepting losing here?"
      : null;

  const feedbackRef = useRef<HTMLDivElement | null>(null);
  const rationaleRef = useRef<HTMLTextAreaElement | null>(null);
  const lastAuditUpdateRef = useRef<string>(audit.updated_at);

  // When a Gate 2 submission comes back with pushback, bring the coach
  // question into view and put the cursor back in the rationale field.
  useEffect(() => {
    if (audit.updated_at === lastAuditUpdateRef.current) return;
    lastAuditUpdateRef.current = audit.updated_at;
    if (
      initialDecision &&
      !initialDecision.approved &&
      initialDecision.coach_feedback
    ) {
      feedbackRef.current?.scrollIntoView({
        behavior: "smooth",
        block: "center",
      });
      rationaleRef.current?.focus({ preventScroll: true });
    }
  }, [audit.updated_at, initialDecision]);

  const wordCount = rationale.trim()
    ? rationale.trim().split(/\s+/).length
    : 0;
  const canSubmit = Boolean(selectedId && rationale.trim()) && !locked;

  const diffScore = audit.differentiation_score;
  const proofRatio = audit.proof_coverage_ratio;

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canSubmit) return;
    await onSubmitDecision(selectedId, rationale);
  }

  return (
    <div className="grid items-start gap-6 lg:grid-cols-12">
      {/* Retained evidence */}
      <section
        aria-labelledby="gate2-evidence-heading"
        className="border border-ink/15 bg-paper-50 p-5 shadow-paper sm:p-6 lg:col-span-6"
      >
        <h2
          id="gate2-evidence-heading"
          className="font-display text-2xl text-ink sm:text-3xl"
        >
          Kept evidence
        </h2>

        <div className="mt-4 grid gap-3 sm:grid-cols-2">
          <div className="rounded-sm border border-ink/15 bg-paper-100/70 p-3.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="kicker text-ink-500">Differentiation score</span>
              <Badge tone="outline">
                {differentiationDescriptor(diffScore)}
              </Badge>
            </div>
            <p className="mt-2 font-display text-3xl leading-none text-ink">
              {formatScore(diffScore)}
              <span className="ml-1 font-mono text-xs text-ink-400">/ 100</span>
            </p>
            <ScoreBar
              className="mt-2.5"
              value={clampPercent(diffScore)}
              label="Differentiation score"
              tone="red"
            />

          </div>

          <div className="rounded-sm border border-ink/15 bg-paper-100/70 p-3.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="kicker text-ink-500">Proof coverage</span>
              <Badge tone="outline">{proofDescriptor(proofRatio)}</Badge>
            </div>
            <p className="mt-2 font-display text-3xl leading-none text-ink">
              {formatPercent(proofRatio)}
            </p>
            <ScoreBar
              className="mt-2.5"
              value={clampRatio(proofRatio) * 100}
              label="Proof coverage ratio"
              tone="green"
            />
            <p className="mt-1.5 font-mono text-[10px] uppercase tracking-[0.08em] text-ink-500">
              {provenClaims.length} / {audit.claims.length} proven
            </p>
          </div>
        </div>

        <div className="mt-3 flex flex-wrap gap-2">
          <Badge tone="green">{keptGaps.length} gaps kept</Badge>
          <Badge tone="neutral">{rejectedGaps.length} rejected</Badge>
          <Badge tone="outline">
            {provenClaims.length} proven claim
            {provenClaims.length === 1 ? "" : "s"}
          </Badge>
          {pendingCount > 0 ? (
            <Badge tone="red">{pendingCount} pending from Gate 1</Badge>
          ) : null}
        </div>

        <section className="mt-6" aria-labelledby="kept-gaps-heading">
          <div className="flex flex-wrap items-center gap-2 border-b border-ink/15 pb-2">
            <h3
              id="kept-gaps-heading"
              className="font-display text-xl text-ink"
            >
              Kept gaps
            </h3>
            <span className="kicker text-ink-400">{keptGaps.length}</span>
          </div>

          {keptGaps.length === 0 ? (
            <p className="mt-3 rounded-sm border border-ochre/30 bg-ochre-light px-3 py-3 text-sm leading-relaxed text-ochre-dark">
              No kept gaps.
            </p>
          ) : (
            <ul className="mt-3 space-y-3">
              {keptGaps.map((gap) => (
                <li
                  key={gap.id}
                  className="rounded-sm border border-ink/15 border-l-4 border-l-moss bg-paper-50 p-3.5"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <h4 className="font-display text-lg leading-tight text-ink">
                      {gap.competitor_name}
                    </h4>
                    <Badge tone="red">{gapTypeLabel(gap.gap_type)}</Badge>
                    <Badge tone="neutral">{gap.severity}</Badge>
                    <Badge tone={WEIGHT_BADGE[gap.user_weight ?? ""] ?? "outline"}>
                      {gap.user_weight ?? "Unset"}
                    </Badge>
                  </div>
                  <blockquote className="mt-2 border-l-2 border-redline pl-3 text-sm italic leading-relaxed text-ink-700">
                    “{gap.competitor_quote}”
                  </blockquote>
                  {gap.founder_note ? (
                    <p className="mt-2.5 rounded-sm border border-ochre/25 bg-ochre-light/70 px-3 py-2 text-sm leading-relaxed text-ink-800">
                      <span className="font-mono text-[10px] uppercase tracking-[0.1em] text-ochre-dark">
                        Note ·{" "}
                      </span>
                      {gap.founder_note}
                    </p>
                  ) : (
                    <p className="mt-2 font-mono text-[10px] uppercase tracking-[0.08em] text-ink-400">
                      No note
                    </p>
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>

        {rejectedGaps.length > 0 ? (
          <details className="mt-4 rounded-sm border border-ink/15 bg-paper-100/50 p-3">
            <summary className="cursor-pointer font-mono text-[11px] uppercase tracking-[0.08em] text-ink-500 hover:text-ink-700">
              Rejected ({rejectedGaps.length})
            </summary>
            <ul className="mt-2 space-y-2 text-xs leading-relaxed text-ink-600">
              {rejectedGaps.map((gap) => (
                <li key={gap.id} className="border-l-2 border-ink/20 pl-2.5">
                  <span className="font-semibold text-ink-700">
                    {gap.competitor_name}
                  </span>{" "}
                  · {gapTypeLabel(gap.gap_type)} — “{gap.competitor_quote}”
                </li>
              ))}
            </ul>
          </details>
        ) : null}

        <section className="mt-6" aria-labelledby="proven-claims-heading">
          <div className="flex flex-wrap items-center gap-2 border-b border-ink/15 pb-2">
            <h3
              id="proven-claims-heading"
              className="font-display text-xl text-ink"
            >
              Proven claims
            </h3>
            <span className="kicker text-ink-400">
              {provenClaims.length} / {audit.claims.length}
            </span>
          </div>
          {provenClaims.length === 0 ? (
            <p className="mt-3 rounded-sm border border-dashed border-ink/25 px-3 py-3 text-sm text-ink-500">
              No proven claims.
            </p>
          ) : (
            <ul className="mt-3 space-y-2.5">
              {provenClaims.map((claim) => (
                <li
                  key={claim.id}
                  className="rounded-sm border border-ink/15 bg-paper-50 p-3"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge tone="green">Proven</Badge>
                    <Badge tone="neutral">{humanize(claim.category)}</Badge>
                    <span className="ml-auto font-mono text-[10px] text-ink-400">
                      {claim.id}
                    </span>
                  </div>
                  <p className="mt-1.5 text-sm font-medium leading-snug text-ink">
                    {claim.text}
                  </p>
                  <blockquote className="mt-1.5 border-l-2 border-ink/20 pl-2.5 text-xs italic leading-relaxed text-ink-600">
                    “{claim.exact_quote}”
                  </blockquote>
                </li>
              ))}
            </ul>
          )}
          {unprovenClaims.length > 0 ? (
            <p className="mt-2 font-mono text-[10px] uppercase tracking-[0.08em] text-ink-400">
              {unprovenClaims.length} unproven excluded
            </p>
          ) : null}
        </section>
      </section>

      {/* Decision */}
      <section
        aria-labelledby="gate2-decision-heading"
        className="on-ink pane-scroll-dark border border-ink bg-ink p-5 text-paper-100 shadow-paper sm:p-6 lg:sticky lg:top-4 lg:col-span-6 lg:max-h-[calc(100vh-2rem)] lg:overflow-y-auto"
      >
        <h2
          id="gate2-decision-heading"
          className="font-display text-2xl text-paper-50 sm:text-3xl"
        >
          Gate 2 · Positioning
        </h2>

        {coachFeedback ? (
          <div
            ref={feedbackRef}
            role="alert"
            aria-live="assertive"
            className="mt-4 rounded-sm border-2 border-redline-light bg-redline/20 p-4"
          >
            <p className="kicker text-redline-light">Pushback</p>
            <p className="mt-2 font-display text-xl leading-snug text-paper-50">
              “{coachFeedback}”
            </p>
          </div>
        ) : null}

        <form onSubmit={handleSubmit} className="mt-4 space-y-5">
          <fieldset disabled={locked} className="min-w-0">
            <legend className="font-mono text-[11px] uppercase tracking-[0.12em] text-paper-200">
              Angle{" "}
              <span className="text-redline-light">· choose one</span>
            </legend>

            {angles.length === 0 ? (
              <p className="mt-2 rounded-sm border border-dashed border-paper/30 px-3 py-3 text-sm text-paper-200">
                No angles.
              </p>
            ) : (
              <div className="mt-2 space-y-3">
                {angles.map((angle) => {
                  const isSelected = selectedId === angle.id;
                  const isRuledOut = Boolean(selectedId && !isSelected);
                  const conflicts = angle.conflicts_with.map(
                    (id) => angleNameById.get(id) ?? id,
                  );
                  let statusBadge = null;
                  if (isSelected) {
                    statusBadge = <Badge tone="red-solid">Selected</Badge>;
                  } else if (isRuledOut) {
                    statusBadge = <Badge tone="on-ink">Ruled out</Badge>;
                  }
                  return (
                    <label
                      key={angle.id}
                      className={cn(
                        "radio-card block cursor-pointer rounded-sm border p-4 transition-colors",
                        isSelected
                          ? "border-redline-light bg-paper-50 text-ink shadow-[4px_4px_0_0_#b3261e]"
                          : "border-paper/20 bg-ink-900/70 text-paper-100 hover:border-paper/45",
                        isRuledOut && "opacity-60 hover:opacity-85",
                      )}
                    >
                      <input
                        type="radio"
                        name="positioning-angle"
                        value={angle.id}
                        checked={isSelected}
                        disabled={locked}
                        onChange={() => setSelectedId(angle.id)}
                        className="peer sr-only"
                      />
                      <div className="flex items-start justify-between gap-3">
                        <div className="flex items-start gap-2.5">
                          <span
                            aria-hidden="true"
                            className={cn(
                              "mt-1 inline-flex h-4 w-4 flex-none items-center justify-center rounded-full border-2",
                              isSelected
                                ? "border-ink bg-ink"
                                : "border-paper/50",
                            )}
                          >
                            {isSelected ? (
                              <span className="h-1.5 w-1.5 rounded-full bg-paper-50" />
                            ) : null}
                          </span>
                          <div>
                            <h3
                              className={cn(
                                "font-display text-xl leading-tight",
                                isSelected ? "text-ink" : "text-paper-50",
                              )}
                            >
                              {angle.name}
                            </h3>

                          </div>
                        </div>
                        {statusBadge}
                      </div>

                      <dl
                        className={cn(
                          "mt-3 divide-y text-[13px]",
                          isSelected ? "divide-ink/10" : "divide-paper/10",
                        )}
                      >
                        <div className="grid grid-cols-[6.5rem_1fr] gap-2 py-1.5">
                          <dt
                            className={cn(
                              "font-mono text-[10px] uppercase tracking-[0.08em]",
                              isSelected ? "text-ink-500" : "text-paper-400",
                            )}
                          >
                            Who it wins
                          </dt>
                          <dd
                            className={cn(
                              "leading-snug",
                              isSelected ? "text-ink-800" : "text-paper-100",
                            )}
                          >
                            {angle.who_it_wins}
                          </dd>
                        </div>
                        <div className="grid grid-cols-[6.5rem_1fr] gap-2 py-1.5">
                          <dt
                            className={cn(
                              "font-mono text-[10px] uppercase tracking-[0.08em]",
                              isSelected ? "text-ink-500" : "text-paper-400",
                            )}
                          >
                            Proof required
                          </dt>
                          <dd
                            className={cn(
                              "leading-snug",
                              isSelected ? "text-ink-800" : "text-paper-100",
                            )}
                          >
                            {angle.required_proof}
                          </dd>
                        </div>
                        <div className="grid grid-cols-[6.5rem_1fr] gap-2 py-1.5">
                          <dt
                            className={cn(
                              "font-mono text-[10px] uppercase tracking-[0.08em]",
                              isSelected
                                ? "text-redline-dark"
                                : "text-redline-light",
                            )}
                          >
                            Gives up
                          </dt>
                          <dd
                            className={cn(
                              "leading-snug",
                              isSelected ? "text-ink-800" : "text-paper-100",
                            )}
                          >
                            {angle.gives_up}
                          </dd>
                        </div>
                      </dl>

                      <p
                        className={cn(
                          "mt-2.5 font-mono text-[10px] uppercase tracking-[0.08em]",
                          isSelected ? "text-ink-500" : "text-paper-400",
                        )}
                      >
                        Conflicts:{" "}
                        {conflicts.length > 0 ? conflicts.join(", ") : "None"}
                      </p>
                    </label>
                  );
                })}
              </div>
            )}
          </fieldset>

          <div>
            <label
              htmlFor="gate2-rationale"
              className="block font-mono text-[11px] uppercase tracking-[0.12em] text-paper-200"
            >
              Rationale
            </label>
            <textarea
              ref={rationaleRef}
              id="gate2-rationale"
              rows={4}
              value={rationale}
              disabled={locked}
              onChange={(event) => setRationale(event.target.value)}
              aria-describedby="gate2-rationale-hint"
              placeholder="Who you win, and who you accept losing"
              className="field-dark mt-1.5 resize-y"
            />
            <div
              id="gate2-rationale-hint"
              className="mt-1.5 flex justify-end text-[11px] text-paper-400"
            >
              <span className="font-mono uppercase tracking-[0.08em]">
                {wordCount} words
              </span>
            </div>
          </div>

          <div>
            <Button
              type="submit"
              variant="on-ink-solid"
              size="lg"
              className="w-full"
              disabled={!canSubmit}
            >
              {isSubmitting ? (
                <>
                  <Spinner label="Submitting decision" />
                  Submitting…
                </>
              ) : (
                "Submit decision →"
              )}
            </Button>
          </div>
        </form>
      </section>
    </div>
  );
}
