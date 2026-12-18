import type { Audit, Claim, SourceChunk, SourceRole } from "@/lib/types";
import {
  PAGE_TYPE_LABELS,
  ROLE_LABELS,
  chunkCompetitorName,
  formatDateTime,
  highlightQuotes,
  humanize,
} from "@/lib/utils";
import { Badge, ValidationIssueList, type BadgeTone } from "./ui";

const ROLE_GROUPS: Array<{
  role: SourceRole;
  title: string;
  tone: BadgeTone;
}> = [
  { role: "startup", title: "Startup", tone: "ink" },
  { role: "competitor", title: "Competitor", tone: "red" },
  { role: "voc", title: "Voice of customer", tone: "amber" },
];

const PROOF_TONES: Record<Claim["proof_level"], BadgeTone> = {
  Proven: "green",
  Vague: "amber",
  Unbacked: "red",
};

function ChunkCard({
  audit,
  chunk,
  quotes,
  claims,
}: {
  audit: Audit;
  chunk: SourceChunk;
  quotes: string[];
  claims: Claim[];
}) {
  const hasQuotes = quotes.length > 0;
  const competitorName = chunkCompetitorName(audit, chunk);
  const roleTone: BadgeTone =
    chunk.role === "startup" ? "ink" : chunk.role === "competitor" ? "red" : "amber";

  return (
    <details
      open={hasQuotes}
      className="group rounded-sm border border-ink/15 bg-paper-50"
    >
      <summary className="flex cursor-pointer list-none flex-wrap items-center gap-2 px-3 py-2.5 hover:bg-paper-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-redline [&::-webkit-details-marker]:hidden">
        <span
          aria-hidden="true"
          className="font-mono text-sm leading-none text-ink-400 transition-transform group-open:rotate-45"
        >
          +
        </span>
        <Badge tone={roleTone}>{ROLE_LABELS[chunk.role]}</Badge>
        {competitorName ? <Badge tone="ink">{competitorName}</Badge> : null}
        <Badge tone="neutral">
          {PAGE_TYPE_LABELS[chunk.page_type] ?? humanize(chunk.page_type)}
        </Badge>
        <span className="font-mono text-[10px] text-ink-400">{chunk.id}</span>
        <span className="ml-auto flex flex-wrap items-center gap-2 font-mono text-[10px] uppercase tracking-[0.08em] text-ink-500">
          {claims.length > 0 ? (
            <span>
              {claims.length} claim{claims.length === 1 ? "" : "s"}
            </span>
          ) : null}
          {hasQuotes ? (
            <span className="text-redline-dark">
              {quotes.length} quote{quotes.length === 1 ? "" : "s"}
            </span>
          ) : (
            <span className="text-ink-400">0 quotes</span>
          )}
        </span>
      </summary>
      <div className="border-t border-ink/10">
        {chunk.source_url ? (
          <div className="px-3 pt-2 font-mono text-[10px] text-ink-500">
            <a
              href={chunk.source_url}
              target="_blank"
              rel="noreferrer"
              className="break-all underline decoration-ink/30 underline-offset-2 hover:text-redline-dark"
            >
              {chunk.source_url}
            </a>
          </div>
        ) : (
          <div className="px-3 pt-2 font-mono text-[10px] uppercase tracking-[0.08em] text-ink-400">
            Raw text input
          </div>
        )}
        <div className="pane-scroll max-h-80 overflow-y-auto whitespace-pre-wrap break-words px-3 py-2.5 text-sm leading-relaxed text-ink-800">
          {highlightQuotes(chunk.text_snippet, quotes)}
        </div>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-ink/10 px-3 py-2 font-mono text-[10px] uppercase tracking-[0.08em] text-ink-400">
          <span>{formatDateTime(chunk.captured_at)}</span>
          <span className="text-redline-dark">
            {quotes.length} quote{quotes.length === 1 ? "" : "s"}
          </span>
        </div>
      </div>
    </details>
  );
}

export default function EvidencePane({ audit }: { audit: Audit }) {
  const chunksByRole: Record<SourceRole, SourceChunk[]> = {
    startup: [],
    competitor: [],
    voc: [],
  };
  audit.source_chunks.forEach((chunk) => {
    if (chunksByRole[chunk.role]) {
      chunksByRole[chunk.role].push(chunk);
    }
  });

  const claimsByChunk = new Map<string, Claim[]>();
  audit.claims.forEach((claim) => {
    const list = claimsByChunk.get(claim.source_chunk_id) ?? [];
    list.push(claim);
    claimsByChunk.set(claim.source_chunk_id, list);
  });

  const quotesByChunk = new Map<string, string[]>();
  const addQuote = (chunkId: string, quote: string | null | undefined) => {
    if (!quote) return;
    const list = quotesByChunk.get(chunkId) ?? [];
    list.push(quote);
    quotesByChunk.set(chunkId, list);
  };
  audit.claims.forEach((claim) => addQuote(claim.source_chunk_id, claim.exact_quote));
  audit.competitor_gaps.forEach((gap) =>
    addQuote(gap.source_chunk_id, gap.competitor_quote),
  );

  const provenClaims = audit.claims.filter(
    (claim) => claim.proof_level === "Proven",
  ).length;
  const issueCount = audit.validation_issues.length;

  return (
    <section
      aria-labelledby="evidence-pane-heading"
      className="border border-ink/15 bg-paper-50 p-5 shadow-paper sm:p-6"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <h2
          id="evidence-pane-heading"
          className="font-display text-2xl text-ink sm:text-3xl"
        >
          Evidence
        </h2>
        <Badge tone="outline">{audit.source_chunks.length} chunks</Badge>
      </div>

      <dl className="mt-4 grid grid-cols-3 gap-2 sm:gap-3">
        <div className="rounded-sm border border-ink/15 bg-paper-100/70 px-3 py-2.5">
          <dt className="kicker text-ink-500">Chunks</dt>
          <dd className="mt-1 font-display text-2xl leading-none text-ink">
            {audit.source_chunks.length}
          </dd>
        </div>
        <div className="rounded-sm border border-ink/15 bg-paper-100/70 px-3 py-2.5">
          <dt className="kicker text-ink-500">Claims</dt>
          <dd className="mt-1 font-display text-2xl leading-none text-ink">
            {audit.claims.length}
          </dd>
        </div>
        <div className="rounded-sm border border-ink/15 bg-paper-100/70 px-3 py-2.5">
          <dt className="kicker text-ink-500">Proven</dt>
          <dd className="mt-1 font-display text-2xl leading-none text-moss-dark">
            {provenClaims}
            <span className="ml-1 font-mono text-[11px] font-normal text-ink-400">
              / {audit.claims.length}
            </span>
          </dd>
        </div>
      </dl>

      {issueCount > 0 ? (
        <section className="mt-5" aria-labelledby="evidence-flags-heading">
          <div className="flex items-center gap-2">
            <h3
              id="evidence-flags-heading"
              className="kicker text-redline-dark"
            >
              Validation flags ({issueCount})
            </h3>
            <span className="h-px flex-1 bg-ink/10" aria-hidden="true" />
          </div>
          <ValidationIssueList
            issues={audit.validation_issues}
            className="mt-2"
          />
        </section>
      ) : (
        <p className="mt-5 rounded-sm border border-moss/25 bg-moss-light px-3 py-2 text-xs text-moss-dark">
          No issues.
        </p>
      )}

      <section className="mt-6" aria-labelledby="source-record-heading">
        <div className="flex flex-wrap items-center gap-2 border-b border-ink/15 pb-2">
          <h3
            id="source-record-heading"
            className="font-display text-xl text-ink"
          >
            Sources
          </h3>
        </div>

        {audit.source_chunks.length === 0 ? (
          <p className="mt-4 rounded-sm border border-dashed border-ink/25 bg-paper-100/50 px-3 py-4 text-sm text-ink-600">
            No sources.
          </p>
        ) : (
          <div className="mt-4 space-y-5">
            {ROLE_GROUPS.map((group) => {
              const chunks = chunksByRole[group.role];
              return (
                <div key={group.role}>
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge tone={group.tone}>{group.title}</Badge>
                    <span className="font-mono text-[10px] uppercase tracking-[0.1em] text-ink-400">
                      {chunks.length} chunk{chunks.length === 1 ? "" : "s"}
                    </span>
                  </div>
                  {chunks.length === 0 ? (
                    <p className="mt-2 rounded-sm border border-dashed border-ink/20 px-3 py-2.5 text-xs text-ink-500">
                      No {group.title.toLowerCase()} sources.
                    </p>
                  ) : (
                    <div className="mt-2 space-y-2">
                      {chunks.map((chunk) => (
                        <ChunkCard
                          key={chunk.id}
                          audit={audit}
                          chunk={chunk}
                          quotes={quotesByChunk.get(chunk.id) ?? []}
                          claims={claimsByChunk.get(chunk.id) ?? []}
                        />
                      ))}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </section>

      <section className="mt-7" aria-labelledby="claims-heading">
        <div className="flex flex-wrap items-center gap-2 border-b border-ink/15 pb-2">
          <h3 id="claims-heading" className="font-display text-xl text-ink">
            Claims
          </h3>
          <span className="kicker text-ink-400">{audit.claims.length}</span>
        </div>
        {audit.claims.length === 0 ? (
          <p className="mt-3 rounded-sm border border-dashed border-ink/20 px-3 py-2.5 text-sm text-ink-500">
            No claims.
          </p>
        ) : (
          <ul className="mt-3 space-y-3">
            {audit.claims.map((claim) => (
              <li
                key={claim.id}
                className="rounded-sm border border-ink/15 bg-paper-50 p-3.5"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone={PROOF_TONES[claim.proof_level]}>
                    {claim.proof_level}
                  </Badge>
                  <Badge tone="neutral">{humanize(claim.category)}</Badge>
                  <span className="ml-auto font-mono text-[10px] text-ink-400">
                    {claim.id} → {claim.source_chunk_id}
                  </span>
                </div>
                <p className="mt-2 text-sm font-medium leading-snug text-ink">
                  {claim.text}
                </p>
                {claim.exact_quote ? (
                  <blockquote className="mt-2 border-l-2 border-redline bg-paper-100/70 px-3 py-2 text-sm italic leading-relaxed text-ink-700">
                    “{claim.exact_quote}”
                  </blockquote>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </section>
    </section>
  );
}
