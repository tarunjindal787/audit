"use client";

import { useState } from "react";
import { RecommendationCard } from "@/components/dashboard/recommendation-card";
import { useAuditData } from "@/components/dashboard/evaluation-data-provider";
import type { RecommendationBucket } from "@/lib/evaluation-api";

const BUCKET_TABS: { id: RecommendationBucket | "all"; label: string }[] = [
  { id: "all", label: "All" },
  { id: "critical_fix", label: "Critical Fixes" },
  { id: "quick_win", label: "Quick Wins" },
  { id: "long_term", label: "Long-Term" },
];

export default function RecommendationsPage() {
  const data = useAuditData();
  const [activeBucket, setActiveBucket] = useState<RecommendationBucket | "all">("all");
  const allRecommendations = data.getAllRecommendationsRanked();
  const hasBucketData = data.isReal && allRecommendations.some((r) => r.bucket);
  const recommendations = hasBucketData && activeBucket !== "all"
    ? allRecommendations.filter((r) => r.bucket === activeBucket)
    : allRecommendations;
  const highPriorityCount = data
    .getAllIssues()
    .filter((i) => i.severity === "critical" || i.severity === "high").length;

  return (
    <div className="mx-auto max-w-4xl space-y-6 px-4 py-8 sm:px-6 lg:py-10">
      <div>
        <h1 className="font-display text-2xl font-semibold tracking-[-0.01em]">Recommendations</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          {allRecommendations.length} recommendations ranked by severity. {highPriorityCount} critical or high-severity findings.
        </p>
      </div>

      {hasBucketData && (
        <div aria-label="Filter recommendations" role="group" className="flex flex-wrap gap-2">
          {BUCKET_TABS.map((tab) => (
            <button
              key={tab.id}
              type="button"
              aria-pressed={activeBucket === tab.id}
              onClick={() => setActiveBucket(tab.id)}
              className={`min-h-9 rounded-md px-3 py-1.5 font-mono text-xs font-medium uppercase tracking-[0.06em] transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring ${
                activeBucket === tab.id
                  ? "bg-flag text-primary-foreground"
                  : "bg-secondary text-muted-foreground hover:text-foreground"
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>
      )}

      {recommendations.length === 0 ? (
        <div className="rounded-lg border border-foreground/12 bg-popover px-6 py-10 text-center text-sm text-muted-foreground">
          {allRecommendations.length === 0
            ? "No recommendations were generated from the available findings."
            : "No recommendations in this group."}
        </div>
      ) : (
        <div className="grid gap-4">
          {recommendations.map((rec) => (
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
              expanded
            />
          ))}
        </div>
      )}
    </div>
  );
}
