"use client";

import { TrendingUp, TrendingDown, AlertTriangle, Flame } from "lucide-react";
import { EVALUATION_CATEGORIES } from "@/lib/categories";
import { useAuditData } from "./evaluation-data-provider";

export function EvaluationSummaryStats() {
  const data = useAuditData();

  const ranked = EVALUATION_CATEGORIES.flatMap((category) => {
    const score = data.scores[category.id];
    return score === undefined ? [] : [{ name: category.name, score }];
  }).sort((a, b) => b.score - a.score);
  const strongest = ranked[0];
  const weakest = ranked[ranked.length - 1];
  const allIssues = data.getAllIssues();
  const totalIssues = allIssues.length;
  const highPriority = allIssues.filter((i) => i.severity === "critical" || i.severity === "high").length;

  const stats = [
    {
      label: "Strongest Category",
      value: strongest?.name ?? "—",
      meta: strongest ? `${strongest.score} / 100` : "Unscored",
      icon: TrendingUp,
      tone: "text-pass",
    },
    {
      label: "Weakest Category",
      value: weakest?.name ?? "—",
      meta: weakest ? `${weakest.score} / 100` : "Unscored",
      icon: TrendingDown,
      tone: "text-flag",
    },
    {
      label: "Issues Found",
      value: String(totalIssues),
      meta: "across all categories",
      icon: AlertTriangle,
      tone: "text-muted-foreground",
    },
    {
      label: "High-Priority Items",
      value: String(highPriority),
      meta: "critical + high severity",
      icon: Flame,
      tone: "text-critical",
    },
  ];

  return (
    <div className="grid grid-cols-1 gap-px overflow-hidden rounded-lg border border-foreground/12 bg-border sm:grid-cols-2 lg:grid-cols-4">
      {stats.map((stat) => (
        <div key={stat.label} className="bg-popover p-5">
          <div className="flex items-center gap-2">
            <stat.icon className={`size-4 ${stat.tone}`} strokeWidth={1.75} />
            <span className="font-mono text-[11px] font-medium uppercase tracking-[0.08em] text-muted-foreground">
              {stat.label}
            </span>
          </div>
          <p className="mt-3 truncate text-lg font-semibold tracking-[-0.01em]">{stat.value}</p>
          <p className="mt-0.5 text-xs text-muted-foreground">{stat.meta}</p>
        </div>
      ))}
    </div>
  );
}
