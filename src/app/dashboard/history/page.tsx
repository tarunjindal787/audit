"use client";

import { useEffect, useState, type FormEvent } from "react";
import Link from "next/link";
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { getHistory, getTrends, isAuditPending, type AuditMode, type AuditSummary } from "@/lib/platform-api";

type Filters = { domain: string; mode: AuditMode | "" };
type HistoryResult = { key: string; audits: AuditSummary[]; cursor?: string | null; error?: string };
type TrendResult = { key: string; points: AuditSummary[]; error?: string };

export default function HistoryPage() {
  const [domain, setDomain] = useState("");
  const [mode, setMode] = useState<Filters["mode"]>("");
  const [filters, setFilters] = useState<Filters>({ domain: "", mode: "" });
  const [attempt, setAttempt] = useState(0);
  const [history, setHistory] = useState<HistoryResult>();
  const [trend, setTrend] = useState<TrendResult>();
  const [more, setMore] = useState(false);
  const key = [filters.domain, filters.mode, attempt].join("|");
  const active = history?.key === key ? history : undefined;
  const activeTrend = trend?.key === key ? trend : undefined;

  useEffect(() => {
    let cancelled = false;
    getHistory(filters.domain, filters.mode)
      .then((result) => {
        if (!cancelled) setHistory({ key, audits: result.audits, cursor: result.next_cursor });
      })
      .catch((error) => {
        if (!cancelled) setHistory({ key, audits: [], error: error instanceof Error ? error.message : "Could not load audit history." });
      });
    if (filters.domain && filters.mode) {
      getTrends(filters.domain, filters.mode)
        .then((result) => { if (!cancelled) setTrend({ key, points: result.points }); })
        .catch((error) => {
          if (!cancelled) setTrend({ key, points: [], error: error instanceof Error ? error.message : "Could not load score trends." });
        });
    }
    return () => { cancelled = true; };
  }, [filters, key]);

  function filter(event: FormEvent) {
    event.preventDefault();
    setFilters({ domain: domain.trim().toLowerCase(), mode });
    setAttempt((previous) => previous + 1);
  }

  function showDomain(audit: AuditSummary) {
    setDomain(audit.domain);
    setMode(audit.mode);
    setFilters({ domain: audit.domain, mode: audit.mode });
  }

  async function loadMore() {
    if (!active?.cursor) return;
    setMore(true);
    try {
      const page = await getHistory(filters.domain, filters.mode, active.cursor);
      setHistory((previous) => previous?.key === key
        ? { key, audits: [...previous.audits, ...page.audits], cursor: page.next_cursor }
        : previous);
    } catch (error) {
      setHistory((previous) => previous?.key === key
        ? { ...previous, error: error instanceof Error ? error.message : "Could not load more audits." }
        : previous);
    } finally {
      setMore(false);
    }
  }

  return (
    <div className="mx-auto max-w-6xl space-y-8 px-4 py-8 sm:px-6 lg:py-10">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-semibold tracking-tight">Audit history</h1>
          <p className="mt-1 text-sm text-muted-foreground">Reopen saved reports and track measured changes over time.</p>
        </div>
        <Button variant="outline" nativeButton={false} render={<Link href="/" />}>Start a new audit</Button>
      </div>
      <form onSubmit={filter} className="grid items-end gap-3 rounded-lg border border-border bg-popover p-4 sm:grid-cols-[minmax(12rem,1fr)_minmax(8rem,auto)_auto]">
        <div className="min-w-0">
          <label htmlFor="history-domain" className="mb-1.5 block text-sm font-medium">Domain</label>
          <Input id="history-domain" className="h-9 w-full" value={domain} placeholder="example.com" onChange={(event) => setDomain(event.target.value)} />
        </div>
        <div className="min-w-0">
          <label htmlFor="history-mode" className="mb-1.5 block text-sm font-medium">Audit scope</label>
          <select id="history-mode" className="h-9 w-full rounded-md border border-input bg-background px-2 text-sm" value={mode}
            onChange={(event) => setMode(event.target.value as Filters["mode"])}>
            <option value="">All modes</option>
            <option value="single">Single Page</option>
            <option value="crawl">Site Crawl</option>
          </select>
        </div>
        <Button type="submit" size="lg" variant="outline">Filter</Button>
      </form>
      {active?.error && <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-critical/30 bg-critical/5 p-4 text-sm text-critical">
        <p role="alert">{active.error}</p>
        <Button onClick={() => setAttempt((value) => value + 1)} variant="outline" size="sm">Retry history</Button>
      </div>}
      {!active && <p role="status" className="text-sm text-muted-foreground">Loading saved audits…</p>}
      {active && active.audits.length === 0 && !active.error && (
        <p className="rounded-lg border border-border bg-popover p-5 text-sm text-muted-foreground">
          No audits match these filters. <Link href="/" className="font-medium text-flag hover:underline">Start an audit</Link>.
        </p>
      )}
      {active && active.audits.length > 0 && (
        <section aria-labelledby="saved-audits-heading" className="rounded-lg border border-border bg-popover">
          <h2 id="saved-audits-heading" className="border-b border-border px-4 py-3 font-display text-lg font-semibold">Saved audits</h2>
          <ul className="divide-y divide-border">
              {active.audits.map((audit) => (
                <li key={audit.audit_id} className="grid gap-3 px-4 py-4 md:grid-cols-[minmax(0,1.4fr)_minmax(9rem,0.85fr)_auto] md:items-center">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <button type="button" onClick={() => showDomain(audit)} className="max-w-full [overflow-wrap:anywhere] text-left text-sm font-semibold text-flag hover:underline" aria-label={`Filter history for ${audit.domain}`}>{audit.domain}</button>
                      <span className="rounded-sm bg-secondary px-1.5 py-0.5 text-xs capitalize text-muted-foreground">{audit.status}</span>
                    </div>
                    <p className="mt-1 [overflow-wrap:anywhere] font-mono text-xs text-muted-foreground">{audit.target_url}</p>
                    <p className="mt-1.5 text-xs text-muted-foreground">
                      {audit.mode === "crawl" ? "Site Crawl" : "Single Page"} · <time dateTime={audit.created_at}>{new Date(audit.created_at).toLocaleString()}</time>
                    </p>
                  </div>
                  <dl className="grid max-w-48 grid-cols-2 gap-2 text-sm">
                    <div><dt className="text-xs text-muted-foreground">Overall</dt><dd className="mt-0.5 font-mono tabular-nums">{audit.overall_score ?? <abbr className="no-underline" title="Unscored">—</abbr>}</dd></div>
                    <div><dt className="text-xs text-muted-foreground">GEO</dt><dd className="mt-0.5 font-mono tabular-nums">{audit.geo_score ?? <abbr className="no-underline" title="Unscored">—</abbr>}</dd></div>
                  </dl>
                  <div className="flex flex-wrap items-center gap-2">
                    <Button variant="outline" size="sm" nativeButton={false} render={<Link href={(isAuditPending(audit) ? "/scanning?audit=" : "/dashboard?audit=") + encodeURIComponent(audit.audit_id)} />}>
                      {isAuditPending(audit) ? "Track audit" : audit.status === "completed" ? "Open report" : "View details"}
                    </Button>
                    {audit.comparison_id && <Button variant="ghost" size="sm" nativeButton={false} render={<Link href={"/dashboard/compare?" + new URLSearchParams({
                      comparison: audit.comparison_id, audit: audit.audit_id,
                    }).toString()} />}>Compare</Button>}
                  </div>
                </li>
              ))}
          </ul>
          {active.cursor && <div className="border-t border-border p-3">
            <Button onClick={() => void loadMore()} variant="outline" size="sm" disabled={more}>{more ? "Loading…" : "Load more"}</Button>
          </div>}
        </section>
      )}
      <section className="rounded-lg border border-border bg-popover p-5">
        <h2 className="font-display text-lg font-semibold">Score trends</h2>
        {!filters.domain || !filters.mode ? <p className="mt-2 text-sm text-muted-foreground">Select a domain and audit mode to view its trend.</p>
          : !activeTrend ? <p role="status" className="mt-2 text-sm text-muted-foreground">Loading score trends…</p>
          : activeTrend.error ? <p role="alert" className="mt-2 text-sm text-critical">{activeTrend.error}</p>
          : <ScoreTrend points={activeTrend.points} />}
      </section>
    </div>
  );
}

function ScoreTrend({ points }: { points: AuditSummary[] }) {
  const ordered = [...points].sort((first, second) => first.created_at.localeCompare(second.created_at));
  const latestOverall = ordered.findLast((point) => point.overall_score != null);
  const latestGeo = ordered.findLast((point) => point.geo_score != null);
  const data = ordered.map((point) => ({
    date: new Date(point.created_at).toLocaleDateString(),
    overall: latestOverall && point.scoring_config_version === latestOverall.scoring_config_version ? point.overall_score ?? null : null,
    geo: latestGeo && point.geo_rubric_version === latestGeo.geo_rubric_version ? point.geo_score ?? null : null,
  }));
  if (!latestOverall && !latestGeo) return <p className="mt-2 text-sm text-muted-foreground">No scored audits are available for these filters.</p>;
  return (
    <div>
      <p className="mb-4 mt-1 text-xs text-muted-foreground">Scores use the latest rubric version for each series. Gaps indicate unavailable or incomparable scores.</p>
      <div className="h-52 min-w-0" aria-label="Line chart showing overall and GEO scores over time">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ left: 0, right: 15, top: 10, bottom: 0 }}>
            <CartesianGrid stroke="var(--border)" vertical={false} />
            <XAxis dataKey="date" tick={{ fontSize: 11 }} minTickGap={25} />
            <YAxis domain={[0, 100]} tick={{ fontSize: 11 }} width={32} />
            <Tooltip />
            <Legend />
            <Line dataKey="overall" name="Overall" stroke="var(--flag)" strokeWidth={2} />
            <Line dataKey="geo" name="GEO" stroke="var(--pass)" strokeWidth={2} />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
