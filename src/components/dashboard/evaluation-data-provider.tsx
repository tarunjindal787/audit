"use client";

import { createContext, useContext, useEffect, useState, useSyncExternalStore } from "react";
import { useSearchParams } from "next/navigation";
import { readCompletedScanId, readEvaluationId, saveEvaluationId, subscribeToCompletedScan } from "@/lib/audit-session";
import { getDemoDataSource, adaptEvaluation, type EvaluationDataSource } from "@/lib/evaluation-data";
import { getOrStartEvaluation, isEvaluationBackendConfigured, EvaluationApiError } from "@/lib/evaluation-api";

const DEMO_DATA = getDemoDataSource();

type Phase = "demo" | "loading" | "real" | "evaluation-error";

interface ContextValue {
  data: EvaluationDataSource | null;
  phase: Phase;
  scanId: string | null;
  errorMessage: string | null;
  navigationQuery: string;
  retryEvaluation: () => void;
}

type EvaluationResolution =
  | { scanId: string; attempt: number; phase: "real"; data: EvaluationDataSource }
  | { scanId: string; attempt: number; phase: "evaluation-error"; errorMessage: string };

const EvaluationDataContext = createContext<ContextValue | null>(null);

export function EvaluationDataProvider({ children }: { children: React.ReactNode }) {
  const searchParams = useSearchParams();
  const requestedScanId = searchParams.get("scan");
  const demoRequested = requestedScanId === null && searchParams.get("demo") === "1";
  const completedScanId = useSyncExternalStore(subscribeToCompletedScan, readCompletedScanId, () => undefined);
  const scanId = demoRequested ? null : (requestedScanId ?? completedScanId ?? null);
  const sessionLoading = !demoRequested && requestedScanId === null && completedScanId === undefined;
  const backendConfigured = isEvaluationBackendConfigured();
  const [attempt, setAttempt] = useState(0);
  const [resolution, setResolution] = useState<EvaluationResolution | null>(null);

  useEffect(() => {
    if (!scanId || !backendConfigured) return;

    let cancelled = false;
    const savedEvaluationId = readCompletedScanId() === scanId ? readEvaluationId() : null;
    getOrStartEvaluation(scanId, savedEvaluationId)
      .then((evaluation) => {
        if (cancelled) return;
        if (evaluation.status !== "completed") {
          throw new EvaluationApiError(evaluation.error?.message ?? "The evaluation did not complete.");
        }
        const data = adaptEvaluation(evaluation);
        if (readCompletedScanId() === scanId) saveEvaluationId(evaluation.evaluation_id);
        setResolution({ scanId, attempt, phase: "real", data });
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        let errorMessage = "Could not load the evaluation.";
        if (error instanceof EvaluationApiError) {
          errorMessage = error.code === "scan_not_found"
            ? "This scan is no longer available."
            : error.message;
        }
        setResolution({ scanId, attempt, phase: "evaluation-error", errorMessage });
      });
    return () => {
      cancelled = true;
    };
  }, [scanId, attempt, backendConfigured]);

  const current = resolution?.scanId === scanId && resolution.attempt === attempt ? resolution : null;
  const needsConfiguration = scanId !== null && !backendConfigured;
  const phase = needsConfiguration ? "evaluation-error" : (current?.phase ?? (scanId || sessionLoading ? "loading" : "demo"));
  const value: ContextValue = {
    data: phase === "demo" ? DEMO_DATA : (current?.phase === "real" ? current.data : null),
    phase,
    scanId,
    errorMessage: needsConfiguration
      ? "Set NEXT_PUBLIC_API_URL in .env.local and restart the frontend to load this scan."
      : (current?.phase === "evaluation-error" ? current.errorMessage : null),
    navigationQuery: demoRequested ? "demo=1" : (scanId ? `scan=${encodeURIComponent(scanId)}` : ""),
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
