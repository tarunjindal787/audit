"use client";

import { useRef, useState, useTransition, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import { motion } from "framer-motion";
import { ArrowRight, CircleAlert, LoaderCircle, ShieldCheck } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { InspectionSeal } from "./inspection-seal";
import { HERO_URL_INPUT_ID } from "@/lib/scroll-to-hero";
import { validateAndNormalizeUrl } from "@/lib/validation";
import { storeSubmittedUrl } from "@/lib/site-url-storage";
import { DEMO_AUDIT, getDemoCategoryResult } from "@/lib/demo-audit";
import { getCategoryById } from "@/lib/categories";
import { getGradeInfo } from "@/lib/scoring";
import { createAudit, createComparison, type AuditMode } from "@/lib/platform-api";

const EASE = [0.16, 1, 0.3, 1] as const;

const fadeUp = {
  hidden: { opacity: 0, y: 18 },
  show: (delay: number) => ({
    opacity: 1,
    y: 0,
    transition: { duration: 0.6, ease: EASE, delay },
  }),
};

const PREVIEW_CATEGORY_IDS = ["performance", "seo", "accessibility"] as const;
const AUDIT_SCOPES = [
  { value: "single", label: "Single Page", description: "Audit the URL entered" },
  { value: "crawl", label: "Site Crawl", description: "Up to 15 pages" },
] as const;
const FIELD_LABEL = "font-mono text-xs font-medium uppercase tracking-[0.14em] text-muted-foreground";
const URL_INPUT = "h-12 border-foreground/20 bg-popover px-3.5 text-base";

type FormError = { field: "website" | "competitor" | "submission"; message: string };

export function Hero() {
  const router = useRouter();
  const websiteInput = useRef<HTMLInputElement>(null);
  const competitorInput = useRef<HTMLInputElement>(null);
  const [url, setUrl] = useState("");
  const [mode, setMode] = useState<AuditMode>("single");
  const [competitor, setCompetitor] = useState("");
  const [error, setError] = useState<FormError | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [navigating, startTransition] = useTransition();
  const busy = submitting || navigating;

  const overallGrade = getGradeInfo(DEMO_AUDIT.overallScore);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    const result = validateAndNormalizeUrl(url);
    if (!result.ok) {
      setError({ field: "website", message: result.error });
      websiteInput.current?.focus();
      return;
    }
    const rival = competitor.trim() ? validateAndNormalizeUrl(competitor) : null;
    if (rival && !rival.ok) {
      setError({ field: "competitor", message: rival.error });
      competitorInput.current?.focus();
      return;
    }
    if (rival?.normalizedUrl === result.normalizedUrl) {
      setError({ field: "competitor", message: "Enter a competitor URL different from the primary website." });
      competitorInput.current?.focus();
      return;
    }
    setError(null);
    setSubmitting(true);
    try {
      if (rival) {
        const comparison = await createComparison(result.normalizedUrl, rival.normalizedUrl, mode);
        startTransition(() => router.push("/scanning?comparison=" + encodeURIComponent(comparison.comparison_id)));
      } else {
        const audit = await createAudit(result.normalizedUrl, mode);
        startTransition(() => router.push("/scanning?audit=" + encodeURIComponent(audit.audit_id)));
      }
      storeSubmittedUrl(result.normalizedUrl);
    } catch (cause) {
      setError({ field: "submission", message: cause instanceof Error ? cause.message : "Could not start the audit. Try again." });
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <section id="top" className="relative overflow-hidden bg-report-ruling">
      <div className="mx-auto grid max-w-6xl gap-12 px-4 pb-16 pt-14 sm:px-6 sm:pb-20 sm:pt-20 md:pt-24 lg:grid-cols-[1.05fr_0.95fr] lg:gap-12">
        <div className="min-w-0">
          <motion.h1
            initial="hidden"
            animate="show"
            custom={0}
            variants={fadeUp}
            className="font-display text-[2.6rem] font-semibold leading-[1.08] tracking-[-0.02em] text-balance sm:text-[3.4rem] lg:text-[3.75rem]"
          >
            Your Website.
            <br />
            <span className="text-flag">Evaluated</span> From Every Angle.
          </motion.h1>

          <motion.p
            initial="hidden"
            animate="show"
            custom={0.1}
            variants={fadeUp}
            className="mt-6 max-w-[52ch] text-lg leading-relaxed text-muted-foreground"
          >
            Discover what&apos;s working, what&apos;s holding your website back, and
            exactly how to improve it. Get a comprehensive website evaluation
            powered by intelligent analysis.
          </motion.p>

          <motion.form
            initial="hidden"
            animate="show"
            custom={0.2}
            variants={fadeUp}
            onSubmit={handleSubmit}
            className="mt-8 grid max-w-xl gap-5 rounded-lg border border-border bg-background/85 p-4 sm:gap-6 sm:p-6"
            noValidate
          >
            <div className="grid gap-2">
              <label htmlFor={HERO_URL_INPUT_ID} className={FIELD_LABEL}>Website URL</label>
              <Input
                ref={websiteInput}
                id={HERO_URL_INPUT_ID}
                type="text"
                inputMode="url"
                autoComplete="url"
                autoCapitalize="none"
                spellCheck={false}
                required
                disabled={busy}
                placeholder="https://yourwebsite.com"
                value={url}
                onChange={(event) => {
                  setUrl(event.target.value);
                  if (error?.field !== "competitor") setError(null);
                }}
                aria-invalid={error?.field === "website" || undefined}
                aria-describedby={error?.field === "website" ? "hero-url-error" : undefined}
                className={URL_INPUT}
              />
              {error?.field === "website" && (
                <p id="hero-url-error" role="alert" className="text-sm leading-snug text-critical">{error.message}</p>
              )}
            </div>
            <fieldset className="min-w-0" disabled={busy}>
              <legend className={`mb-2 ${FIELD_LABEL}`}>Audit scope</legend>
              <div className="grid grid-cols-2 gap-2 sm:gap-3">
                {AUDIT_SCOPES.map(({ value, label, description }) => (
                  <label key={value} className="relative grid min-w-0 cursor-pointer has-disabled:cursor-not-allowed has-disabled:opacity-60">
                    <input
                      type="radio"
                      name="audit-scope"
                      value={value}
                      className="peer absolute start-3 top-4 size-4 accent-flag"
                      checked={mode === value}
                      aria-labelledby={`audit-scope-${value}-label`}
                      aria-describedby={`audit-scope-${value}-hint`}
                      onChange={() => {
                        setMode(value);
                        if (error?.field === "submission") setError(null);
                      }}
                    />
                    <span className="grid content-start gap-0.5 rounded-lg border border-border bg-popover py-3 ps-9 pe-2 transition-colors peer-checked:border-flag/50 peer-checked:bg-flag/8 peer-focus-visible:ring-2 peer-focus-visible:ring-ring peer-focus-visible:ring-offset-2">
                      <span id={`audit-scope-${value}-label`} className="text-sm font-medium text-foreground">{label}</span>
                      <span id={`audit-scope-${value}-hint`} className="text-xs leading-snug text-muted-foreground">{description}</span>
                    </span>
                  </label>
                ))}
              </div>
            </fieldset>
            <div className="grid gap-2">
              <label htmlFor="competitor-url" className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
                <span className={FIELD_LABEL}>Competitor URL</span>
                <span className="text-xs text-muted-foreground">(optional)</span>
              </label>
              <Input
                ref={competitorInput}
                id="competitor-url"
                type="text"
                inputMode="url"
                autoComplete="off"
                autoCapitalize="none"
                spellCheck={false}
                placeholder="https://competitor.com"
                value={competitor}
                onChange={(event) => {
                  setCompetitor(event.target.value);
                  if (error?.field !== "website") setError(null);
                }}
                disabled={busy}
                className={URL_INPUT}
                aria-invalid={error?.field === "competitor" || undefined}
                aria-describedby={error?.field === "competitor" ? "competitor-url-error" : "competitor-url-hint"}
              />
              {error?.field === "competitor" ? (
                <p id="competitor-url-error" role="alert" className="text-sm leading-snug text-critical">{error.message}</p>
              ) : (
                <p id="competitor-url-hint" className="text-xs leading-snug text-muted-foreground">Compare both sites using the same audit scope.</p>
              )}
            </div>
            <div className="grid gap-3">
              {error?.field === "submission" && (
                <div role="alert" className="flex items-start gap-2 rounded-md border border-critical/25 bg-critical/5 px-3 py-2.5 text-sm leading-snug text-critical">
                  <CircleAlert aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
                  <p className="min-w-0 wrap-break-word">{error.message}</p>
                </div>
              )}
              <Button
                type="submit"
                size="lg"
                disabled={busy}
                className="h-12 w-full justify-center gap-2 bg-flag px-6 text-[15px] font-medium text-primary-foreground hover:bg-flag/90"
              >
                {busy ? "Starting audit…" : "Analyze Website"}
                {busy ? <LoaderCircle aria-hidden="true" className="size-4 motion-safe:animate-spin" /> : <ArrowRight aria-hidden="true" className="size-4" />}
              </Button>
              <p className="flex items-center gap-2 text-xs text-muted-foreground">
                <ShieldCheck aria-hidden="true" className="size-4 shrink-0 text-pass" />
                No account needed.
              </p>
            </div>
          </motion.form>
        </div>

        <motion.div
          initial={{ opacity: 0, y: 24, rotate: -1 }}
          animate={{ opacity: 1, y: 0, rotate: -2 }}
          transition={{ duration: 0.7, ease: EASE, delay: 0.25 }}
          className="relative mx-auto w-full max-w-sm self-center rounded-lg bg-popover p-5 shadow-[0_28px_60px_-28px_oklch(0.2_0.02_60_/_35%)] sm:p-7"
        >
          <div className="flex items-center justify-between">
            <span className="font-mono text-[11px] font-medium uppercase tracking-[0.14em] text-muted-foreground">
              Inspection Preview
            </span>
            <span className="rounded-sm bg-secondary px-2 py-0.5 font-mono text-[10px] font-medium uppercase tracking-[0.1em] text-muted-foreground">
              Sample
            </span>
          </div>

          <div className="mt-6 flex items-center gap-5">
            <InspectionSeal
              score={DEMO_AUDIT.overallScore}
              gradeLabel={overallGrade.label}
              tag={overallGrade.tag}
              size={120}
            />
            <div className="min-w-0">
              <p className="truncate font-mono text-xs text-muted-foreground">
                {DEMO_AUDIT.sampleUrl}
              </p>
              <p className="mt-1 text-sm leading-snug text-foreground/85">
                Overall evaluation across 12 weighted categories.
              </p>
            </div>
          </div>

          <div className="mt-6 divide-y divide-border border-t border-border">
            {PREVIEW_CATEGORY_IDS.map((id) => {
              const category = getCategoryById(id);
              const result = getDemoCategoryResult(id);
              const grade = getGradeInfo(result.score);
              return (
                <div key={id} className="flex items-center justify-between py-2.5">
                  <span className="text-sm text-foreground/85">{category.shortName}</span>
                  <span className={`font-mono text-sm font-medium tabular-nums ${grade.textClass}`}>
                    {result.score}
                  </span>
                </div>
              );
            })}
          </div>
        </motion.div>
      </div>
    </section>
  );
}
