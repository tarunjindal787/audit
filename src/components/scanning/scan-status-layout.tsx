import type { ReactNode } from "react";
import Link from "next/link";
import { AlertCircle, CheckCircle2, Clock3, History, Loader2, Plus } from "lucide-react";
import { buttonVariants } from "@/components/ui/button";
import { Wordmark } from "@/components/shared/brand-mark";
import type { AuditStatus } from "@/lib/platform-api";

const statusDisplay = {
  queued: { label: "Queued", icon: Clock3, className: "bg-secondary text-muted-foreground" },
  running: { label: "In progress", icon: Loader2, className: "bg-flag/10 text-flag" },
  completed: { label: "Complete", icon: CheckCircle2, className: "bg-pass/10 text-pass" },
  failed: { label: "Failed", icon: AlertCircle, className: "bg-critical/10 text-critical" },
  interrupted: { label: "Interrupted", icon: AlertCircle, className: "bg-critical/10 text-critical" },
} satisfies Record<AuditStatus, { label: string; icon: typeof Clock3; className: string }>;

export function ScanStatusLayout({
  title,
  description,
  children,
}: {
  title: string;
  description?: string;
  children: ReactNode;
}) {
  return (
    <main className="flex min-h-dvh flex-col items-center bg-report-ruling px-4 py-8 sm:px-6 sm:py-14">
      <Link href="/" aria-label="WebRate AI home" className="mb-8 sm:mb-12"><Wordmark /></Link>
      <div className="w-full max-w-2xl">
        <header className="mb-6 text-center sm:mb-8">
          <h1 className="font-display text-2xl font-semibold tracking-tight text-balance sm:text-3xl">{title}</h1>
          {description && <p className="mx-auto mt-2 max-w-md text-sm leading-relaxed text-muted-foreground">{description}</p>}
        </header>
        <div className="grid gap-4">{children}</div>
      </div>
    </main>
  );
}

export function ScanStatusCard({
  roleLabel,
  scope,
  target,
  id,
  idLabel,
  status,
  progress,
  stage,
  failure,
  children,
}: {
  roleLabel?: string;
  scope: string;
  target: string;
  id?: string | null;
  idLabel?: string;
  status: AuditStatus;
  progress?: number;
  stage?: string | null;
  failure?: { title: string; detail: string };
  children?: ReactNode;
}) {
  const { label, className, icon: StatusIcon } = statusDisplay[status];
  const running = status === "running";

  return (
    <section aria-label={roleLabel ? `${roleLabel} audit progress` : "Audit progress"} className="min-w-0 rounded-lg border border-border bg-popover p-4 shadow-sm sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <p className="text-sm font-semibold">
          {roleLabel && <span className="mr-2 text-muted-foreground">{roleLabel}</span>}
          {scope}
        </p>
        <span className={`inline-flex items-center gap-1.5 rounded-sm px-2.5 py-1 text-xs font-medium ${className}`}>
          <StatusIcon aria-hidden="true" className={running ? "size-3.5 motion-safe:animate-spin" : "size-3.5"} />
          {label}
        </span>
      </div>
      <dl className="mt-4 grid gap-3 border-y border-border py-4">
        <div className="grid min-w-0 gap-x-3 gap-y-1 sm:grid-cols-[5.5rem_minmax(0,1fr)] sm:items-baseline">
          <dt className="text-xs text-muted-foreground">Target URL</dt>
          <dd className="font-mono text-sm font-medium wrap-anywhere">{target}</dd>
        </div>
        {id && (
          <div className="grid min-w-0 gap-x-3 gap-y-1 sm:grid-cols-[5.5rem_minmax(0,1fr)] sm:items-baseline">
            <dt className="text-xs text-muted-foreground">{idLabel ?? "Scan ID"}</dt>
            <dd className="font-mono text-xs text-muted-foreground wrap-anywhere">{id}</dd>
          </div>
        )}
      </dl>
      {progress !== undefined && (
        <div className="mt-4">
          <div className="mb-2 flex items-start justify-between gap-3 text-xs text-muted-foreground">
            <span role="status" className="leading-relaxed">{stage || label}</span>
            <span className="shrink-0 font-mono tabular-nums">{progress}%</span>
          </div>
          <progress
            aria-label={roleLabel ? `${roleLabel} audit progress` : "Audit progress"}
            className={`block h-2 w-full appearance-none overflow-hidden rounded-full bg-secondary [&::-webkit-progress-bar]:bg-secondary ${failure ? "[&::-moz-progress-bar]:bg-critical [&::-webkit-progress-value]:bg-critical" : "[&::-moz-progress-bar]:bg-flag [&::-webkit-progress-value]:bg-flag"}`}
            max={100}
            value={progress}
          />
        </div>
      )}
      {failure && <ScanFailure title={failure.title} detail={failure.detail} className="mt-4" />}
      {children && <div className="mt-4">{children}</div>}
    </section>
  );
}

export function ScanFailure({ title, detail, className }: { title: string; detail: string; className?: string }) {
  return (
    <div role="alert" className={`flex min-w-0 items-start gap-3 rounded-md border border-critical/25 bg-critical/5 p-3.5 ${className ?? ""}`}>
      <AlertCircle aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-critical" />
      <div className="min-w-0">
        <p className="text-sm font-semibold text-critical">{title}</p>
        <p className="mt-1 text-sm leading-relaxed text-muted-foreground wrap-anywhere">{detail}</p>
      </div>
    </div>
  );
}

export function ScanStatusLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <Link href={href} className={buttonVariants({ variant: "ghost", className: "min-h-11" })}>
      {children}
    </Link>
  );
}

export function ScanStatusFooter() {
  return (
    <nav aria-label="Audit navigation" className="flex flex-wrap items-center justify-center gap-1 sm:gap-3">
      <ScanStatusLink href="/dashboard/history"><History aria-hidden="true" />Audit history</ScanStatusLink>
      <ScanStatusLink href="/"><Plus aria-hidden="true" />Start a new audit</ScanStatusLink>
    </nav>
  );
}
