"use client";

import { DashboardLink } from "./dashboard-link";
import { ArrowRight, ScanLine } from "lucide-react";
import { useEvaluationData } from "./evaluation-data-provider";

export function RealScanBanner() {
  const { scanId } = useEvaluationData();
  if (!scanId) return null;

  return (
    <DashboardLink
      href="/dashboard/raw-scan"
      className="flex items-center justify-between gap-3 rounded-lg border border-flag/30 bg-flag/5 px-5 py-3.5 text-sm transition-colors hover:bg-flag/10"
    >
      <span className="flex items-center gap-2.5 text-foreground/85">
        <ScanLine className="size-4 text-flag" />
        Screenshots and technical evidence from the latest scan
      </span>
      <span className="flex shrink-0 items-center gap-1 font-medium text-flag">
        View raw scan data
        <ArrowRight className="size-3.5" />
      </span>
    </DashboardLink>
  );
}
