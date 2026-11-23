"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Button } from "@/components/ui/button";
import { useEvaluationData } from "@/components/dashboard/evaluation-data-provider";
import { createComparison, getAuditError, getComparison, isAuditPending, type AuditRecord, type ComparisonResult, type DifferenceEntry } from "@/lib/platform-api";

const METRIC_LABELS: Record<string, string> = { seo: "SEO", performance: "Performance", accessibility: "Accessibility", geo: "GEO" };
const DIFFERENCE_LABELS = { headings: "Headings", terms: "On-page term gaps", structured_data: "Structured data" };

export default function ComparisonPage() {
  const { comparisonId } = useEvaluationData();
  const router = useRouter();
  const [comparison, setComparison] = useState<ComparisonResult | null>(null);
  const [error, setError] = useState<{ id: string; message: string } | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [restarting, setRestarting] = useState(false);
  const [restartError, setRestartError] = useState<string | null>(null);
  const current = comparison?.comparison_id === comparisonId ? comparison : null;
  const currentError = error?.id === comparisonId ? error.message : null;

  useEffect(() => {
    if (!comparisonId) return;
    const id = comparisonId;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;

    async function load() {
      try {
        const result = await getComparison(id);
        if (stopped) return;
        setComparison(result);
        if (isAuditPending(result.primary) || isAuditPending(result.competitor)) timer = setTimeout(load, 1800);
      } catch (error) {
        if (!stopped) setError({ id, message: error instanceof Error ? error.message : "Could not load the comparison." });
      }
    }
    void load();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [comparisonId, attempt]);

  async function restart(result: ComparisonResult) {
    setRestarting(true);
    setRestartError(null);
    try {
      const next = await createComparison(
        result.primary.target_url, result.competitor.target_url, result.primary.mode, result.primary.max_pages,
      );
      router.push("/scanning?comparison=" + encodeURIComponent(next.comparison_id));
    } catch (error) {
      setRestartError(error instanceof Error ? error.message : "Could not start another comparison.");
    } finally {
      setRestarting(false);
    }
  }

  return (
    <div className="mx-auto max-w-6xl space-y-7 px-4 py-8 sm:px-6 lg:py-10">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-semibold tracking-tight">Competitor comparison</h1>
          <p className="mt-1 text-sm text-muted-foreground">Compare measured scores and page evidence across two websites.</p>
        </div>
        <Button variant="outline" nativeButton={false} render={<Link href="/dashboard/history" />}>Audit history</Button>
      </div>
      {!comparisonId && <p className="rounded-lg border border-border bg-popover p-5 text-sm text-muted-foreground">
        Add a competitor URL when you <Link href="/" className="font-medium text-flag hover:underline">start an audit</Link>.
      </p>}
      {comparisonId && !current && !currentError && <p role="status" className="text-sm text-muted-foreground">Loading comparison…</p>}
      {currentError && (
        <div role="alert" className="rounded-lg border border-critical/30 bg-critical/5 p-4">
          <p className="text-sm text-critical">{currentError}</p>
          <Button className="mt-3" variant="outline" size="sm" onClick={() => { setError(null); setAttempt((value) => value + 1); }}>Retry loading comparison</Button>
        </div>
      )}
      {current && (
        <>
          <div className="grid gap-4 sm:grid-cols-2">
            <AuditColumn audit={current.primary} comparisonId={current.comparison_id} label="Primary" />
            <AuditColumn audit={current.competitor} comparisonId={current.comparison_id} label="Competitor" />
          </div>
          {!isAuditPending(current.primary) && !isAuditPending(current.competitor) &&
            (current.primary.status !== "completed" || current.competitor.status !== "completed") && (
              <div>
                <Button size="sm" variant="outline" disabled={restarting} onClick={() => void restart(current)}>
                  {restarting ? "Starting comparison…" : "Run comparison again"}
                </Button>
                {restartError && <p role="alert" className="mt-2 text-sm text-critical">{restartError}</p>}
              </div>
            )}
          <section>
            <h2 className="font-display text-lg font-semibold">Score comparison</h2>
            <p className="mt-1 text-xs text-muted-foreground">Delta is primary minus competitor when both scores are comparable. A dash marks an unavailable value.</p>
            <div className="mt-3 overflow-x-auto rounded-lg border border-border bg-popover">
              <table className="w-full text-sm">
                <thead className="border-b border-border text-left text-xs text-muted-foreground">
                  <tr className="[&>th]:px-2 [&>th]:py-3 sm:[&>th]:px-4"><th scope="col">Metric</th><th scope="col">Primary</th><th scope="col">Competitor</th><th scope="col">Delta</th></tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {current.metrics.map((metric) => (
                    <tr key={metric.category} className="[&>*]:px-2 [&>*]:py-3 sm:[&>*]:px-4">
                      <th scope="row" className="text-left text-xs font-medium sm:text-sm">{METRIC_LABELS[metric.category] ?? metric.category}</th>
                      <td className="font-mono text-xs tabular-nums sm:text-sm">{metric.primary ?? "—"}</td>
                      <td className="font-mono text-xs tabular-nums sm:text-sm">{metric.competitor ?? "—"}</td>
                      <td className="font-mono text-xs tabular-nums sm:text-sm">{metric.delta == null ? "—" : (metric.delta > 0 ? "+" : "") + metric.delta}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {current.metrics.length === 0 && <p className="p-4 text-sm text-muted-foreground">Scores are unavailable for this comparison.</p>}
            </div>
          </section>
          {current.primary.status === "completed" && current.competitor.status === "completed" &&
            (Object.entries(DIFFERENCE_LABELS) as [keyof typeof DIFFERENCE_LABELS, string][]).map(([key, label]) => (
              <section key={key}>
                <h2 className="font-display text-lg font-semibold">{label}</h2>
                <div className="mt-3 grid gap-3 sm:grid-cols-2">
                  <DifferenceColumn label="Observed on primary only" entries={current.differences[key]?.primary_only ?? []} />
                  <DifferenceColumn label="Observed on competitor only" entries={current.differences[key]?.competitor_only ?? []} />
                </div>
              </section>
            ))}
        </>
      )}
    </div>
  );
}

function AuditColumn({ audit, comparisonId, label }: { audit: AuditRecord; comparisonId: string; label: string }) {
  const error = getAuditError(audit);
  return (
    <article className="min-w-0 rounded-lg border border-border bg-popover p-4 sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-display text-lg font-semibold">{label}</h2>
        <span className="rounded-sm bg-secondary px-2 py-1 text-xs capitalize text-muted-foreground">{audit.status}</span>
      </div>
      <p className="mt-2 [overflow-wrap:anywhere] font-mono text-xs">{audit.target_url}</p>
      <p className="mt-3 text-xs text-muted-foreground">{audit.mode === "crawl" ? "Site Crawl" : "Single Page"} · Overall score</p>
      <p className="mt-0.5 font-mono text-xl font-semibold tabular-nums">
        {audit.overall_score ?? "—"} <span className="text-xs font-normal text-muted-foreground">{audit.overall_score == null ? "Unscored" : "/ 100"}</span>
      </p>
      {error && <p className="mt-2 text-sm text-critical">{error}</p>}
      <Button className="mt-3" variant="outline" size="sm" nativeButton={false} render={<Link href={(isAuditPending(audit) ? "/scanning?" : "/dashboard?") + new URLSearchParams({
        audit: audit.audit_id, comparison: comparisonId,
      }).toString()} />}>
        {isAuditPending(audit) ? "Track audit" : audit.status === "completed" ? "View audit" : "View scan details"}
      </Button>
    </article>
  );
}

function DifferenceColumn({ label, entries }: { label: string; entries: DifferenceEntry[] }) {
  return (
    <div className="min-w-0 rounded-lg border border-border bg-popover p-4">
      <h3 className="text-xs font-semibold text-muted-foreground">{label}</h3>
      {entries.length === 0 && <p className="mt-2 text-sm text-muted-foreground">No differences in the observed evidence.</p>}
      <ul className="mt-2 divide-y divide-border">
        {entries.map(({ value, urls }) => (
          <li key={value} className="space-y-1 py-2">
            <div className="break-words text-sm">{value}</div>
            {urls.map((url) => /^https?:\/\//i.test(url) && (
              <a key={url} href={url} target="_blank" rel="noreferrer" className="block break-all font-mono text-xs text-flag hover:underline">{url}</a>
            ))}
          </li>
        ))}
      </ul>
    </div>
  );
}
