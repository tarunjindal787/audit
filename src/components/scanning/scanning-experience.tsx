"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { motion } from "framer-motion";
import { ShieldAlert, WifiOff } from "lucide-react";
import Link from "next/link";
import { Wordmark } from "@/components/shared/brand-mark";
import { Button } from "@/components/ui/button";
import { saveCompletedScanId } from "@/lib/audit-session";
import { validateAndNormalizeUrl } from "@/lib/validation";
import { storeSubmittedUrl, readSubmittedUrl } from "@/lib/site-url-storage";
import { getScanStatus, startScan, ScanApiError } from "@/lib/scan-api";

const FINISH_PAUSE_MS = 900;
const POLL_INTERVAL_MS = 1200;
const MAX_POLL_RETRIES = 3;

type Phase = "resolving" | "real" | "invalid-url" | "backend-error";

export function ScanningExperience() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [resolvedUrl, setResolvedUrl] = useState<string | null>(null);
  const [phase, setPhase] = useState<Phase>("resolving");
  const [attempt, setAttempt] = useState(0);
  const [scanProgress, setScanProgress] = useState(0);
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
      <StatusScreen
        icon={<ShieldAlert className="size-7 text-critical" strokeWidth={1.75} />}
        title="Invalid Website URL"
        description={error?.message ?? "Enter a valid website URL to start an evaluation."}
      />
    );
  }

  if (phase === "backend-error") {
    const needsConfiguration = error?.code === "backend_not_configured";
    return (
      <StatusScreen
        icon={<WifiOff className="size-7 text-critical" strokeWidth={1.75} />}
        title={needsConfiguration ? "Scanning Backend Is Not Configured" : "Scan Could Not Complete"}
        description={error?.message ?? "Something went wrong while scanning this website."}
        onRetry={() => {
          if (needsConfiguration) {
            window.location.reload();
            return;
          }
          setError(null);
          setScanProgress(0);
          setCurrentStageText(null);
          setPhase("real");
          setAttempt((previous) => previous + 1);
        }}
      />
    );
  }

  if (phase === "resolving" || !resolvedUrl) {
    return <div className="min-h-screen bg-report-ruling" />;
  }

  return (
    <div className="flex min-h-screen flex-col items-center bg-report-ruling px-6 py-16">
      <Link href="/" className="mb-10">
        <Wordmark />
      </Link>

      <div className="w-full max-w-md">
        <div className="text-center">
          <span className="rounded-sm bg-secondary px-2.5 py-1 font-mono text-[10px] font-medium uppercase tracking-[0.08em] text-muted-foreground">
            Live Browser Scan
          </span>
          <h1 className="mt-4 font-display text-2xl font-semibold tracking-[-0.01em]">
            {isDone ? "Inspection Complete" : "Inspecting Your Website"}
          </h1>
          <p className="mt-1.5 break-all font-mono text-sm text-muted-foreground">{resolvedUrl}</p>
        </div>

        <div className="mt-8">
          <div className="flex items-center justify-between font-mono text-xs text-muted-foreground">
            <span>{isDone ? "Scan complete" : currentStageText || "Starting browser scan…"}</span>
          </div>
          <div className="mt-2 h-[6px] w-full overflow-hidden rounded-sm bg-border">
            <motion.div
              className="h-full rounded-sm bg-flag"
              animate={{ width: `${scanProgress}%` }}
              transition={{ duration: 0.35, ease: "easeOut" }}
            />
          </div>
          <p className="mt-1.5 text-right font-mono text-xs text-muted-foreground">{scanProgress}%</p>
        </div>

        <p className="mt-6 text-center text-xs leading-relaxed text-muted-foreground">
          The dashboard uses evidence from this scan to calculate category scores.
        </p>
      </div>
    </div>
  );
}

function StatusScreen({
  icon,
  title,
  description,
  onRetry,
}: {
  icon: React.ReactNode;
  title: string;
  description: string;
  onRetry?: () => void;
}) {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-report-ruling px-6 text-center">
      <Link href="/" className="mb-10">
        <Wordmark />
      </Link>
      {icon}
      <h1 className="mt-5 font-display text-2xl font-semibold tracking-[-0.01em]">{title}</h1>
      <p role="alert" className="mt-2 max-w-sm text-sm leading-relaxed text-muted-foreground">{description}</p>
      <div className="mt-6 flex items-center gap-4">
        {onRetry && <Button onClick={onRetry}>Retry scan</Button>}
        <Link href="/" className="text-sm font-medium text-flag underline underline-offset-4 hover:text-flag/80">
          Try a different URL
        </Link>
      </div>
    </div>
  );
}
