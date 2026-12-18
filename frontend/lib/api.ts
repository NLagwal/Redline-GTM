import type {
  Audit,
  AuditHistoryResponse,
  AuditListResponse,
  CreateAuditRequest,
  CreateAuditResponse,
  ExportFormat,
  ExportResponse,
  GapTriageUpdateRequest,
  GapTriageUpdateResponse,
  Gate2DecisionResponse,
} from "./types";

const configuredBase = process.env.NEXT_PUBLIC_API_BASE_URL;
export const API_BASE_URL = (
  configuredBase && configuredBase.trim()
    ? configuredBase.trim()
    : "http://localhost:8000"
).replace(/\/+$/, "");

export class ApiError extends Error {
  readonly status: number;
  readonly payload: unknown;

  constructor(message: string, status: number, payload: unknown = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.payload = payload;
  }
}

interface ValidationDetailItem {
  loc?: Array<string | number>;
  msg?: string;
  type?: string;
}

function formatDetail(detail: unknown, fallback: string): string {
  if (typeof detail === "string" && detail.trim()) {
    return detail;
  }
  if (Array.isArray(detail)) {
    const parts = detail.map((item) => {
      if (typeof item === "string") return item;
      if (item && typeof item === "object") {
        const entry = item as ValidationDetailItem;
        const loc = Array.isArray(entry.loc)
          ? entry.loc
              .filter((segment) => segment !== "body")
              .map(String)
              .join(".")
          : "";
        const msg =
          typeof entry.msg === "string" ? entry.msg : JSON.stringify(item);
        return loc ? `${loc}: ${msg}` : msg;
      }
      return String(item);
    });
    return parts.filter(Boolean).join(" · ") || fallback;
  }
  if (detail && typeof detail === "object") {
    const message = (detail as { message?: unknown }).message;
    if (typeof message === "string" && message.trim()) return message;
    try {
      return JSON.stringify(detail);
    } catch {
      return fallback;
    }
  }
  return fallback;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      headers: {
        Accept: "application/json",
        ...(init.body ? { "Content-Type": "application/json" } : {}),
        ...(init.headers ?? {}),
      },
      cache: "no-store",
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw error;
    }
    throw new ApiError("Connection failed.", 0);
  }

  const raw = await response.text();
  let payload: unknown = null;
  if (raw) {
    try {
      payload = JSON.parse(raw);
    } catch {
      payload = raw;
    }
  }

  if (!response.ok) {
    let message =
      typeof payload === "string" && payload.trim()
        ? payload
        : `Request failed (${response.status}).`;
    if (
      payload &&
      typeof payload === "object" &&
      "detail" in payload
    ) {
      message = formatDetail(
        (payload as { detail: unknown }).detail,
        message,
      );
    }
    throw new ApiError(message, response.status, payload);
  }

  if (payload === null) {
    throw new ApiError("Empty response.", response.status);
  }
  return payload as T;
}

export function describeError(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return "Request failed.";
}

function auditPath(auditId: string, suffix = ""): string {
  return `/api/audits/${encodeURIComponent(auditId)}${suffix}`;
}

export async function createAudit(payload: CreateAuditRequest): Promise<Audit> {
  const response = await request<CreateAuditResponse>("/api/audits", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return response.audit;
}

export async function createDemoAudit(): Promise<Audit> {
  const response = await request<CreateAuditResponse>("/api/audits/demo", {
    method: "POST",
  });
  return response.audit;
}

export async function listAudits(): Promise<AuditListResponse["audits"]> {
  const response = await request<AuditListResponse>("/api/audits");
  return response.audits;
}

export async function getAudit(auditId: string): Promise<Audit> {
  return request<Audit>(auditPath(auditId));
}

export async function patchGap(
  auditId: string,
  gapId: string,
  patch: GapTriageUpdateRequest,
): Promise<GapTriageUpdateResponse> {
  return request<GapTriageUpdateResponse>(
    auditPath(auditId, `/gaps/${encodeURIComponent(gapId)}`),
    {
      method: "PATCH",
      body: JSON.stringify(patch),
    },
  );
}

export async function advanceAudit(
  auditId: string,
  requestedStage: "gate1" | "gate2" | "final",
): Promise<Audit> {
  return request<Audit>(auditPath(auditId, "/advance"), {
    method: "POST",
    body: JSON.stringify({ requested_stage: requestedStage }),
  });
}

export async function submitGate2Decision(
  auditId: string,
  selectedAngleId: string,
  rationale: string,
): Promise<Gate2DecisionResponse> {
  return request<Gate2DecisionResponse>(auditPath(auditId, "/gate2/decision"), {
    method: "POST",
    body: JSON.stringify({
      selected_angle_id: selectedAngleId,
      rationale,
    }),
  });
}

export async function getAuditHistory(
  auditId: string,
): Promise<AuditHistoryResponse> {
  return request<AuditHistoryResponse>(auditPath(auditId, "/history"));
}

export async function exportAudit(
  auditId: string,
  format: ExportFormat,
): Promise<ExportResponse> {
  return request<ExportResponse>(
    auditPath(auditId, `/export?format=${encodeURIComponent(format)}`),
  );
}
