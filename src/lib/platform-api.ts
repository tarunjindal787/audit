import { API_BASE_URL } from "./scan-api";
import type { BackendEvaluationResult, BackendIssue, Evidence, GeoResult, Priority, RecommendationFix, Severity } from "./evaluation-api";

export type AuditMode = "single" | "crawl";
export type AuditStatus = "queued" | "running" | "completed" | "failed" | "interrupted";
export type ExportFormat = "json" | "csv" | "pdf";

export interface AuditSummary {
  audit_id: string;
  comparison_id?: string | null;
  target_url: string;
  domain: string;
  mode: AuditMode;
  max_pages?: number;
  status: AuditStatus;
  progress: number;
  current_stage: string | null;
  created_at: string;
  completed_at?: string | null;
  error?: { code: string; message: string } | string | null;
  overall_score?: number | null;
  geo_score?: number | null;
  scoring_config_version?: string | null;
  geo_rubric_version?: string | null;
  scan_id?: string | null;
}

export interface PageAudit {
  url: string;
  final_url?: string | null;
  scan_id: string;
  evaluation_id?: string | null;
  status: string;
  overall_score?: number | null;
  error?: string | null;
  error_code?: string | null;
  http_status?: number | null;
}

export interface SitewideIssue {
  category: string;
  check_id: string;
  title: string;
  severity: Severity;
  priority: Priority;
  affected_pages: string[];
  occurrence_count: number;
  evidence?: Evidence | null;
  fix?: RecommendationFix | null;
}

export interface WebsiteEvaluationResult {
  website_evaluation_id: string;
  root_url: string;
  status: AuditStatus;
  max_pages: number;
  pages_discovered: number;
  pages_scanned: number;
  pages_attempted?: number | null;
  pages_audited?: number | null;
  pages_failed?: number | null;
  crawl_timed_out?: boolean;
  pages: PageAudit[];
  overall_score: number | null;
  grade: string | null;
  category_scores: Record<string, number | null>;
  sitewide_issues: SitewideIssue[];
  page_specific_issues: { page_url: string; issue: BackendIssue; fix?: RecommendationFix | null }[];
  geo?: GeoResult | null;
  error?: string | null;
}

export interface AuditRecord extends AuditSummary {
  result?: BackendEvaluationResult | WebsiteEvaluationResult | null;
}

interface ComparisonStart {
  comparison_id: string;
  primary_audit_id: string;
  competitor_audit_id: string;
  created_at: string;
}

export interface DifferenceEntry {
  value: string;
  urls: string[];
}

interface DifferenceSet {
  primary_only: DifferenceEntry[];
  competitor_only: DifferenceEntry[];
}

export interface ComparisonResult extends ComparisonStart {
  primary: AuditRecord;
  competitor: AuditRecord;
  metrics: { category: string; primary: number | null; competitor: number | null; delta: number | null }[];
  differences: Record<"headings" | "terms" | "structured_data", DifferenceSet>;
}

interface HistoryPage {
  audits: AuditSummary[];
  next_cursor?: string | null;
}

const WORKSPACE_KEY = "siteplus:audit-workspace";
let workspaceKey: string | undefined;

function getWorkspaceKey(): string {
  if (!workspaceKey) {
    const random = () => crypto.randomUUID?.() ?? Array.from(
      crypto.getRandomValues(new Uint8Array(24)), (byte) => byte.toString(16).padStart(2, "0"),
    ).join("");
    try {
      workspaceKey = localStorage.getItem(WORKSPACE_KEY) || random();
      localStorage.setItem(WORKSPACE_KEY, workspaceKey);
    } catch {
      workspaceKey ??= random();
    }
  }
  return workspaceKey;
}

class PlatformApiError extends Error {
  constructor(message: string, public readonly retryable = false) {
    super(message);
    this.name = "PlatformApiError";
  }
}

async function request(path: string, init?: RequestInit, timeoutMs = 30_000): Promise<Response> {
  if (API_BASE_URL === null) {
    throw new PlatformApiError("Set NEXT_PUBLIC_API_URL to the FastAPI address and restart the frontend.");
  }
  let response: Response;
  try {
    response = await fetch(API_BASE_URL + path, {
      ...init,
      cache: "no-store",
      signal: AbortSignal.timeout(timeoutMs),
      headers: { "X-Audit-Workspace": getWorkspaceKey(), ...(init?.body ? { "Content-Type": "application/json" } : {}) },
    });
  } catch {
    throw new PlatformApiError("Could not reach the audit backend. Check that FastAPI is running and try again.", true);
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: { message?: string } | string } | null;
    const detail = body?.detail;
    const message = typeof detail === "string" ? detail : detail?.message;
    throw new PlatformApiError(message || ("The audit request failed (" + response.status + ")."), response.status >= 500);
  }
  return response;
}

async function json<T>(path: string, body?: Record<string, unknown>): Promise<T> {
  const response = await request(path, body && { method: "POST", body: JSON.stringify(body) });
  return response.json() as Promise<T>;
}

function auditPath(id: string): string {
  return "/api/audits/" + encodeURIComponent(id);
}

export function createAudit(url: string, mode: AuditMode, maxPages?: number): Promise<AuditSummary> {
  return json("/api/audits", { url, mode, max_pages: maxPages });
}

export function getAuditStatus(id: string): Promise<AuditSummary> {
  return json(auditPath(id) + "/status");
}

export function getAudit(id: string): Promise<AuditRecord> {
  return json(auditPath(id));
}

export function createComparison(primaryUrl: string, competitorUrl: string, mode: AuditMode, maxPages?: number): Promise<ComparisonStart> {
  return json("/api/comparisons", { primary_url: primaryUrl, competitor_url: competitorUrl, mode, max_pages: maxPages });
}

export function getComparison(id: string): Promise<ComparisonResult> {
  return json("/api/comparisons/" + encodeURIComponent(id));
}

export function getHistory(domain: string, mode: AuditMode | "", cursor?: string): Promise<HistoryPage> {
  const search = new URLSearchParams({ limit: "20" });
  if (domain) search.set("domain", domain);
  if (mode) search.set("mode", mode);
  if (cursor) search.set("cursor", cursor);
  return json("/api/history?" + search.toString());
}

export function getTrends(domain: string, mode: AuditMode): Promise<{ points: AuditSummary[] }> {
  return json("/api/history/trends?" + new URLSearchParams({ domain, mode }).toString());
}

export async function downloadAudit(id: string, format: ExportFormat): Promise<void> {
  const response = await request(auditPath(id) + "/export?format=" + format, undefined, format === "pdf" ? 60_000 : undefined);
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = "siteplus-audit-" + id + "." + format;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function getAuditError(audit: AuditSummary): string | null {
  return typeof audit.error === "string" ? audit.error : (audit.error?.message ?? null);
}

export function isAuditPending(audit: AuditSummary): boolean {
  return audit.status === "queued" || audit.status === "running";
}

export function isTransientAuditError(error: unknown): boolean {
  return error instanceof PlatformApiError && error.retryable;
}
