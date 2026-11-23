import { getGradeInfo } from "@/lib/scoring";

const BG_SOFT: Record<string, string> = {
  pass: "bg-pass/10 text-pass",
  flag: "bg-flag/10 text-flag",
  critical: "bg-critical/10 text-critical",
};

export function GradeChip({ score, className = "" }: { score: number | null; className?: string }) {
  const grade = score === null ? null : getGradeInfo(score);
  return (
    <span
      className={`inline-flex items-center rounded-sm px-2 py-0.5 font-mono text-[10px] font-medium uppercase tracking-[0.08em] ${grade ? BG_SOFT[grade.tag] : "bg-secondary text-muted-foreground"} ${className}`}
    >
      {grade?.label ?? "Unscored"}
    </span>
  );
}

export function ScoreBar({ score, className = "" }: { score: number | null; className?: string }) {
  return (
    <div aria-hidden="true" className={`h-[5px] w-full rounded-sm bg-border ${className}`}>
      {score !== null && (
        <div className={`h-full rounded-sm ${getGradeInfo(score).bgClass}`} style={{ width: `${Math.max(0, Math.min(100, score))}%` }} />
      )}
    </div>
  );
}
