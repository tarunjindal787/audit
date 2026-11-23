import type { Evidence } from "@/lib/evaluation-api";

interface EvidenceDetailsProps {
  checkId?: string | null;
  affectedUrls?: string[];
  evidence?: Evidence | null;
}

export function EvidenceDetails({ checkId, affectedUrls = [], evidence }: EvidenceDetailsProps) {
  const rows = [
    { label: "Failed check", value: checkId },
    ...affectedUrls.map((url) => ({ label: "Affected URL", value: url })),
    { label: "Element", value: evidence?.element },
    { label: "Selector", value: evidence?.selector },
    { label: "Observed", value: evidence?.observed_value === undefined ? undefined : JSON.stringify(evidence.observed_value) },
    { label: "Expected", value: evidence?.expected_value === undefined ? undefined : JSON.stringify(evidence.expected_value) },
    ...Object.entries(evidence?.extra ?? {}).map(([label, value]) => ({ label, value: JSON.stringify(value) })),
  ].filter(({ value }) => value !== undefined && value !== null);

  if (!rows.length) return null;

  return (
    <details className="mt-2.5">
      <summary className="cursor-pointer text-xs font-medium text-muted-foreground hover:text-foreground">
        View finding evidence
      </summary>
      <dl className="mt-2 space-y-1 rounded-sm bg-secondary/40 p-3 font-mono text-xs text-foreground/80">
        {rows.map(({ label, value }) => (
          <div key={`${label}-${value}`}>
            <dt className="inline text-muted-foreground">{label}{" · "}</dt>
            <dd className="inline break-all">{value}</dd>
          </div>
        ))}
      </dl>
    </details>
  );
}
