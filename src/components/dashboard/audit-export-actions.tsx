"use client";

import { useState } from "react";
import { Download, LoaderCircle } from "lucide-react";
import { Button } from "@/components/ui/button";
import { downloadAudit, type ExportFormat } from "@/lib/platform-api";

const EXPORT_FORMATS: ExportFormat[] = ["json", "csv", "pdf"];

export function AuditExportActions({ auditId }: { auditId: string }) {
  const [pending, setPending] = useState<ExportFormat | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function download(format: ExportFormat) {
    setPending(format);
    setError(null);
    try {
      await downloadAudit(auditId, format);
    } catch (error) {
      setError(error instanceof Error ? error.message : "Could not export the report.");
    } finally {
      setPending(null);
    }
  }

  return (
    <section aria-label="Export report" className="min-w-0 rounded-lg border border-border bg-popover p-3 print:hidden">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <h2 className="text-sm font-semibold">Export report</h2>
        <div className="flex flex-wrap gap-1.5">
        {EXPORT_FORMATS.map((format) => (
          <Button key={format} variant="outline" size="sm" disabled={pending !== null}
            className="min-h-8" aria-label={`Export ${format.toUpperCase()}`}
            onClick={() => void download(format)}>
            {pending === format ? <LoaderCircle aria-hidden="true" className="size-3.5 animate-spin motion-reduce:animate-none" /> : <Download aria-hidden="true" className="size-3.5" />}
            {format.toUpperCase()}
          </Button>
        ))}
        </div>
      </div>
      {pending && <p role="status" className="mt-2 text-xs text-muted-foreground">Preparing {pending.toUpperCase()}…</p>}
      {error && <p role="alert" className="mt-2 text-sm text-critical">{error}</p>}
    </section>
  );
}
