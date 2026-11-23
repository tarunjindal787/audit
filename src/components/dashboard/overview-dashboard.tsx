"use client";

import { ArrowRight } from "lucide-react";
import Link from "next/link";
import { DashboardLink } from "./dashboard-link";
import { ScoreGauge } from "./score-gauge";
import { GradeChip } from "./grade-chip";
import { EvaluationSummaryStats } from "./evaluation-summary-stats";
import { ScoreDistributionChart } from "./score-distribution-chart";
import { RecommendationCard } from "./recommendation-card";
import { RealScanBanner } from "./real-scan-banner";
import { useAuditData, useEvaluationData } from "./evaluation-data-provider";
import { EVALUATION_CATEGORIES } from "@/lib/categories";
import { getGradeInfo } from "@/lib/scoring";

const COLUMN_SIZE = Math.ceil(EVALUATION_CATEGORIES.length / 3);
const CATEGORY_COLUMNS = [
  EVALUATION_CATEGORIES.slice(0, COLUMN_SIZE),
  EVALUATION_CATEGORIES.slice(COLUMN_SIZE, COLUMN_SIZE * 2),
  EVALUATION_CATEGORIES.slice(COLUMN_SIZE * 2),
];

export function OverviewDashboard() {
  const data = useAuditData();
  const { parentAuditId, comparisonId } = useEvaluationData();
  const displayUrl = data.websiteUrl.replace(/^https?:\/\//, "");
  const grade = data.overallScore === null ? null : getGradeInfo(data.overallScore);
  const topRecommendations = data.getAllRecommendationsRanked().slice(0, 3);

  return (
    <div className="mx-auto max-w-6xl space-y-8 px-4 py-8 sm:px-6 lg:py-10">
      <div>
        {parentAuditId && <Link href={"/dashboard?" + new URLSearchParams({
          audit: parentAuditId, ...(comparisonId ? { comparison: comparisonId } : {}),
        }).toString()} className="mb-2 inline-block text-sm font-medium text-flag hover:underline">Back to site crawl</Link>}
        <h1 className="font-display text-2xl font-semibold tracking-[-0.01em]">Overview</h1>
        <p className="mt-1 [overflow-wrap:anywhere] text-sm text-muted-foreground">
          {data.isReal ? "Evaluation" : "Sample evaluation"} of {displayUrl} across 12 weighted categories.
        </p>
      </div>

      <RealScanBanner />

      {/* Prominent overall score section */}
      <div className="rounded-lg border border-foreground/12 bg-popover p-5 sm:p-8">
        <div className="flex flex-col gap-5 sm:flex-row sm:items-center sm:gap-8">
          <ScoreGauge score={data.overallScore} gradeLabel={data.grade} tag={grade?.tag ?? null} size={156} />
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2.5">
              <span className="rounded-sm bg-pass/10 px-2.5 py-1 font-mono text-[11px] font-medium uppercase tracking-[0.08em] text-pass">
                {data.auditStatus}
              </span>
              <span className="rounded-sm bg-secondary px-2.5 py-1 font-mono text-[11px] font-medium uppercase tracking-[0.08em] text-muted-foreground">
                {data.isReal ? "Live Audit" : "Demo Audit"}
              </span>
              {data.isReal && data.scoreCoveragePercent !== null && data.scoreCoveragePercent < 100 && (
                <span className="rounded-sm bg-flag/10 px-2.5 py-1 font-mono text-[11px] font-medium uppercase tracking-[0.08em] text-flag">
                  {data.scoreCoveragePercent}% coverage
                </span>
              )}
            </div>
            <p className="mt-3 break-all font-mono text-sm text-muted-foreground">{data.websiteUrl}</p>
            <p className="mt-3 max-w-2xl text-[15px] leading-relaxed text-foreground/85">{data.summary}</p>
          </div>
        </div>
      </div>

      <section className="flex flex-wrap items-end justify-between gap-4 rounded-lg border border-border bg-popover p-5">
        <div className="min-w-0">
          <h2 className="font-display text-lg font-semibold">GEO Readiness</h2>
          <p className="mt-2 font-mono text-3xl font-semibold tabular-nums">
            {data.geo?.score ?? "—"} <span className="text-sm font-normal text-muted-foreground">{data.geo?.score == null ? "Unscored" : "/ 100"}</span>
          </p>
          {data.geo?.coverage_percent != null && <p className="mt-1 text-xs text-muted-foreground">{data.geo.coverage_percent}% evidence coverage</p>}
        </div>
        <DashboardLink href="/dashboard/geo" className="inline-flex items-center gap-1.5 text-sm font-medium text-flag hover:underline">
          View evidence <ArrowRight className="size-3.5" />
        </DashboardLink>
      </section>

      <EvaluationSummaryStats />

      <div className="grid gap-6 lg:grid-cols-[1.3fr_1fr]">
        <div className="min-w-0 rounded-lg border border-foreground/12 bg-popover p-4 sm:p-7">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="font-display text-lg font-semibold tracking-[-0.01em]">Score Distribution</h2>
            <DashboardLink
              href="/dashboard/evaluation"
              className="inline-flex items-center gap-1.5 text-sm font-medium text-flag hover:text-flag/80"
            >
              Full table
              <ArrowRight className="size-3.5" />
            </DashboardLink>
          </div>
          <p className="mt-1 text-sm text-muted-foreground">All 12 categories, ranked by score.</p>
          <div className="mt-4">
            <ScoreDistributionChart />
          </div>
        </div>

        <div className="min-w-0 rounded-lg border border-foreground/12 bg-popover p-4 sm:p-7">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="font-display text-lg font-semibold tracking-[-0.01em]">Top Recommendations</h2>
            <DashboardLink
              href="/dashboard/recommendations"
              className="inline-flex items-center gap-1.5 text-sm font-medium text-flag hover:text-flag/80"
            >
              All
              <ArrowRight className="size-3.5" />
            </DashboardLink>
          </div>
          <div className="mt-1">
            {topRecommendations.length === 0 ? (
              <p className="py-6 text-sm text-muted-foreground">No recommendations were generated from the available findings.</p>
            ) : (
              topRecommendations.map((rec) => (
                <RecommendationCard
                  key={`${rec.categoryId}-${rec.issueId ?? rec.title}`}
                  categoryId={rec.categoryId}
                  categoryName={rec.categoryName}
                  title={rec.title}
                  why={rec.why}
                  how={rec.how}
                  expectedImpact={rec.expectedImpact}
                  topSeverity={rec.topSeverity}
                  priority={rec.priority}
                  estimatedEffort={rec.estimatedEffort}
                  checkId={rec.checkId}
                  affectedUrls={rec.affectedUrls}
                  evidence={rec.evidenceDetail}
                  fix={rec.fix}
                />
              ))
            )}
          </div>
        </div>
      </div>

      <div className="rounded-lg border border-foreground/12 bg-popover p-4 sm:p-7">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="font-display text-lg font-semibold tracking-[-0.01em]">Category Scores</h2>
          <DashboardLink
            href="/dashboard/categories"
            className="inline-flex items-center gap-1.5 text-sm font-medium text-flag hover:text-flag/80"
          >
            Analyze categories
            <ArrowRight className="size-3.5" />
          </DashboardLink>
        </div>
        <div className="mt-4 grid grid-cols-1 gap-x-8 sm:grid-cols-2 lg:grid-cols-3">
          {CATEGORY_COLUMNS.map((column, columnIndex) => (
            <div key={columnIndex} className="flex flex-col divide-y divide-border">
              {column.map((category) => {
                const score = data.scores[category.id] ?? null;
                const Icon = category.icon;
                return (
                  <DashboardLink
                    key={category.id}
                    href={`/dashboard/categories?id=${category.id}`}
                    className="flex items-center justify-between gap-3 py-3 transition-colors hover:text-flag"
                  >
                    <span className="flex min-w-0 items-center gap-2.5">
                      <Icon className="size-4 shrink-0 text-muted-foreground" strokeWidth={1.75} />
                      <span className="truncate text-sm text-foreground/85">{category.shortName}</span>
                    </span>
                    <span className="flex shrink-0 items-center gap-2">
                      <span className="font-mono text-sm font-medium tabular-nums">{score ?? "—"}</span>
                      <GradeChip score={score} />
                    </span>
                  </DashboardLink>
                );
              })}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
