"use client";

import { Suspense, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Menu, Globe } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Wordmark } from "@/components/shared/brand-mark";
import { SidebarNav } from "./sidebar-nav";
import { EvaluationDataProvider, useEvaluationData } from "./evaluation-data-provider";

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
  const { data, phase, errorMessage, retryEvaluation } = useEvaluationData();
  const pathname = usePathname();
  const isRawScan = pathname === "/dashboard/raw-scan";
  const needsAudit = !isRawScan && pathname !== "/dashboard/settings";
  const modeLabel = phase === "demo" ? "Demo Audit" : "Live Evaluation";

  return (
    <div className="flex min-h-screen bg-background">
      <aside className="hidden w-64 shrink-0 border-r border-border bg-secondary/30 lg:flex lg:flex-col">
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
        <header className="sticky top-0 z-40 flex h-16 items-center gap-4 border-b border-border bg-background/95 px-4 backdrop-blur-sm sm:px-6">
          <Button
            variant="ghost"
            size="icon"
            className="lg:hidden"
            aria-label="Open navigation"
            onClick={() => setMobileNavOpen(true)}
          >
            <Menu className="size-5" />
          </Button>

          <div className="flex min-w-0 flex-1 items-center gap-2.5">
            <Globe className="size-4 shrink-0 text-muted-foreground" />
            <span className="truncate font-mono text-sm text-foreground/85">
              {isRawScan ? "Raw Scan" : (data?.websiteUrl.replace(/^https?:\/\//, "") ?? "Website audit")}
            </span>
            {!isRawScan && (
              <span className="shrink-0 rounded-sm bg-secondary px-2 py-0.5 font-mono text-[10px] font-medium uppercase tracking-[0.08em] text-muted-foreground">
                {modeLabel}
              </span>
            )}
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
          {needsAudit && phase === "loading" && (
            <p role="status" className="border-b border-border px-4 py-3 text-sm text-muted-foreground sm:px-6">
              Loading your website evaluation…
            </p>
          )}
          {needsAudit && phase === "evaluation-error" && (
            <div className="border-b border-critical/30 bg-critical/5 px-4 py-3 sm:px-6">
              <p role="alert" className="text-sm text-critical">{errorMessage}</p>
              <div className="mt-3 flex flex-wrap items-center gap-4">
                <Button size="sm" variant="outline" onClick={retryEvaluation}>Retry evaluation</Button>
                <Link href="/" className="text-sm font-medium underline underline-offset-4">Start a new scan</Link>
              </div>
            </div>
          )}
          {(!needsAudit || data) && children}
        </main>
      </div>

      <Sheet open={mobileNavOpen} onOpenChange={setMobileNavOpen}>
        <SheetContent side="left" className="w-[280px] p-0">
          <SheetHeader className="h-16 justify-center border-b border-border px-5">
            <SheetTitle>
              <Wordmark />
            </SheetTitle>
          </SheetHeader>
          <div className="py-2">
            <SidebarNav onNavigate={() => setMobileNavOpen(false)} />
          </div>
        </SheetContent>
      </Sheet>
    </div>
  );
}
