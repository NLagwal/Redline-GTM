"use client";

import { useState, type FormEvent } from "react";
import type {
  AuditState,
  CreateAuditRequest,
  PageType,
  SourceInputPayload,
  SourceRole,
} from "@/lib/types";
import { normalizeUrl } from "@/lib/utils";
import AuditList from "./AuditList";
import { Button, Spinner } from "./ui";

type Mode = "url" | "text";

interface CompetitorDraft {
  name: string;
  mode: Mode;
  value: string;
}

interface VocDraft {
  name: string;
  mode: Mode;
  value: string;
}

const MIN_COMPETITORS = 2;
const MAX_COMPETITORS = 3;
const MAX_VOC_SOURCES = 4;

const COMPETITOR_NAME_PLACEHOLDERS = [
  "e.g. Salesforce",
  "e.g. Pipedrive",
  "e.g. HubSpot",
];

const COMPETITOR_URL_PLACEHOLDERS = [
  "https://www.salesforce.com/sales/pricing/",
  "https://www.pipedrive.com/en/pricing",
  "https://www.hubspot.com/pricing/crm",
];

const SAMPLE_DATA = {
  startupName: "Linear",
  startupUrl: "https://linear.app",
  competitors: [
    { name: "Pipedrive", url: "https://www.pipedrive.com/en/pricing" },
    { name: "Salesforce", url: "https://www.salesforce.com/sales/pricing/" },
  ],
  voc: [
    {
      name: "VoC",
      text: "Pipedrive is easy to set up at first, but custom reporting and automation get clunky fast once your team grows past 10 reps. Salesforce covers everything, yet the admin overhead and add-on pricing make it overkill for a small startup.",
    },
  ],
};

function emptyCompetitor(): CompetitorDraft {
  return { name: "", mode: "url", value: "" };
}

function emptyVoc(): VocDraft {
  return { name: "", mode: "url", value: "" };
}

function isValidHttpUrl(value: string): boolean {
  try {
    const parsed = new URL(normalizeUrl(value));
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      return false;
    }
    return (
      parsed.hostname === "localhost" ||
      parsed.hostname.includes(".") ||
      parsed.hostname.startsWith("[")
    );
  } catch {
    return false;
  }
}

function buildSourcePayload(
  role: SourceRole,
  name: string,
  mode: Mode,
  value: string,
  pageType: PageType,
): SourceInputPayload {
  const payload: SourceInputPayload = { role, page_type: pageType };
  const trimmedName = name.trim();
  if (trimmedName) payload.name = trimmedName;
  const trimmedValue = value.trim();
  if (mode === "url") {
    payload.source_url = normalizeUrl(trimmedValue);
  } else {
    payload.raw_text = trimmedValue;
  }
  return payload;
}

function ModeToggle({
  groupName,
  value,
  onChange,
}: {
  groupName: string;
  value: Mode;
  onChange: (mode: Mode) => void;
}) {
  return (
    <fieldset className="min-w-0">
      <legend className="sr-only">Source input type</legend>
      <div className="inline-flex rounded-sm border border-ink/25 bg-paper-100 p-0.5">
        {(["url", "text"] as const).map((option) => (
          <label key={option} className="cursor-pointer">
            <input
              type="radio"
              name={groupName}
              value={option}
              checked={value === option}
              onChange={() => onChange(option)}
              className="peer sr-only"
            />
            <span className="block rounded-sm px-2.5 py-1 font-mono text-[11px] font-semibold uppercase tracking-[0.1em] text-ink-600 peer-checked:bg-ink peer-checked:text-paper-50 peer-focus-visible:ring-2 peer-focus-visible:ring-redline peer-focus-visible:ring-offset-1">
              {option === "url" ? "URL" : "Paste text"}
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

export default function InputForm({
  busyAction,
  audits,
  auditsLoading,
  selectingAuditId,
  onCreate,
  onDemo,
  onSelectAudit,
  onRefreshAudits,
}: {
  busyAction: string | null;
  audits: AuditState[];
  auditsLoading: boolean;
  selectingAuditId: string | null;
  onCreate: (payload: CreateAuditRequest) => Promise<void>;
  onDemo: () => void;
  onSelectAudit: (auditId: string) => void;
  onRefreshAudits: () => void;
}) {
  const [startupName, setStartupName] = useState("");
  const [startupMode, setStartupMode] = useState<Mode>("url");
  const [startupValue, setStartupValue] = useState("");
  const [competitors, setCompetitors] = useState<CompetitorDraft[]>([
    emptyCompetitor(),
    emptyCompetitor(),
  ]);
  const [vocSources, setVocSources] = useState<VocDraft[]>([]);
  const [errors, setErrors] = useState<string[]>([]);

  const isCreating = busyAction === "create";
  const isDemoLoading = busyAction === "demo";
  const isLocked = busyAction !== null;

  function updateCompetitor(index: number, patch: Partial<CompetitorDraft>) {
    setCompetitors((current) =>
      current.map((item, itemIndex) =>
        itemIndex === index ? { ...item, ...patch } : item,
      ),
    );
  }

  function updateVoc(index: number, patch: Partial<VocDraft>) {
    setVocSources((current) =>
      current.map((item, itemIndex) =>
        itemIndex === index ? { ...item, ...patch } : item,
      ),
    );
  }

  function validate(): string[] {
    const found: string[] = [];

    if (!startupName.trim()) {
      found.push("Startup name is required.");
    }
    if (!startupValue.trim()) {
      found.push(
        startupMode === "url"
          ? "Startup URL is required."
          : "Startup source text is required.",
      );
    } else if (startupMode === "url" && !isValidHttpUrl(startupValue)) {
      found.push("Startup URL is invalid.");
    }

    competitors.forEach((competitor, index) => {
      const label = `Competitor ${index + 1}`;
      if (!competitor.name.trim()) {
        found.push(`${label}: name is required.`);
      }
      if (!competitor.value.trim()) {
        found.push(
          competitor.mode === "url"
            ? `${label}: URL is required.`
            : `${label}: competitor source text is required.`,
        );
      } else if (
        competitor.mode === "url" &&
        !isValidHttpUrl(competitor.value)
      ) {
        found.push(`${label}: URL is invalid.`);
      }
    });

    vocSources.forEach((source, index) => {
      const label = `VoC source ${index + 1}`;
      if (!source.value.trim()) {
        found.push(
          source.mode === "url"
            ? `${label}: URL is required.`
            : `${label}: review or call notes text is required.`,
        );
      } else if (source.mode === "url" && !isValidHttpUrl(source.value)) {
        found.push(`${label}: URL is invalid.`);
      }
    });

    return found;
  }

  function handleLoadSampleData() {
    if (isLocked) return;
    setStartupName(SAMPLE_DATA.startupName);
    setStartupMode("url");
    setStartupValue(SAMPLE_DATA.startupUrl);
    setCompetitors(
      SAMPLE_DATA.competitors.map((competitor) => ({
        name: competitor.name,
        mode: "url" as Mode,
        value: competitor.url,
      })),
    );
    setVocSources(
      SAMPLE_DATA.voc.map((source) => ({
        name: source.name,
        mode: "text" as Mode,
        value: source.text,
      })),
    );
    setErrors([]);
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isLocked) return;

    const found = validate();
    setErrors(found);
    if (found.length > 0) return;

    const payload: CreateAuditRequest = {
      startup: buildSourcePayload(
        "startup",
        startupName,
        startupMode,
        startupValue,
        "landing",
      ),
      competitors: competitors.map((competitor) =>
        buildSourcePayload(
          "competitor",
          competitor.name,
          competitor.mode,
          competitor.value,
          "landing",
        ),
      ),
      voc_sources: vocSources.map((source) =>
        buildSourcePayload(
          "voc",
          source.name,
          source.mode,
          source.value,
          "reviews",
        ),
      ),
    };

    await onCreate(payload);
  }

  return (
    <div className="mx-auto w-full max-w-3xl space-y-4">
      <section className="flex flex-wrap items-center justify-between gap-2 rounded-sm border border-ink/15 bg-paper-50 px-3 py-2">
        <span className="font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-ink-500">
          Samples
        </span>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="secondary"
            size="sm"
            onClick={handleLoadSampleData}
            disabled={isLocked}
          >
            Load sample data
          </Button>
          <Button
            variant="primary"
            size="sm"
            className="shadow-none"
            onClick={onDemo}
            disabled={isLocked}
          >
            {isDemoLoading ? (
              <>
                <Spinner label="Loading sample audit" />
                Loading…
              </>
            ) : (
              "Load sample audit"
            )}
          </Button>
        </div>
      </section>

      <form
        onSubmit={handleSubmit}
        noValidate
        aria-label="Create a new audit"
        className="rounded-sm border border-ink/15 bg-paper-50 shadow-paper"
      >
        <div className="border-b border-ink/10 px-4 py-3">
          <h1 className="font-display text-xl text-ink">New audit</h1>
        </div>

        <fieldset disabled={isLocked} className="min-w-0 space-y-5 px-4 py-4 sm:px-5">
            <legend className="sr-only">Audit sources</legend>

            <div className="space-y-3">
              <h3 className="font-display text-lg text-ink">Startup</h3>
              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <label
                    htmlFor="startup-name"
                    className="mb-1.5 block font-mono text-[11px] font-semibold uppercase tracking-[0.1em] text-ink-600"
                  >
                    Name
                  </label>
                  <input
                    id="startup-name"
                    name="startup-name"
                    type="text"
                    autoComplete="organization"
                    required
                    value={startupName}
                    onChange={(event) => setStartupName(event.target.value)}
                    placeholder="e.g. Cadence CRM"
                    className="field"
                  />
                </div>
                <div>
                  <span className="mb-1.5 block font-mono text-[11px] font-semibold uppercase tracking-[0.1em] text-ink-600">
                    Source input
                  </span>
                  <ModeToggle
                    groupName="startup-mode"
                    value={startupMode}
                    onChange={setStartupMode}
                  />
                </div>
              </div>
              <div>
                <label
                  htmlFor="startup-source"
                  className="mb-1.5 block font-mono text-[11px] font-semibold uppercase tracking-[0.1em] text-ink-600"
                >
                  {startupMode === "url" ? "Landing page URL" : "Landing page text"}
                </label>
                {startupMode === "url" ? (
                  <input
                    id="startup-source"
                    name="startup-source"
                    type="url"
                    inputMode="url"
                    required
                    value={startupValue}
                    onChange={(event) => setStartupValue(event.target.value)}
                    placeholder="https://www.yourstartup.com/pricing"
                    className="field"
                  />
                ) : (
                  <textarea
                    id="startup-source"
                    name="startup-source"
                    required
                    rows={5}
                    value={startupValue}
                    onChange={(event) => setStartupValue(event.target.value)}
                    placeholder="Paste landing page text…"
                    className="field resize-y"
                  />
                )}
              </div>
            </div>

            <div className="space-y-3 border-t border-ink/10 pt-5">
              <div className="flex flex-wrap items-baseline justify-between gap-3">
                <h3 className="font-display text-lg text-ink">Competitors</h3>
                <span className="kicker text-ink-400">
                  2–3 required · {competitors.length} added
                </span>
              </div>

              <div className="grid gap-3 sm:grid-cols-2">
                {competitors.map((competitor, index) => (
                  <div
                    key={index}
                    className="rounded-sm border border-ink/15 bg-paper-50 p-3"
                  >
                    <div className="mb-2 flex items-center justify-between gap-2">
                      <span className="font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-ink-500">
                        Competitor {String(index + 1).padStart(2, "0")}
                      </span>
                      {competitors.length > MIN_COMPETITORS ? (
                        <Button
                          variant="ghost"
                          size="sm"
                          className="px-1.5 py-0.5"
                          onClick={() =>
                            setCompetitors((current) =>
                              current.filter(
                                (_, itemIndex) => itemIndex !== index,
                              ),
                            )
                          }
                          aria-label={`Remove competitor ${index + 1}`}
                        >
                          Remove
                        </Button>
                      ) : null}
                    </div>
                    <div>
                      <label
                        htmlFor={`competitor-name-${index}`}
                        className="mb-1 block font-mono text-[10px] font-semibold uppercase tracking-[0.1em] text-ink-600"
                      >
                        Name
                      </label>
                      <input
                        id={`competitor-name-${index}`}
                        type="text"
                        required
                        value={competitor.name}
                        onChange={(event) =>
                          updateCompetitor(index, {
                            name: event.target.value,
                          })
                        }
                        placeholder={
                          COMPETITOR_NAME_PLACEHOLDERS[index] ??
                          "e.g. Competitor"
                        }
                        className="field"
                      />
                    </div>
                    <div className="mt-3">
                      <div className="mb-1 flex items-center justify-between gap-2">
                        <label
                          htmlFor={`competitor-source-${index}`}
                          className="font-mono text-[10px] font-semibold uppercase tracking-[0.1em] text-ink-600"
                        >
                          {competitor.mode === "url" ? "Page URL" : "Page text"}
                        </label>
                        <ModeToggle
                          groupName={`competitor-mode-${index}`}
                          value={competitor.mode}
                          onChange={(mode) =>
                            updateCompetitor(index, { mode })
                          }
                        />
                      </div>
                      {competitor.mode === "url" ? (
                        <input
                          id={`competitor-source-${index}`}
                          type="url"
                          inputMode="url"
                          required
                          value={competitor.value}
                          onChange={(event) =>
                            updateCompetitor(index, {
                              value: event.target.value,
                            })
                          }
                          placeholder={
                            COMPETITOR_URL_PLACEHOLDERS[index] ??
                            "https://www.competitor.com/pricing"
                          }
                          className="field"
                        />
                      ) : (
                        <textarea
                          id={`competitor-source-${index}`}
                          required
                          rows={4}
                          value={competitor.value}
                          onChange={(event) =>
                            updateCompetitor(index, {
                              value: event.target.value,
                            })
                          }
                          placeholder="Paste page text…"
                          className="field resize-y"
                        />
                      )}
                    </div>
                  </div>
                ))}
              </div>

              {competitors.length < MAX_COMPETITORS ? (
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() =>
                    setCompetitors((current) => [
                      ...current,
                      emptyCompetitor(),
                    ])
                  }
                >
                  + Add competitor
                </Button>
              ) : null}
            </div>

            <div className="space-y-3 border-t border-ink/10 pt-5">
              <h3 className="font-display text-lg text-ink">
                VoC{" "}
                <span className="ml-1 font-sans text-xs font-normal text-ink-500">
                  optional
                </span>
              </h3>

              {vocSources.map((source, index) => (
                <div
                  key={index}
                  className="rounded-sm border border-ink/15 bg-paper-50 p-3"
                >
                  <div className="mb-3 flex items-center justify-between gap-2">
                    <span className="font-mono text-[11px] font-semibold uppercase tracking-[0.12em] text-ink-500">
                      VoC source {String(index + 1).padStart(2, "0")}
                    </span>
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() =>
                        setVocSources((current) =>
                          current.filter(
                            (_, itemIndex) => itemIndex !== index,
                          ),
                        )
                      }
                      aria-label={`Remove VoC source ${index + 1}`}
                    >
                      Remove
                    </Button>
                  </div>
                  <div className="grid gap-3 sm:grid-cols-[1fr_auto] sm:items-end">
                    <div>
                      <label
                        htmlFor={`voc-name-${index}`}
                        className="mb-1.5 block font-mono text-[11px] font-semibold uppercase tracking-[0.1em] text-ink-600"
                      >
                        Label
                      </label>
                      <input
                        id={`voc-name-${index}`}
                        type="text"
                        value={source.name}
                        onChange={(event) =>
                          updateVoc(index, { name: event.target.value })
                        }
                        placeholder="e.g. G2 reviews"
                        className="field"
                      />
                    </div>
                    <div>
                      <span className="mb-1.5 block font-mono text-[11px] font-semibold uppercase tracking-[0.1em] text-ink-600">
                        Source input
                      </span>
                      <ModeToggle
                        groupName={`voc-mode-${index}`}
                        value={source.mode}
                        onChange={(mode) => updateVoc(index, { mode })}
                      />
                    </div>
                  </div>
                  <div className="mt-3">
                    <label
                      htmlFor={`voc-source-${index}`}
                      className="mb-1.5 block font-mono text-[11px] font-semibold uppercase tracking-[0.1em] text-ink-600"
                    >
                      {source.mode === "url" ? "Page URL" : "Page text"}
                    </label>
                    {source.mode === "url" ? (
                      <input
                        id={`voc-source-${index}`}
                        type="url"
                        inputMode="url"
                        required
                        value={source.value}
                        onChange={(event) =>
                          updateVoc(index, { value: event.target.value })
                        }
                        placeholder="https://www.g2.com/products/acme-crm/reviews"
                        className="field"
                      />
                    ) : (
                      <textarea
                        id={`voc-source-${index}`}
                        required
                        rows={4}
                        value={source.value}
                        onChange={(event) =>
                          updateVoc(index, { value: event.target.value })
                        }
                        placeholder="Paste reviews or call notes…"
                        className="field resize-y"
                      />
                    )}
                  </div>
                </div>
              ))}

              {vocSources.length < MAX_VOC_SOURCES ? (
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() =>
                    setVocSources((current) => [...current, emptyVoc()])
                  }
                >
                  + Add VoC source
                </Button>
              ) : null}
            </div>

            {errors.length > 0 ? (
              <div
                role="alert"
                className="rounded-sm border border-redline/40 border-l-4 border-l-redline bg-redline-wash px-3 py-2.5 text-sm text-redline-dark"
              >
                <p className="font-semibold">Errors</p>
                <ul className="mt-1.5 list-disc space-y-1 pl-5">
                  {errors.map((message) => (
                    <li key={message}>{message}</li>
                  ))}
                </ul>
              </div>
            ) : null}

            <div className="flex flex-wrap items-center gap-4 border-t border-ink/10 pt-4">
              <Button
                type="submit"
                variant="primary"
                size="lg"
                disabled={isLocked}
              >
                {isCreating ? (
                  <>
                    <Spinner label="Running audit" />
                    Running…
                  </>
                ) : (
                  "Run audit →"
                )}
              </Button>
            </div>
        </fieldset>
      </form>

      <AuditList
        audits={audits}
        loading={auditsLoading}
        loadingId={selectingAuditId}
        onSelect={onSelectAudit}
        onRefresh={onRefreshAudits}
      />
    </div>
  );
}
