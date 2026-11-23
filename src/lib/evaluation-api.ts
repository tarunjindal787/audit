import { API_BASE_URL, isBackendConfigured } from "./scan-api";

const REQUEST_TIMEOUT_MS = 60_000;

export class EvaluationApiError extends Error {
  constructor(
    message: string,
    public code?: string,
  ) {
    super(message);
    this.name = "EvaluationApiError";
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  if (API_BASE_URL === null) throw new EvaluationApiError("Backend API is not configured.", "no_backend");
  let res: Response;
  try {
    res = await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      cache: "no-store",
      signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
      headers: { "Content-Type": "application/json", ...init?.headers },
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "TimeoutError") {
      throw new EvaluationApiError("The evaluation backend took too long to respond. You can retry the evaluation.", "request_timeout");
    }
    throw new EvaluationApiError("Could not reach the evaluation backend.", "network_error");
  }
  if (!res.ok) {
    let detail: { code?: string; message?: string } | null = null;
    try {
      const body = await res.json();
      detail = body?.detail ?? null;
    } catch {
      // response body wasn't JSON — fall through to the generic message below
    }
    throw new EvaluationApiError(detail?.message ?? `Request failed (${res.status})`, detail?.code);
  }
  return res.json() as Promise<T>;
}

// Shapes mirror backend/models/evaluation_models.py exactly — see that file for the
// authoritative field-by-field documentation of what each represents.

export type Severity = "critical" | "high" | "medium" | "low" | "informational";
export type Priority = "P0" | "P1" | "P2" | "P3";
export type Effort = "low" | "medium" | "high";
export type CheckStatus = "passed" | "failed" | "unavailable";
export type ConfidenceLevel = "very_high" | "high" | "medium" | "low";
export type VerificationStatus = "verified" | "needs_review" | "unverified";
export type RecommendationBucket = "critical_fix" | "quick_win" | "long_term";

export interface Evidence {
  element?: string | null;
  selector?: string | null;
  observed_value?: unknown;
  expected_value?: unknown;
  extra?: Record<string, unknown>;
}

export interface BackendIssue {
  issue_id: string;
  category: string;
  title: string;
  description: string;
  evidence: Evidence;
  fix?: RecommendationFix | null;
  affected_url: string;
  severity: Severity;
  priority: Priority;
  impact: string;
  recommendation: string;
  estimated_effort: Effort;
  confidence: number;
  confidence_level: ConfidenceLevel;
  verification_status: VerificationStatus;
  evidence_source: string;
}

export interface BackendRecommendation {
  issue_id: string;
  check_id?: string | null;
  affected_urls?: string[];
  evidence?: Evidence | null;
  fix?: RecommendationFix | null;
  category: string;
  title: string;
  root_cause: string;
  what_to_fix: string;
  why_it_matters: string;
  how_to_fix: string[];
  expected_benefit: string;
  priority: Priority;
  estimated_effort: Effort;
  affected_url: string;
  documentation_url?: string | null;
  bucket: RecommendationBucket;
}

export interface RecommendationFix {
  kind: "snippet" | "checklist";
  language: string;
  content: string;
  placement?: string | null;
  needs_input: boolean;
}

export interface GeoResult {
  score: number | null;
  coverage_percent: number | null;
  rubric_version: string;
  checks: BackendCheckResult[];
  issues: BackendIssue[];
  recommendations: BackendRecommendation[];
  pages_measured?: number;
  crawler_policies?: {
    agent: string;
    purpose: "search" | "training" | "training_and_grounding";
    path: string;
    status: "allowed" | "blocked" | "inconclusive";
    matched_rule?: string | null;
  }[];
}

export interface BackendCheckResult {
  check_id: string;
  label: string;
  status: CheckStatus;
  detail?: string | null;
  affected_urls?: string[];
  evidence?: Evidence | null;
}

export interface BackendCategoryResult {
  category: string;
  weight: number;
  score: number | null;
  checks: BackendCheckResult[];
  issues: BackendIssue[];
  recommendations: BackendRecommendation[];
  passed_count: number;
  failed_count: number;
  unavailable_count: number;
  summary: string;
  score_explanation: string;
}

export interface BackendEvaluationResult {
  evaluation_id: string;
  scan_id: string;
  submitted_url: string;
  status: "running" | "completed" | "failed";
  scoring_config_version: string;
  overall_score: number | null;
  score_coverage_percent: number | null;
  grade: string | null;
  categories: Record<string, BackendCategoryResult>;
  geo?: GeoResult | null;
  total_checks: number;
  passed_checks: number;
  failed_checks: number;
  unavailable_checks: number;
  error?: { code: string; message: string } | null;
  started_at: string;
  completed_at?: string | null;
}

export function isEvaluationBackendConfigured(): boolean {
  return isBackendConfigured();
}

export async function startEvaluation(scanId: string): Promise<BackendEvaluationResult> {
  return request<BackendEvaluationResult>("/api/evaluate", {
    method: "POST",
    body: JSON.stringify({ scan_id: scanId }),
  });
}

export async function getEvaluation(evaluationId: string): Promise<BackendEvaluationResult> {
  return request<BackendEvaluationResult>(`/api/evaluation/${encodeURIComponent(evaluationId)}`);
}

export async function getOrStartEvaluation(
  scanId: string,
  savedEvaluationId: string | null,
): Promise<BackendEvaluationResult> {
  if (savedEvaluationId) {
    try {
      const saved = await getEvaluation(savedEvaluationId);
      if (saved.scan_id === scanId && saved.status === "completed") return saved;
    } catch (error) {
      if (!(error instanceof EvaluationApiError && error.code === "evaluation_not_found")) throw error;
    }
  }

  const evaluation = await startEvaluation(scanId);
  if (evaluation.scan_id !== scanId) {
    throw new EvaluationApiError("The evaluation did not match the current scan.");
  }
  return evaluation;
}

// Shape mirrors benchmark/runner.py's report dict exactly.
export interface BenchmarkReport {
  generated_at: string;
  overall: {
    tp: number; fp: number; fn: number; tn: number;
    precision: number | null; recall: number | null; f1: number | null;
    false_positive_rate: number | null; false_negative_rate: number | null;
  };
  confidence_calibration: {
    avg_confidence_of_true_positives: number | null;
    avg_confidence_of_false_positives: number | null;
    note: string;
  };
  evaluation_coverage: {
    ground_truth_checks_defined: number;
    unavailable_at_scan_time: number;
    coverage_percent: number | null;
  };
  by_category: Record<string, { tp: number; fp: number; fn: number; tn: number; precision: number | null; recall: number | null; f1: number | null }>;
  scope_note: string;
}

/** Returns null (not an error) when no benchmark has been run yet — the dashboard should show
 * "not yet run" rather than treating that as a failure. */
export async function getLatestBenchmark(): Promise<BenchmarkReport | null> {
  try {
    return await request<BenchmarkReport>("/api/benchmark/latest");
  } catch (err) {
    if (err instanceof EvaluationApiError && err.code === "no_benchmark_results") return null;
    throw err;
  }
}
