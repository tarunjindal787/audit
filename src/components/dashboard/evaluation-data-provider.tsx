"use client";

import { createContext, useContext, useEffect, useState, useSyncExternalStore } from "react";
import { useSearchParams } from "next/navigation";
import { readCompletedScanId, readEvaluationId, saveEvaluationId, subscribeToCompletedScan } from "@/lib/audit-session";
import { getDemoDataSource, adaptEvaluation, type EvaluationDataSource } from "@/lib/evaluation-data";
import { getEvaluation, getOrStartEvaluation, isEvaluationBackendConfigured, EvaluationApiError } from "@/lib/evaluation-api";
import { getAudit, getAuditError, isAuditPending, type AuditRecord, type WebsiteEvaluationResult } from "@/lib/platform-api";

const DEMO_DATA = getDemoDataSource();

type Phase = "empty" | "demo" | "loading" | "real" | "evaluation-error";

interface ContextValue {
  data: EvaluationDataSource | null;
  phase: Phase;
  scanId: string | null;
  auditId: string | null;
  parentAuditId: string | null;
  comparisonId: string | null;
  audit: AuditRecord | null;
  siteReport: WebsiteEvaluationResult | null;
  errorMessage: string | null;
  navigationQuery: string;
  retryEvaluation: () => void;
}

interface EvaluationResolution {
  key: string;
  attempt: number;
  phase: Phase;
  data?: EvaluationDataSource;
  scanId?: string | null;
  audit?: AuditRecord;
  siteReport?: WebsiteEvaluationResult;
  errorMessage?: string;
}

const EvaluationDataContext = createContext<ContextValue | null>(null);

export function EvaluationDataProvider({ children }: { children: React.ReactNode }) {
  const searchParams = useSearchParams();
  const requestedScanId = searchParams.get("scan");
  const requestedEvaluationId = searchParams.get("evaluation");
  const auditId = searchParams.get("audit");
  const comparisonId = searchParams.get("comparison");
  const parentAuditId = searchParams.get("site");
  const demoRequested = auditId === null && requestedScanId === null && comparisonId === null && searchParams.get("demo") === "1";
  const malformedLink = auditId === "" || requestedScanId === "" || comparisonId === "";
  const waitingForComparisonSelection = comparisonId !== null && auditId === null && requestedScanId === null;
  const completedScanId = useSyncExternalStore(subscribeToCompletedScan, readCompletedScanId, () => undefined);
  const scanId = demoRequested || auditId !== null || waitingForComparisonSelection ? null : (requestedScanId ?? completedScanId ?? null);
  const sessionLoading = !demoRequested && auditId === null && requestedScanId === null && completedScanId === undefined;
  const key = auditId ? "audit:" + auditId : scanId ? "scan:" + scanId + ":" + (requestedEvaluationId ?? "") : null;
  const backendConfigured = isEvaluationBackendConfigured();
  const [attempt, setAttempt] = useState(0);
  const [resolution, setResolution] = useState<EvaluationResolution | null>(null);

  useEffect(() => {
    if (!key || !backendConfigured) return;

    let cancelled = false;
    const resolutionKey = key;

    async function load() {
      try {
        if (auditId) {
          const audit = await getAudit(auditId);
          if (cancelled) return;
          const base = { key: resolutionKey, attempt, audit, scanId: audit.scan_id };
          const result = audit.result;
          if (result && "website_evaluation_id" in result) {
            setResolution({ ...base, phase: "real", siteReport: result });
          } else if (result && result.status === "completed") {
            setResolution({ ...base, phase: "real", data: adaptEvaluation(result), scanId: result.scan_id });
          } else if (isAuditPending(audit)) {
            setResolution({ ...base, phase: "loading" });
          } else {
            setResolution({ ...base, phase: "evaluation-error", errorMessage: getAuditError(audit) ?? "This audit did not complete." });
          }
          return;
        }
        if (!scanId) return;
        const savedEvaluationId = readCompletedScanId() === scanId ? readEvaluationId() : null;
        const evaluation = requestedEvaluationId === null
          ? await getOrStartEvaluation(scanId, savedEvaluationId)
          : await getEvaluation(requestedEvaluationId);
        if (cancelled) return;
        if (evaluation.scan_id !== scanId) throw new EvaluationApiError("The saved evaluation does not match this scan.");
        if (evaluation.status !== "completed") throw new EvaluationApiError(evaluation.error?.message ?? "The evaluation did not complete.");
        const data = adaptEvaluation(evaluation);
        if (requestedEvaluationId === null && readCompletedScanId() === scanId) saveEvaluationId(evaluation.evaluation_id);
        setResolution({ key: resolutionKey, attempt, phase: "real", data });
      } catch (error) {
        if (cancelled) return;
        const message = error instanceof EvaluationApiError && error.code === "scan_not_found"
          ? "This scan is no longer available."
          : error instanceof Error ? error.message : "Could not load the evaluation.";
        setResolution({ key: resolutionKey, attempt, phase: "evaluation-error", errorMessage: message });
      }
    }

    void load();
    return () => {
      cancelled = true;
    };
  }, [auditId, scanId, requestedEvaluationId, key, attempt, backendConfigured]);

  const current = resolution?.key === key && resolution.attempt === attempt ? resolution : null;
  const needsConfiguration = key !== null && !backendConfigured;
  const phase = needsConfiguration || malformedLink || waitingForComparisonSelection
    ? "evaluation-error"
    : (current?.phase ?? (demoRequested ? "demo" : key || sessionLoading ? "loading" : "empty"));
  const navigation = new URLSearchParams();
  if (demoRequested) navigation.set("demo", "1");
  if (auditId) navigation.set("audit", auditId);
  if (scanId) navigation.set("scan", scanId);
  if (requestedEvaluationId && scanId) navigation.set("evaluation", requestedEvaluationId);
  if (parentAuditId && scanId) navigation.set("site", parentAuditId);
  if (comparisonId) navigation.set("comparison", comparisonId);

  const value: ContextValue = {
    data: phase === "demo" ? DEMO_DATA : (current?.data ?? null),
    phase,
    scanId: current?.scanId ?? scanId,
    auditId,
    parentAuditId,
    comparisonId,
    audit: current?.audit ?? null,
    siteReport: current?.siteReport ?? null,
    errorMessage: malformedLink ? "This audit link is incomplete."
      : waitingForComparisonSelection ? "Choose a report from the comparison to view its details."
      : needsConfiguration ? "Set NEXT_PUBLIC_API_URL in .env.local and restart the frontend to load this scan."
      : (current?.errorMessage ?? null),
    navigationQuery: navigation.toString(),
    retryEvaluation: () => {
      if (needsConfiguration) {
        window.location.reload();
        return;
      }
      setAttempt((previous) => previous + 1);
    },
  };

  return (
    <EvaluationDataContext.Provider value={value}>{children}</EvaluationDataContext.Provider>
  );
}

export function useEvaluationData(): ContextValue {
  const ctx = useContext(EvaluationDataContext);
  if (!ctx) {
    throw new Error("useEvaluationData must be used within an EvaluationDataProvider");
  }
  return ctx;
}

export function useAuditData(): EvaluationDataSource {
  const { data } = useEvaluationData();
  if (!data) throw new Error("Audit data is unavailable");
  return data;
}
