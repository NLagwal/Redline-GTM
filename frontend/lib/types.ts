export type SourceRole = "startup" | "competitor" | "voc";

export type PageType = "landing" | "pricing" | "docs" | "reviews" | "other";

export type ClaimCategory =
  | "speed"
  | "cost"
  | "compliance"
  | "roi"
  | "ux"
  | "other";

export type ProofLevel = "Proven" | "Vague" | "Unbacked";

export type GapType =
  | "commodity_noise"
  | "credibility_gap"
  | "undercut"
  | "advantage";

export type Severity = "High" | "Medium" | "Low";

export type TriageStatus = "keep" | "reject" | "pending";

export type Weight = "High" | "Medium" | "Low";

export type AuditStage = "input" | "gate1" | "gate2" | "final";

export type HeroVariantStyle = "Direct" | "Challenger" | "Proof-led";

export type ValidationSeverity = "error" | "warning" | "info";

export type ExportFormat = "markdown" | "pdf";

export interface SourceInput {
  role: SourceRole;
  source_url?: string | null;
  raw_text?: string | null;
  page_type?: PageType;
  name?: string | null;
}

/** Payload shape accepted by POST /api/audits (strict: no extra keys). */
export interface SourceInputPayload {
  role: SourceRole;
  source_url?: string;
  raw_text?: string;
  page_type?: PageType;
  name?: string;
}

export interface CreateAuditRequest {
  startup: SourceInputPayload;
  competitors: SourceInputPayload[];
  voc_sources: SourceInputPayload[];
}

export interface CreateAuditResponse {
  audit: Audit;
}

export interface SourceChunk {
  id: string;
  audit_id: string;
  role: SourceRole;
  source_url: string | null;
  page_type: PageType;
  text_snippet: string;
  captured_at: string;
}

export interface Claim {
  id: string;
  text: string;
  category: ClaimCategory;
  proof_level: ProofLevel;
  source_chunk_id: string;
  exact_quote: string;
}

export interface CompetitorGap {
  id: string;
  claim_id: string;
  competitor_name: string;
  gap_type: GapType;
  competitor_quote: string;
  source_chunk_id: string;
  severity: Severity;
  triage_status: TriageStatus;
  user_weight: Weight | null;
  founder_note: string | null;
}

export interface PositioningAngle {
  id: string;
  name: string;
  who_it_wins: string;
  required_proof: string;
  gives_up: string;
  conflicts_with: string[];
}

export interface Gate2Decision {
  selected_angle_id: string;
  rationale: string;
  coach_feedback: string | null;
  approved: boolean;
}

export interface HeroVariant {
  id: string;
  style: HeroVariantStyle;
  headline: string;
  subheadline: string;
  tied_findings: string[];
}

export interface ObjectionFAQ {
  id: string;
  objection: string;
  response: string;
  related_gap_ids: string[];
}

export interface Experiment {
  id: string;
  hypothesis: string;
  channel: string;
  sample_size: number;
  pass_threshold: number;
  fail_threshold: number;
  checklist_7_day: string[];
}

export interface AuditTrailEntry {
  timestamp: string;
  stage: AuditStage;
  event: string;
  summary: string;
  details: Record<string, unknown>;
}

export interface AuditBrief {
  audit_id: string;
  differentiation_score: number;
  proof_coverage_ratio: number;
  hero_variants: HeroVariant[];
  objection_faq: ObjectionFAQ[];
  experiments: Experiment[];
  decision_audit_trail: AuditTrailEntry[];
  bias_disclosures: string[];
}

export interface ValidationIssue {
  code: string;
  message: string;
  severity: ValidationSeverity;
  entity_type?: string | null;
  entity_id?: string | null;
  field?: string | null;
  details?: Record<string, unknown>;
  created_at: string;
}

export interface AuditState {
  audit_id: string;
  created_at: string;
  updated_at: string;
  stage: AuditStage;
  startup_name: string | null;
  competitor_names: string[];
  is_demo: boolean;
}

export interface Audit extends AuditState {
  sources: SourceInput[];
  source_chunks: SourceChunk[];
  claims: Claim[];
  competitor_gaps: CompetitorGap[];
  positioning_angles: PositioningAngle[];
  gate2_decision: Gate2Decision | null;
  differentiation_score: number | null;
  proof_coverage_ratio: number | null;
  brief: AuditBrief | null;
  validation_issues: ValidationIssue[];
}

export interface GapTriageUpdateRequest {
  triage_status?: TriageStatus;
  user_weight?: Weight | null;
  founder_note?: string | null;
}

export interface GapTriageUpdateResponse {
  audit: Audit;
  gap: CompetitorGap;
  gate1_ready: boolean;
}

export interface Gate2DecisionRequest {
  selected_angle_id: string;
  rationale: string;
}

export interface Gate2DecisionResponse {
  audit: Audit;
  decision: Gate2Decision;
  approved: boolean;
  coach_feedback: string | null;
  transitioned_to_final: boolean;
}

export interface AuditListResponse {
  audits: AuditState[];
}

export interface AuditHistoryEntry {
  history_id: number;
  audit_id: string;
  stage: AuditStage;
  event: string;
  created_at: string;
  snapshot: Audit;
}

export interface AuditHistoryResponse {
  audit_id: string;
  entries: AuditHistoryEntry[];
}

export interface ExportResponse {
  audit_id: string;
  format: ExportFormat;
  filename: string;
  markdown?: string | null;
  pdf_base64?: string | null;
  generated_at?: string;
}
