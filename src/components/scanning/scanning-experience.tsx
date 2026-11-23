"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { FileText, Loader2, RotateCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { saveCompletedScanId } from "@/lib/audit-session";
import { validateAndNormalizeUrl } from "@/lib/validation";
import { storeSubmittedUrl, readSubmittedUrl } from "@/lib/site-url-storage";
import { getScanStatus, startScan, ScanApiError } from "@/lib/scan-api";
import { AuditProgress } from "./audit-progress";
import { ScanFailure, ScanStatusCard, ScanStatusFooter, ScanStatusLayout, ScanStatusLink } from "./scan-status-layout";

const FINISH_PAUSE_MS = 900;
const POLL_INTERVAL_MS = 1200;
const MAX_POLL_RETRIES = 3;

type Phase = "resolving" | "real" | "invalid-url" | "backend-error";

export function ScanningExperience() {
  const searchParams = useSearchParams();
  const comparisonId = searchParams.get("comparison");
  const auditId = searchParams.get("audit");
  if (comparisonId) return <AuditProgress key={comparisonId} id={comparisonId} comparison />;
  if (auditId) return <AuditProgress key={auditId} id={auditId} />;
  return <LegacyScanningExperience />;
}

function LegacyScanningExperience() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [resolvedUrl, setResolvedUrl] = useState<string | null>(null);
  const [phase, setPhase] = useState<Phase>("resolving");
  const [attempt, setAttempt] = useState(0);
  const [scanProgress, setScanProgress] = useState(0);
  const [scanId, setScanId] = useState<string | null>(null);
  const [completedScanId, setCompletedScanId] = useState<string | null>(null);
  const [currentStageText, setCurrentStageText] = useState<string | null>(null);
  const [error, setError] = useState<{ code: string; message: string } | null>(null);
  const navigatedRef = useRef(false);

  // Resolve and re-validate the URL once on mount. Never trust the query
  // string alone — an arbitrary or missing value never reaches the dashboard.
  // Intentionally sets state directly in the effect: this reads client-only
  // APIs (searchParams, sessionStorage) once on mount, not in response to a
  // prop/state change that could be derived during render instead.
  useEffect(() => {
    const fromQuery = searchParams.get("url");
    const candidate = fromQuery ?? readSubmittedUrl() ?? "";
    const result = validateAndNormalizeUrl(candidate);
    if (!result.ok) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- resolves client-only query/sessionStorage once on mount
      setPhase("invalid-url");
      setError({ code: "invalid_url", message: result.error });
      return;
    }
    storeSubmittedUrl(result.normalizedUrl);
    setResolvedUrl(result.normalizedUrl);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Real backend scan — start it, then poll status until it completes or fails.
  useEffect(() => {
    if (!resolvedUrl) return;

    let cancelled = false;
    let pollTimer: ReturnType<typeof setTimeout> | undefined;
    let pollFailures = 0;

    async function run() {
      try {
        setPhase("real");
        const { scan_id } = await startScan(resolvedUrl!);
        if (cancelled) return;
        setScanId(scan_id);

        const poll = async () => {
          if (cancelled) return;
          try {
            const status = await getScanStatus(scan_id);
            if (cancelled) return;
            pollFailures = 0;
            setCurrentStageText(status.current_stage);

            if (status.status === "failed") {
              setError(status.error ?? { code: "unknown_error", message: "The scan failed for an unknown reason." });
              setPhase("backend-error");
              return;
            }
            if (status.status === "completed") {
              saveCompletedScanId(scan_id);
              setCompletedScanId(scan_id);
              setScanProgress(100);
              return;
            }
            setScanProgress(Math.min(status.progress, 99));
            pollTimer = setTimeout(poll, POLL_INTERVAL_MS);
          } catch (err) {
            if (cancelled) return;
            if (err instanceof ScanApiError && err.code === "backend_unreachable" && pollFailures < MAX_POLL_RETRIES) {
              pollFailures += 1;
              setCurrentStageText("Reconnecting to the scanner…");
              pollTimer = setTimeout(poll, POLL_INTERVAL_MS * pollFailures);
              return;
            }
            setError(err instanceof ScanApiError ? err : { code: "unknown_error", message: "Lost contact with the scanning backend." });
            setPhase("backend-error");
          }
        };

        await poll();
      } catch (err) {
        if (cancelled) return;
        setError(err instanceof ScanApiError ? err : { code: "unknown_error", message: "Could not start the scan." });
        setPhase("backend-error");
      }
    }

    run();
    return () => {
      cancelled = true;
      if (pollTimer) clearTimeout(pollTimer);
    };
  }, [resolvedUrl, attempt]);

  const isDone = phase === "real" && scanProgress === 100;

  useEffect(() => {
    if (!completedScanId || navigatedRef.current) return;
    const timeout = setTimeout(() => {
      navigatedRef.current = true;
      router.replace(`/dashboard?scan=${encodeURIComponent(completedScanId)}`);
    }, FINISH_PAUSE_MS);
    return () => clearTimeout(timeout);
  }, [completedScanId, router]);

  if (phase === "invalid-url") {
    return (
      <ScanStatusLayout title="Invalid website URL">
        <ScanFailure title="Check the URL" detail={error?.message ?? "Enter a valid website URL to start an evaluation."} />
        <ScanStatusFooter />
      </ScanStatusLayout>
    );
  }

  if (phase === "backend-error") {
    const needsConfiguration = error?.code === "backend_not_configured";
    const timedOut = error?.code === "navigation_timeout" || error?.code === "scan_timeout";
    const detail = error?.message ?? "Something went wrong while scanning this website.";
    const failure = { title: "Error details", detail };
    return (
      <ScanStatusLayout title={needsConfiguration ? "Scanning backend is not configured" : timedOut ? "Single Page timed out" : "Single Page could not complete"}>
        {resolvedUrl ? (
          <ScanStatusCard scope="Single Page" target={resolvedUrl} id={scanId} status="failed" progress={scanProgress} failure={failure} />
        ) : <ScanFailure {...failure} />}
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-border bg-popover p-4 sm:p-6">
          <Button type="button" className="min-h-11" onClick={() => {
            if (needsConfiguration) {
              window.location.reload();
              return;
            }
            setError(null);
            setScanId(null);
            setScanProgress(0);
            setCurrentStageText(null);
            setPhase("real");
            setAttempt((previous) => previous + 1);
          }}>
            <RotateCw aria-hidden="true" />Retry audit
          </Button>
          {scanId && (
            <ScanStatusLink href={`/dashboard/raw-scan?scan=${encodeURIComponent(scanId)}`}><FileText aria-hidden="true" />View scan details</ScanStatusLink>
          )}
        </div>
        <ScanStatusFooter />
      </ScanStatusLayout>
    );
  }

  if (phase === "resolving" || !resolvedUrl) {
    return (
      <ScanStatusLayout title="Preparing your scan">
        <p role="status" className="flex items-center justify-center gap-2 text-sm text-muted-foreground">
          <Loader2 aria-hidden="true" className="size-4 motion-safe:animate-spin" />Checking the submitted URL…
        </p>
      </ScanStatusLayout>
    );
  }

  return (
    <ScanStatusLayout title={isDone ? "Inspection complete" : "Inspecting your website"}>
      <ScanStatusCard
        scope="Single Page"
        target={resolvedUrl}
        id={scanId}
        status={isDone ? "completed" : scanId ? "running" : "queued"}
        progress={scanProgress}
        stage={isDone ? "Scan complete" : currentStageText || "Starting browser scan…"}
      />
      <ScanStatusFooter />
    </ScanStatusLayout>
  );
}
