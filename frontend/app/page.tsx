"use client";

import { useEffect, useRef, useState } from "react";
import EvidencePane from "@/components/EvidencePane";
import FinalBrief from "@/components/FinalBrief";
import Gate1DecisionPane from "@/components/Gate1DecisionPane";
import Gate2Pane from "@/components/Gate2Pane";
import InputForm from "@/components/InputForm";
import ProgressBar from "@/components/ProgressBar";
import { Badge, ErrorBanner, Spinner } from "@/components/ui";
import {
  ApiError,
  advanceAudit,
  createAudit,
  createDemoAudit,
  describeError,
  getAudit,
  listAudits,
  patchGap,
  submitGate2Decision,
} from "@/lib/api";
import type {
  Audit,
  AuditState,
  CreateAuditRequest,
  GapTriageUpdateRequest,
} from "@/lib/types";
import { shortId } from "@/lib/utils";

const STORAGE_KEY = "redline-gtm.active-audit-id";

function readStoredAuditId(): string | null {
  try {
    return window.localStorage.getItem(STORAGE_KEY);
  } catch {
    return null;
  }
}

function writeStoredAuditId(auditId: string | null): void {
  try {
    if (auditId) {
      window.localStorage.setItem(STORAGE_KEY, auditId);
    } else {
      window.localStorage.removeItem(STORAGE_KEY);
    }
  } catch {
    // Storage can be unavailable (private mode); the app still works in-session.
  }
}

function AuditContext({ audit }: { audit: Audit }) {
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
      <Badge tone="ink">{audit.startup_name || "Startup"}</Badge>
      {audit.competitor_names.length > 0 ? (
        <span className="font-mono text-[11px] uppercase tracking-[0.08em] text-ink-600">
          vs {audit.competitor_names.join(" · ")}
        </span>
      ) : null}
      {audit.is_demo ? <Badge tone="outline">Sample</Badge> : null}
      <span className="font-mono text-[10px] uppercase tracking-[0.1em] text-ink-400">
        Audit {shortId(audit.audit_id, 14)}
      </span>
    </div>
  );
}

export default function HomePage() {
  const [audit, setAudit] = useState<Audit | null>(null);
  const [audits, setAudits] = useState<AuditState[]>([]);
  const [booting, setBooting] = useState(true);
  const [listLoading, setListLoading] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const busyRef = useRef(false);

  function beginBusy(key: string): boolean {
    if (busyRef.current) return false;
    busyRef.current = true;
    setBusy(key);
    setError(null);
    return true;
  }

  function endBusy(): void {
    busyRef.current = false;
    setBusy(null);
  }

  function applyAudit(next: Audit): void {
    setAudit(next);
    writeStoredAuditId(next.audit_id);
  }

  async function refreshAudits(): Promise<void> {
    setListLoading(true);
    try {
      const list = await listAudits();
      setAudits(list);
    } catch (refreshError) {
      setError(describeError(refreshError));
    } finally {
      setListLoading(false);
    }
  }

  useEffect(() => {
    let cancelled = false;

    async function boot() {
      setBooting(true);
      setListLoading(true);
      let firstError: string | null = null;

      let list: AuditState[] = [];
      try {
        list = await listAudits();
      } catch (bootError) {
        firstError = describeError(bootError);
      }

      let restored: Audit | null = null;
      const storedId = readStoredAuditId();
      if (storedId) {
        try {
          restored = await getAudit(storedId);
        } catch (restoreError) {
          if (restoreError instanceof ApiError && restoreError.status === 404) {
            writeStoredAuditId(null);
          } else if (!firstError) {
            firstError = describeError(restoreError);
          }
        }
      }

      if (cancelled) return;
      setAudits(list);
      if (restored) setAudit(restored);
      if (firstError) setError(firstError);
      setBooting(false);
      setListLoading(false);
    }

    void boot();
    return () => {
      cancelled = true;
    };
  }, []);

  async function handleCreate(payload: CreateAuditRequest): Promise<void> {
    if (!beginBusy("create")) return;
    try {
      const created = await createAudit(payload);
      applyAudit(created);
      void refreshAudits();
    } catch (createError) {
      setError(describeError(createError));
    } finally {
      endBusy();
    }
  }

  async function handleDemo(): Promise<void> {
    if (!beginBusy("demo")) return;
    try {
      const created = await createDemoAudit();
      applyAudit(created);
      void refreshAudits();
    } catch (demoError) {
      setError(describeError(demoError));
    } finally {
      endBusy();
    }
  }

  async function handleSelectAudit(auditId: string): Promise<void> {
    if (!beginBusy(`select:${auditId}`)) return;
    try {
      const loaded = await getAudit(auditId);
      applyAudit(loaded);
    } catch (selectError) {
      setError(describeError(selectError));
    } finally {
      endBusy();
    }
  }

  async function handleReloadAudit(): Promise<void> {
    if (!audit || !beginBusy("reload")) return;
    const auditId = audit.audit_id;
    try {
      const loaded = await getAudit(auditId);
      applyAudit(loaded);
    } catch (reloadError) {
      setError(describeError(reloadError));
    } finally {
      endBusy();
    }
  }

  async function handlePatchGap(
    gapId: string,
    patch: GapTriageUpdateRequest,
  ): Promise<boolean> {
    if (!audit || !beginBusy(`gap:${gapId}`)) return false;
    try {
      const response = await patchGap(audit.audit_id, gapId, patch);
      applyAudit(response.audit);
      return true;
    } catch (patchError) {
      setError(describeError(patchError));
      return false;
    } finally {
      endBusy();
    }
  }

  async function handleAdvance(): Promise<void> {
    if (!audit || !beginBusy("advance")) return;
    try {
      const updated = await advanceAudit(audit.audit_id, "gate2");
      applyAudit(updated);
    } catch (advanceError) {
      setError(describeError(advanceError));
    } finally {
      endBusy();
    }
  }

  async function handleGate2Decision(
    selectedAngleId: string,
    rationale: string,
  ): Promise<void> {
    if (!audit || !beginBusy("gate2")) return;
    try {
      const response = await submitGate2Decision(
        audit.audit_id,
        selectedAngleId,
        rationale,
      );
      applyAudit(response.audit);
      if (response.approved) {
        void refreshAudits();
      }
    } catch (gateError) {
      setError(describeError(gateError));
    } finally {
      endBusy();
    }
  }

  function handleStartNew(): void {
    if (busyRef.current) return;
    setAudit(null);
    setError(null);
    writeStoredAuditId(null);
    void refreshAudits();
  }

  const stage = audit?.stage ?? "input";
  const selectingAuditId =
    busy && busy.startsWith("select:") ? busy.slice("select:".length) : null;

  return (
    <div className="flex min-h-screen flex-col">
      <header className="border-b-4 border-redline bg-ink text-paper-100">
        <div className="mx-auto flex max-w-[1500px] flex-wrap items-center gap-4 px-4 py-3.5 sm:px-6 lg:px-8">
          <button
            type="button"
            onClick={handleStartNew}
            disabled={busy !== null}
            aria-label="Redline GTM — back to audit input"
            className="flex items-center gap-3 rounded-sm text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-redline-light focus-visible:ring-offset-2 focus-visible:ring-offset-ink disabled:cursor-wait"
          >
            <span
              aria-hidden="true"
              className="flex h-9 w-9 items-center justify-center border-2 border-paper-50 bg-redline font-display text-lg font-bold leading-none text-paper-50"
            >
              R
            </span>
            <span className="block font-display text-xl leading-none tracking-[0.02em] text-paper-50">
              Redline <span className="text-redline-light">GTM</span>
            </span>
          </button>

          <div className="ml-auto flex flex-wrap items-center gap-2">
            {audit ? (
              <>
                <span className="hidden max-w-[16rem] truncate font-mono text-[10px] uppercase tracking-[0.1em] text-paper-200 sm:inline">
                  {audit.startup_name || "Untitled audit"}
                  {audit.is_demo ? " · sample" : ""}
                </span>
                <button
                  type="button"
                  onClick={handleStartNew}
                  disabled={busy !== null}
                  className="inline-flex items-center rounded-sm border border-paper/35 px-2.5 py-1 text-xs font-semibold text-paper-50 transition-colors hover:bg-paper/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-redline-light focus-visible:ring-offset-2 focus-visible:ring-offset-ink disabled:cursor-wait disabled:opacity-50"
                >
                  All audits
                </button>
              </>
            ) : null}
          </div>
        </div>
      </header>

      <ProgressBar stage={stage} />

      <main className="mx-auto w-full max-w-[1500px] flex-1 px-4 py-6 sm:px-6 sm:py-8 lg:px-8">
        {booting ? (
          <div className="flex items-center gap-3 border border-ink/15 bg-paper-50 p-6 shadow-paper">
            <Spinner
              className="h-5 w-5 flex-none text-redline"
              label="Loading audits"
            />
            <p className="text-sm text-ink-700">Loading…</p>
          </div>
        ) : !audit || audit.stage === "input" ? (
          <InputForm
            busyAction={busy}
            audits={audits}
            auditsLoading={listLoading}
            selectingAuditId={selectingAuditId}
            onCreate={handleCreate}
            onDemo={() => {
              void handleDemo();
            }}
            onSelectAudit={(auditId) => {
              void handleSelectAudit(auditId);
            }}
            onRefreshAudits={() => {
              void refreshAudits();
            }}
          />
        ) : audit.stage === "gate1" ? (
          <div key={`${audit.audit_id}:gate1`} className="space-y-6">
            <header className="flex flex-wrap items-center justify-between gap-3 border-b border-ink/15 pb-4">
              <h1 className="font-display text-2xl text-ink">Evidence triage</h1>
              <AuditContext audit={audit} />
            </header>
            <div className="grid items-start gap-6 lg:grid-cols-12">
              <div className="lg:col-span-6">
                <EvidencePane audit={audit} />
              </div>
              <div className="lg:col-span-6">
                <Gate1DecisionPane
                  audit={audit}
                  busy={busy}
                  onPatchGap={handlePatchGap}
                  onAdvance={() => {
                    void handleAdvance();
                  }}
                />
              </div>
            </div>
          </div>
        ) : audit.stage === "gate2" ? (
          <div key={`${audit.audit_id}:gate2`} className="space-y-6">
            <header className="flex flex-wrap items-center justify-between gap-3 border-b border-ink/15 pb-4">
              <h1 className="font-display text-2xl text-ink">Positioning</h1>
              <AuditContext audit={audit} />
            </header>
            <Gate2Pane
              audit={audit}
              busy={busy}
              onSubmitDecision={handleGate2Decision}
            />
          </div>
        ) : (
          <FinalBrief
            key={`${audit.audit_id}:final`}
            audit={audit}
            busy={busy}
            onStartNew={handleStartNew}
            onReloadDemo={() => {
              void handleDemo();
            }}
            onReloadAudit={() => {
              void handleReloadAudit();
            }}
          />
        )}
      </main>

      <footer className="mt-8 border-t border-ink/15 bg-paper-100/70">
        <div className="mx-auto flex max-w-[1500px] items-center justify-between gap-2 px-4 py-3 font-mono text-[10px] uppercase tracking-[0.12em] text-ink-500 sm:px-6 lg:px-8">
          <span>Redline GTM</span>
        </div>
      </footer>

      {/* Always-visible error toast so failures near the bottom of long panes are never missed. */}
      {error ? (
        <div className="pointer-events-none fixed inset-x-0 bottom-4 z-50 flex justify-center px-4">
          <div className="pointer-events-auto w-full max-w-2xl">
            <ErrorBanner
              message={error}
              onDismiss={() => setError(null)}
              className="max-h-[45vh] overflow-y-auto border border-redline/50 bg-redline-wash shadow-stamp"
            />
          </div>
        </div>
      ) : null}
    </div>
  );
}
