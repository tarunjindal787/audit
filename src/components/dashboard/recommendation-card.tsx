import { ArrowRight } from "lucide-react";
import { DashboardLink } from "./dashboard-link";
import { EvidenceDetails } from "./evidence-details";
import { FixSnippet } from "./fix-snippet";
import { SeverityBadge } from "./severity-badge";
import type { Severity } from "@/data/demo-results";
import type { Priority, Effort, Evidence, RecommendationFix } from "@/lib/evaluation-api";

interface RecommendationCardProps {
  categoryId: string;
  categoryName: string;
  title: string;
  why: string;
  how: string;
  expectedImpact: string;
  topSeverity: Severity;
  priority?: Priority;
  estimatedEffort?: Effort;
  checkId?: string | null;
  affectedUrls?: string[];
  evidence?: Evidence | null;
  fix?: RecommendationFix | null;
  expanded?: boolean;
}

export function RecommendationCard({
  categoryId,
  categoryName,
  title,
  why,
  how,
  expectedImpact,
  topSeverity,
  priority,
  estimatedEffort,
  checkId,
  affectedUrls,
  evidence,
  fix,
  expanded = false,
}: RecommendationCardProps) {
  const categoryHref = categoryId === "geo" ? "/dashboard/geo" : "/dashboard/categories?id=" + categoryId;
  return (
    <article className={expanded ? "min-w-0 rounded-lg border border-border bg-popover p-4 sm:p-5" : "min-w-0 border-b border-border py-4 last:border-b-0"}>
      <header className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <SeverityBadge severity={topSeverity} />
            {priority && (
              <span className="rounded-sm bg-secondary px-2 py-0.5 font-mono text-[10px] font-medium uppercase tracking-[0.08em] text-muted-foreground">
                {priority}
              </span>
            )}
            <DashboardLink
              href={categoryHref}
              className="font-mono text-[11px] uppercase tracking-[0.08em] text-muted-foreground hover:text-flag"
            >
              {categoryName}
            </DashboardLink>
            {estimatedEffort && (
              <span className="font-mono text-[10px] uppercase tracking-[0.08em] text-muted-foreground">
                {estimatedEffort} effort
              </span>
            )}
          </div>
          <h3 className="mt-2 [overflow-wrap:anywhere] text-base font-semibold leading-snug text-foreground/90">{title}</h3>
        </div>
      </header>

      {expanded ? (
        <dl className="mt-4 grid gap-3 [overflow-wrap:anywhere] text-sm leading-relaxed text-muted-foreground sm:grid-cols-2">
          <div>
            <dt className="font-medium text-foreground/90">How to improve</dt>
            <dd className="mt-0.5">{how}</dd>
          </div>
          <div>
            <dt className="font-medium text-foreground/90">Why it matters</dt>
            <dd className="mt-0.5">{why}</dd>
          </div>
          <div className="sm:col-span-2">
            <dt className="font-medium text-foreground/90">Expected impact</dt>
            <dd className="mt-0.5">{expectedImpact}</dd>
          </div>
        </dl>
      ) : (
        <p className="mt-1.5 [overflow-wrap:anywhere] text-sm leading-relaxed text-muted-foreground">{why}</p>
      )}

      <EvidenceDetails checkId={checkId} affectedUrls={affectedUrls} evidence={evidence} />
      <FixSnippet fix={fix} />

      <DashboardLink
        href={categoryHref}
        className="mt-3 inline-flex min-h-8 items-center gap-1.5 rounded-sm text-sm font-medium text-flag hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
      >
        View category
        <ArrowRight className="size-3.5" />
      </DashboardLink>
    </article>
  );
}
