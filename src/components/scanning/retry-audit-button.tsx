"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { FileText, RotateCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { createAudit, createComparison, type AuditMode, type AuditSummary } from "@/lib/platform-api";

export function RetryAuditButton({
  audit,
  competitorUrl,
  allowSinglePage = false,
}: {
  audit: AuditSummary;
  competitorUrl?: string;
  allowSinglePage?: boolean;
}) {
  const router = useRouter();
  const [starting, setStarting] = useState<AuditMode | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function retry(mode: AuditMode) {
    setStarting(mode);
    setError(null);
    try {
      const maxPages = mode === "crawl" ? audit.max_pages : undefined;
      if (competitorUrl) {
        const next = await createComparison(audit.target_url, competitorUrl, mode, maxPages);
        router.push("/scanning?comparison=" + encodeURIComponent(next.comparison_id));
      } else {
        const next = await createAudit(audit.target_url, mode, maxPages);
        router.push("/scanning?audit=" + encodeURIComponent(next.audit_id));
      }
    } catch (error) {
      setError(error instanceof Error ? error.message : "Could not start another audit.");
      setStarting(null);
    }
  }

  return (
    <div>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" className="min-h-11" disabled={starting !== null} onClick={() => void retry(audit.mode)}>
          <RotateCw aria-hidden="true" />
          {starting === audit.mode ? "Starting audit…" : competitorUrl ? "Retry comparison" : "Retry audit"}
        </Button>
        {allowSinglePage && audit.mode === "crawl" && (
          <Button type="button" variant="outline" className="min-h-11" disabled={starting !== null} onClick={() => void retry("single")}>
            <FileText aria-hidden="true" />
            {starting === "single" ? "Starting Single Page…" : "Switch to Single Page"}
          </Button>
        )}
      </div>
      {error && <p className="mt-2 text-sm text-critical" role="alert">{error}</p>}
    </div>
  );
}
