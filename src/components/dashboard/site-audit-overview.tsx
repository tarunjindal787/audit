import Link from "next/link";
import { ArrowRight, Clock3 } from "lucide-react";
import { getGradeInfo } from "@/lib/scoring";
import { EVALUATION_CATEGORIES } from "@/lib/categories";
import { getAuditError, type AuditRecord, type PageAudit, type WebsiteEvaluationResult } from "@/lib/platform-api";
import { AuditExportActions } from "./audit-export-actions";
import { DashboardLink } from "./dashboard-link";
import { EvidenceDetails } from "./evidence-details";
import { FixSnippet } from "./fix-snippet";
import { ScoreGauge } from "./score-gauge";
import { SeverityBadge } from "./severity-badge";
import { RetryAuditButton } from "@/components/scanning/retry-audit-button";

function pageQuery(page: PageAudit, auditId: string, comparisonId: string | null) {
  const params = new URLSearchParams({ scan: page.scan_id, site: auditId });
  if (page.evaluation_id) params.set("evaluation", page.evaluation_id);
  if (comparisonId) params.set("comparison", comparisonId);
  return params.toString();
}

export function SiteAuditOverview({
  audit, report, comparisonId,
}: {
  audit: AuditRecord;
  report: WebsiteEvaluationResult;
  comparisonId: string | null;
}) {
  const attempted = report.pages_attempted ?? report.pages_scanned;
  const audited = report.pages_audited ?? report.pages.filter((page) => page.status === "completed").length;
  const failed = report.pages_failed ?? Math.max(0, attempted - audited);
  const grade = report.overall_score === null ? null : getGradeInfo(report.overall_score);
  const error = getAuditError(audit) ?? report.error;
  return (
    <div className="mx-auto max-w-6xl space-y-8 px-4 py-8 sm:px-6 lg:py-10">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-semibold tracking-tight">Site Crawl</h1>
          <p className="mt-1 break-all font-mono text-sm text-muted-foreground">{report.root_url}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          {["failed", "interrupted"].includes(audit.status) && <RetryAuditButton key={audit.audit_id} audit={audit} allowSinglePage />}
          <AuditExportActions auditId={audit.audit_id} />
        </div>
      </div>
      {error && <p role="alert" className="rounded-lg border border-critical/30 bg-critical/5 p-4 text-sm text-critical">{error}</p>}
      {report.crawl_timed_out && (
        <section aria-labelledby="crawl-timeout-heading" className="rounded-lg border border-flag/30 bg-flag/5 p-4 sm:p-5">
          <div className="flex items-start gap-3">
            <Clock3 aria-hidden="true" className="mt-0.5 size-5 shrink-0 text-flag" />
            <div className="min-w-0">
              <h2 id="crawl-timeout-heading" className="font-display text-lg font-semibold">Site crawl timed out</h2>
              <p className="mt-1 text-sm leading-relaxed text-muted-foreground">
                {audited > 0 ? `This report contains partial results from ${audited} audited ${audited === 1 ? "page" : "pages"}.` : "No pages completed before the crawl time limit."}
              </p>
              {audit.status === "completed" && <div className="mt-3"><RetryAuditButton key={audit.audit_id} audit={audit} allowSinglePage /></div>}
            </div>
          </div>
        </section>
      )}

      <div className="grid gap-4 sm:grid-cols-2">
        <section className="flex min-w-0 flex-wrap items-center gap-5 rounded-lg border border-border bg-popover p-5">
          <ScoreGauge score={report.overall_score} gradeLabel={report.grade} tag={grade?.tag ?? null} size={115} />
          <div>
            <h2 className="font-display text-lg font-semibold">Crawl score</h2>
            <p className="mt-1 text-sm text-muted-foreground"><strong className="font-semibold text-foreground">{audited} pages audited</strong></p>
            <p className="mt-0.5 text-xs text-muted-foreground">{attempted} of {report.max_pages} attempted · {failed} failed</p>
          </div>
        </section>
        <section className="rounded-lg border border-border bg-popover p-5">
          <h2 className="font-display text-lg font-semibold">GEO readiness</h2>
          <p className="mt-2 font-mono text-3xl font-semibold tabular-nums">
            {report.geo?.score ?? "—"} <span className="text-sm font-normal text-muted-foreground">{report.geo?.score == null ? "Unscored" : "/ 100"}</span>
          </p>
          {report.geo?.coverage_percent != null && <p className="mt-1 text-xs text-muted-foreground">{report.geo.coverage_percent}% evidence coverage</p>}
          <DashboardLink href="/dashboard/geo" className="mt-4 inline-flex items-center gap-1 text-sm font-medium text-flag hover:underline">
            View GEO evidence <ArrowRight className="size-3.5" />
          </DashboardLink>
        </section>
      </div>

      <section>
        <h2 className="font-display text-lg font-semibold">Pages</h2>
        <p className="mt-1 text-sm text-muted-foreground">{report.pages_discovered} discovered within the crawl scope. Link findings reflect the URLs checked.</p>
        <div className="mt-3 divide-y divide-border rounded-lg border border-border bg-popover">
          {report.pages.length === 0 && <p className="p-4 text-sm text-muted-foreground">No pages are available for this crawl.</p>}
          {report.pages.map((page) => {
            const query = pageQuery(page, audit.audit_id, comparisonId);
            return (
              <div key={page.scan_id} className="grid gap-3 p-4 md:grid-cols-[minmax(0,1fr)_auto]">
                <div className="min-w-0">
                  <p className="break-all font-mono text-xs">{page.url}</p>
                  {page.final_url && page.final_url !== page.url && <p className="mt-1 break-all text-xs text-muted-foreground">Final URL {page.final_url}</p>}
                  {page.error && <p className="mt-1 text-xs text-critical">{page.error}</p>}
                </div>
                <div className="flex flex-wrap items-center gap-3 text-xs">
                  {page.http_status != null && <span className="font-mono text-muted-foreground">HTTP {page.http_status}</span>}
                  <span className="capitalize text-muted-foreground">{page.status}</span>
                  <span className="font-mono">{page.overall_score ?? <abbr className="no-underline" title="Unscored">—</abbr>}</span>
                  {page.evaluation_id && <Link href={"/dashboard?" + query} className="font-medium text-flag hover:underline">Page report</Link>}
                  {page.status === "completed" && <Link href={"/dashboard/raw-scan?" + query} className="font-medium text-flag hover:underline">Raw scan</Link>}
                </div>
              </div>
            );
          })}
        </div>
      </section>

      <section>
        <h2 className="font-display text-lg font-semibold">Category scores</h2>
        <dl className="mt-3 grid gap-px overflow-hidden rounded-lg border border-border bg-border sm:grid-cols-2 lg:grid-cols-3">
          {EVALUATION_CATEGORIES.map(({ id, shortName }) => (
            <div key={id} className="flex items-center justify-between gap-4 bg-popover p-3 text-sm">
              <dt>{shortName}</dt><dd className="font-mono">{report.category_scores[id] ?? <abbr className="no-underline" title="Unscored">—</abbr>}</dd>
            </div>
          ))}
        </dl>
      </section>

      <section>
        <h2 className="font-display text-lg font-semibold">Site-wide findings</h2>
        <div className="mt-3 divide-y divide-border rounded-lg border border-border bg-popover">
          {report.sitewide_issues.length === 0 && <p className="p-4 text-sm text-muted-foreground">No recurring findings in the audited pages.</p>}
          {report.sitewide_issues.map((issue) => (
            <article key={[issue.category, issue.check_id, ...issue.affected_pages].join("|")} className="p-4">
              <div className="flex flex-wrap items-center gap-2">
                <SeverityBadge severity={issue.severity === "informational" ? "low" : issue.severity} />
                <span className="font-mono text-xs text-muted-foreground">{issue.occurrence_count} affected pages</span>
              </div>
              <h3 className="mt-2 text-sm font-medium">{issue.title}</h3>
              <EvidenceDetails checkId={issue.check_id} affectedUrls={issue.affected_pages} evidence={issue.evidence} />
              <FixSnippet fix={issue.fix} />
            </article>
          ))}
        </div>
      </section>
      <section>
        <h2 className="font-display text-lg font-semibold">Page findings</h2>
        <div className="mt-3 divide-y divide-border rounded-lg border border-border bg-popover">
          {report.page_specific_issues.length === 0 && <p className="p-4 text-sm text-muted-foreground">No page-specific findings in the audited pages.</p>}
          {report.page_specific_issues.map(({ page_url, issue, fix }) => (
            <article key={page_url + issue.issue_id} className="p-4">
              <SeverityBadge severity={issue.severity === "informational" ? "low" : issue.severity} />
              <h3 className="mt-2 text-sm font-medium">{issue.title}</h3>
              <p className="mt-1 text-sm text-muted-foreground">{issue.description}</p>
              <EvidenceDetails affectedUrls={[page_url]} evidence={issue.evidence} />
              <FixSnippet fix={fix ?? issue.fix} />
            </article>
          ))}
        </div>
      </section>
    </div>
  );
}
