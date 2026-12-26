"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { ArrowRight, FileText, Loader2, RotateCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { saveCompletedScanId } from "@/lib/audit-session";
import { getAuditError, getAuditStatus, getComparison, isAuditPending, isTransientAuditError, type AuditSummary } from "@/lib/platform-api";
import { RetryAuditButton } from "./retry-audit-button";
import { ScanFailure, ScanStatusCard, ScanStatusFooter, ScanStatusLayout, ScanStatusLink } from "./scan-status-layout";

export function AuditProgress({ id, comparison = false }: { id: string; comparison?: boolean }) {
  const router = useRouter();
  const [audits, setAudits] = useState<AuditSummary[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [reconnecting, setReconnecting] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    let failures = 0;

    async function poll() {
      try {
        let rows: AuditSummary[];
        if (comparison) {
          const result = await getComparison(id);
          rows = [result.primary, result.competitor];
        } else {
          rows = [await getAuditStatus(id)];
        }
        if (cancelled) return;
        failures = 0;
        setReconnecting(false);
        setAudits(rows);
        if (rows.some(isAuditPending)) {
          timer = setTimeout(poll, 1500);
          return;
        }

        const primary = rows[0];
        if (comparison) {
          if (rows.every((row) => row.status === "completed")) {
            router.replace(comparisonDetails(id, primary.audit_id));
          }
        } else if (primary.status === "completed") {
          if (primary.mode === "single" && primary.scan_id) saveCompletedScanId(primary.scan_id);
          router.replace("/dashboard?audit=" + encodeURIComponent(id));
        }
      } catch (error) {
        if (cancelled) return;
        // Render's free tier spins the backend down after ~15 minutes idle; the first
        // request on wake-up can take 20-50s+ before the container responds, during which
        // requests fail as unreachable (no CORS headers on Render's own cold-start error
        // page, so the browser surfaces it as a network failure). 3 retries over ~9s wasn't
        // enough to ride that out - this budget (capped backoff) covers ~90s instead.
        if (isTransientAuditError(error) && failures < 20) {
          failures += 1;
          setReconnecting(true);
          timer = setTimeout(poll, Math.min(1500 * failures, 5000));
          return;
        }
        setReconnecting(false);
        setError(error instanceof Error ? error.message : "Could not load audit progress.");
      }
    }

    void poll();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [attempt, comparison, id, router]);

  const [primary, competitor] = audits;
  const failed = audits.some(isAuditFailure);
  const pending = audits.some(isAuditPending);
  const title = failed && !pending
    ? comparison ? "Comparison could not complete" : failureTitle(primary)
    : comparison ? "Comparing websites" : "Inspecting your website";

  return (
    <ScanStatusLayout title={title} description={pending && !error ? "You can return to this audit from History while it runs." : undefined}>
      {audits.length === 0 && !error && (
        <p role="status" className="flex items-center justify-center gap-2 rounded-lg border border-border bg-popover p-6 text-sm text-muted-foreground">
          <Loader2 aria-hidden="true" className="size-4 motion-safe:animate-spin" />
          {reconnecting ? "Reconnecting to the scanner…" : "Loading audit progress…"}
        </p>
      )}
      {audits.map((audit, index) => {
        const auditFailed = isAuditFailure(audit);
        const detail = getAuditError(audit);
        const showFailure = auditFailed || Boolean(detail);
        return (
          <ScanStatusCard
            key={audit.audit_id}
            roleLabel={comparison ? (index === 0 ? "Primary website" : "Competitor") : undefined}
            scope={scopeLabel(audit)}
            target={audit.target_url}
            id={audit.scan_id ?? audit.audit_id}
            idLabel={audit.scan_id ? "Scan ID" : "Audit ID"}
            status={audit.status}
            progress={audit.progress}
            stage={reconnecting && isAuditPending(audit) ? "Reconnecting to the scanner…" : audit.current_stage}
            failure={showFailure ? { title: comparison ? failureTitle(audit) : "Error details", detail: detail || "The scanner could not finish collecting evidence." } : undefined}
          >
            {auditFailed && comparison && <ScanDetailsLink id={audit.audit_id} />}
          </ScanStatusCard>
        );
      })}
      {error && (
        <div className="space-y-3 rounded-lg border border-border bg-popover p-4 sm:p-6">
          <ScanFailure title="Could not load audit progress" detail={error} />
          <Button type="button" variant="outline" className="min-h-11" onClick={() => { setError(null); setAttempt((value) => value + 1); }}>
            <RotateCw aria-hidden="true" />Retry status check
          </Button>
        </div>
      )}
      {primary && failed && !pending && (
        <div aria-label="Audit recovery" className="flex flex-wrap items-center gap-2 rounded-lg border border-border bg-popover p-4 sm:p-6">
          <RetryAuditButton audit={primary} competitorUrl={competitor?.target_url} allowSinglePage />
          {comparison ? (
            <ScanStatusLink href={comparisonDetails(id, primary.audit_id)}>View comparison<ArrowRight aria-hidden="true" /></ScanStatusLink>
          ) : <ScanDetailsLink id={primary.audit_id} />}
        </div>
      )}
      <ScanStatusFooter />
    </ScanStatusLayout>
  );
}

function isAuditFailure(audit: AuditSummary) {
  return audit.status === "failed" || audit.status === "interrupted";
}

function scopeLabel(audit: AuditSummary) {
  return audit.mode === "crawl" ? "Site Crawl" : "Single Page";
}

function failureTitle(audit: AuditSummary) {
  const code = typeof audit.error === "object" ? audit.error?.code : undefined;
  const scope = scopeLabel(audit);
  if (code === "navigation_timeout" || code === "scan_timeout" || code === "crawl_timeout") {
    return `${scope} timed out`;
  }
  if (audit.status === "interrupted") return `${scope} was interrupted`;
  return `${scope} could not complete`;
}

function comparisonDetails(id: string, primaryId: string) {
  return "/dashboard/compare?" + new URLSearchParams({ comparison: id, audit: primaryId }).toString();
}

function ScanDetailsLink({ id }: { id: string }) {
  return (
    <ScanStatusLink href={"/dashboard?audit=" + encodeURIComponent(id)}><FileText aria-hidden="true" />View scan details</ScanStatusLink>
  );
}
