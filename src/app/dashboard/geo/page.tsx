"use client";

import { useEvaluationData } from "@/components/dashboard/evaluation-data-provider";
import { RecommendationCard } from "@/components/dashboard/recommendation-card";
import { EvidenceDetails } from "@/components/dashboard/evidence-details";

const POLICY_PURPOSES = {
  search: "Search",
  training: "Training",
  training_and_grounding: "Training and grounding",
};

export default function GeoPage() {
  const { data, siteReport } = useEvaluationData();
  const geo = data?.geo ?? siteReport?.geo;
  const labels = { passed: "Passed", failed: "Needs attention", unavailable: "Inconclusive" };
  return (
    <div className="mx-auto max-w-5xl space-y-7 px-4 py-8 sm:px-6 lg:py-10">
      <div>
        <h1 className="font-display text-2xl font-semibold tracking-tight">GEO Readiness</h1>
        <p className="mt-1 text-sm text-muted-foreground">Observable signals that help AI systems discover and interpret a website.</p>
      </div>
      <section className="rounded-lg border border-border bg-popover p-6">
        <h2 className="font-display text-lg font-semibold">Readiness score</h2>
        <p className="mt-2 font-mono text-3xl font-semibold">{geo?.score == null ? "Unscored" : geo.score + " / 100"}</p>
        {geo?.coverage_percent != null && <p className="mt-1 text-sm text-muted-foreground">{geo.coverage_percent}% evidence coverage · Rubric {geo.rubric_version}</p>}
        {geo?.pages_measured != null && <p className="mt-1 text-xs text-muted-foreground">{geo.pages_measured} pages measured</p>}
        {!geo && <p className="mt-2 text-sm text-muted-foreground">This report has no GEO observations.</p>}
      </section>
      {Boolean(geo?.crawler_policies?.length) && (
        <section>
          <h2 className="font-display text-lg font-semibold">Observed crawler policies</h2>
          <div className="mt-3 overflow-x-auto rounded-lg border border-border bg-popover">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-border text-xs text-muted-foreground">
                <tr>{["Crawler", "Purpose", "Path", "Policy", "Matched rule"].map((label) => <th key={label} scope="col" className="p-3">{label}</th>)}</tr>
              </thead>
              <tbody className="divide-y divide-border">
                {geo?.crawler_policies?.map((policy) => (
                  <tr key={policy.agent + policy.path}>
                    <th scope="row" className="p-3 font-mono font-medium">{policy.agent}</th>
                    <td className="p-3">{POLICY_PURPOSES[policy.purpose]}</td>
                    <td className="max-w-52 break-all p-3 font-mono text-xs">{policy.path}</td>
                    <td className="p-3 capitalize">{policy.status}</td>
                    <td className="max-w-64 break-all p-3 font-mono text-xs">{policy.matched_rule ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
      {geo && (
        <section>
          <h2 className="font-display text-lg font-semibold">Checks</h2>
          <div className="mt-3 divide-y divide-border rounded-lg border border-border bg-popover">
            {geo.checks.map((check) => {
              const finding = geo.issues.find((issue) => issue.evidence.extra?.check_id === check.check_id);
              const recommendation = geo.recommendations.find((item) => item.check_id === check.check_id);
              return <div key={check.check_id} className="p-4">
                <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
                  <h3 className="font-medium">{check.label}</h3>
                  <span className="font-mono text-xs text-muted-foreground">{labels[check.status]}</span>
                </div>
                {check.detail && <p className="mt-1 whitespace-pre-wrap text-sm text-muted-foreground">{check.detail}</p>}
                <EvidenceDetails checkId={check.check_id}
                  affectedUrls={check.affected_urls ?? recommendation?.affected_urls}
                  evidence={check.evidence ?? finding?.evidence} />
              </div>;
            })}
          </div>
        </section>
      )}
      {geo && geo.recommendations.length > 0 && (
        <section>
          <h2 className="font-display text-lg font-semibold">Recommended fixes</h2>
          <div className="mt-3 rounded-lg border border-border bg-popover px-5">
            {geo.recommendations.map((fix) => {
              const severity = geo.issues.find((issue) => issue.issue_id === fix.issue_id)?.severity;
              return <RecommendationCard key={fix.issue_id} categoryId="geo" categoryName="GEO"
                title={fix.title} why={fix.why_it_matters} how={fix.how_to_fix.join(" ")} expectedImpact={fix.expected_benefit}
                topSeverity={severity && severity !== "informational" ? severity : "low"}
                priority={fix.priority} estimatedEffort={fix.estimated_effort}
                checkId={fix.check_id} affectedUrls={fix.affected_urls ?? [fix.affected_url]} evidence={fix.evidence} fix={fix.fix} expanded />;
            })}
          </div>
        </section>
      )}
    </div>
  );
}
