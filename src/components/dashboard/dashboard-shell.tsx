"use client";

import { Suspense, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { CircleAlert, Globe, History, LoaderCircle, Menu } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Wordmark } from "@/components/shared/brand-mark";
import { SidebarNav } from "./sidebar-nav";
import { EvaluationDataProvider, useEvaluationData } from "./evaluation-data-provider";
import { SiteAuditOverview } from "./site-audit-overview";
import { RetryAuditButton } from "@/components/scanning/retry-audit-button";

export function DashboardShell({ children }: { children: React.ReactNode }) {
  return (
    <Suspense fallback={<div className="min-h-screen bg-background" />}>
      <EvaluationDataProvider>
        <ShellBody>{children}</ShellBody>
      </EvaluationDataProvider>
    </Suspense>
  );
}

function ShellBody({ children }: { children: React.ReactNode }) {
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const { data, phase, errorMessage, retryEvaluation, audit, siteReport, comparisonId } = useEvaluationData();
  const pathname = usePathname();
  const isRawScan = pathname === "/dashboard/raw-scan";
  const needsAudit = !["/dashboard/raw-scan", "/dashboard/settings", "/dashboard/history", "/dashboard/compare"].includes(pathname);
  const showSiteReport = Boolean(audit && siteReport && needsAudit && pathname !== "/dashboard/geo");
  const failedAudit = audit && ["failed", "interrupted"].includes(audit.status) ? audit : null;
  const modeLabel = phase === "demo" ? "Demo Audit" : siteReport ? "Site Crawl" : "Live Evaluation";
  const headerLabel = pathname === "/dashboard/history" ? "Audit history"
    : pathname === "/dashboard/compare" ? "Competitor comparison"
    : pathname === "/dashboard/settings" ? "Settings"
    : isRawScan ? "Raw Scan"
    : ((data?.websiteUrl ?? audit?.target_url)?.replace(/^https?:\/\//, "") ?? "Website audit");

  return (
    <div className="flex min-h-screen bg-background">
      <aside className="no-print hidden w-64 shrink-0 border-r border-border bg-secondary/30 lg:flex lg:flex-col">
        <div className="flex h-16 items-center px-5">
          <Link href="/">
            <Wordmark />
          </Link>
        </div>
        <div className="flex-1 py-2">
          <SidebarNav />
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="no-print sticky top-0 z-40 flex h-16 items-center gap-2 border-b border-border bg-background/95 px-3 backdrop-blur-sm sm:gap-4 sm:px-6">
          <Button
            variant="ghost"
            size="icon"
            className="size-10 lg:hidden"
            aria-label="Open navigation"
            onClick={() => setMobileNavOpen(true)}
          >
            <Menu className="size-5" />
          </Button>

          <div className="flex min-w-0 flex-1 items-center gap-2.5">
            <Globe aria-hidden="true" className="hidden size-4 shrink-0 text-muted-foreground sm:block" />
            <div className="flex min-w-0 flex-col gap-x-2.5 md:flex-row md:items-center">
              <span className="truncate font-mono text-sm text-foreground/85" title={headerLabel}>{headerLabel}</span>
            {needsAudit && phase !== "empty" && (
                <span className="shrink-0 self-start rounded-sm font-mono text-[10px] font-medium uppercase tracking-[0.08em] text-muted-foreground md:self-auto md:bg-secondary md:px-2 md:py-0.5">
                  {modeLabel}
                </span>
              )}
            </div>
          </div>

          <Button
            variant="outline"
            size="sm"
            nativeButton={false}
            className="hidden sm:inline-flex"
            render={<Link href="/" />}
          >
            Back to Site
          </Button>
        </header>

        <main className="flex-1 bg-background">
          {needsAudit && phase === "empty" && (
            <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
              <section aria-labelledby="audit-empty-heading" className="rounded-lg border border-border bg-popover p-5 sm:p-7">
                <h1 id="audit-empty-heading" className="font-display text-xl font-semibold">No audit selected</h1>
                <p className="mt-1 text-sm leading-relaxed text-muted-foreground">Start a website audit or reopen a saved report from history.</p>
                <div className="mt-4 flex flex-wrap items-center gap-2">
                  <Button nativeButton={false} render={<Link href="/" />}>Start a new audit</Button>
                  <Button variant="outline" nativeButton={false} render={<Link href="/dashboard/history" />}><History className="size-4" />Audit history</Button>
                </div>
              </section>
            </div>
          )}
          {needsAudit && phase === "loading" && (
            <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-popover p-4">
                <p role="status" className="flex items-center gap-2 text-sm text-muted-foreground">
                  <LoaderCircle aria-hidden="true" className="size-4 shrink-0 animate-spin motion-reduce:animate-none" />
                  Loading your website evaluation…
                </p>
                {audit && <Button size="sm" variant="outline" nativeButton={false} render={<Link href={"/scanning?audit=" + encodeURIComponent(audit.audit_id)} />}>Track audit progress</Button>}
              </div>
            </div>
          )}
          {needsAudit && phase === "evaluation-error" && !showSiteReport && (
            <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
              <section aria-labelledby="audit-error-heading" className="rounded-lg border border-border bg-popover p-5 sm:p-7">
                <div className="flex items-start gap-3">
                  <CircleAlert aria-hidden="true" className="mt-0.5 size-5 shrink-0 text-critical" />
                  <div className="min-w-0">
                    <h1 id="audit-error-heading" className="font-display text-xl font-semibold">
                      {failedAudit ? (failedAudit.mode === "crawl" ? "Site crawl details" : "Single-page audit details") : "Audit report unavailable"}
                    </h1>
                    <p role="alert" className="mt-1 [overflow-wrap:anywhere] text-sm leading-relaxed text-critical">{errorMessage}</p>
                  </div>
                </div>
                {failedAudit && (
                  <dl className="mt-5 grid gap-4 rounded-md border border-border bg-secondary/35 p-4 text-sm sm:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
                    <div><dt className="text-xs text-muted-foreground">Target URL</dt><dd className="mt-1 [overflow-wrap:anywhere] font-mono">{failedAudit.target_url}</dd></div>
                    <div><dt className="text-xs text-muted-foreground">Audit ID</dt><dd className="mt-1 [overflow-wrap:anywhere] font-mono">{failedAudit.audit_id}</dd></div>
                  </dl>
                )}
                <div className="mt-5 flex flex-wrap items-center gap-2">
                  {failedAudit ? <RetryAuditButton key={failedAudit.audit_id} audit={failedAudit} allowSinglePage />
                    : <Button variant="outline" onClick={retryEvaluation}>Retry evaluation</Button>}
                  <Button variant="outline" nativeButton={false} render={<Link href="/dashboard/history" />}><History className="size-4" />Audit history</Button>
                  <Button variant="ghost" nativeButton={false} render={<Link href="/" />}>Start a new audit</Button>
                </div>
              </section>
            </div>
          )}
          {showSiteReport && audit && siteReport && <SiteAuditOverview audit={audit} report={siteReport} comparisonId={comparisonId} />}
          {!showSiteReport && (!needsAudit || data || siteReport) && children}
        </main>
      </div>

      <Sheet open={mobileNavOpen} onOpenChange={setMobileNavOpen}>
        <SheetContent side="left" className="w-[min(280px,100vw)] overflow-y-auto p-0">
          <SheetHeader className="h-16 justify-center border-b border-border px-5">
            <SheetTitle><Link href="/" aria-label="WebRate home"><Wordmark /></Link></SheetTitle>
          </SheetHeader>
          <div className="py-2">
            <SidebarNav onNavigate={() => setMobileNavOpen(false)} />
          </div>
        </SheetContent>
      </Sheet>
    </div>
  );
}
