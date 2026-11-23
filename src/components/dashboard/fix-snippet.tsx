"use client";

import { useState } from "react";
import { Check, ChevronDown, Code2, Copy, ListChecks } from "lucide-react";
import { Button } from "@/components/ui/button";
import type { RecommendationFix } from "@/lib/evaluation-api";

export function FixSnippet({ fix }: { fix?: RecommendationFix | null }) {
  const [state, setState] = useState<"ready" | "copied" | "error">("ready");
  if (!fix) return null;
  const { content } = fix;
  const isSnippet = fix.kind === "snippet";
  const FixIcon = isSnippet ? Code2 : ListChecks;

  async function copy() {
    try {
      await navigator.clipboard.writeText(content);
      setState("copied");
    } catch {
      setState("error");
    }
  }

  return (
    <details className="group mt-3 min-w-0 rounded-md border border-border bg-secondary/30">
      <summary className="flex min-h-10 cursor-pointer list-none items-center gap-2 rounded-md px-3 py-2 text-sm font-medium text-flag hover:bg-secondary/65 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring [&::-webkit-details-marker]:hidden">
        <FixIcon aria-hidden="true" className="size-4 shrink-0" />
        {isSnippet ? "View fix snippet" : "View fix checklist"}
        <ChevronDown aria-hidden="true" className="ml-auto size-4 shrink-0 text-muted-foreground transition-transform group-open:rotate-180" />
      </summary>
      <div className="space-y-3 border-t border-border p-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="min-w-0 [overflow-wrap:anywhere] font-mono text-xs text-muted-foreground">{fix.placement ?? fix.language}</span>
          <Button size="sm" variant="outline" onClick={() => void copy()}>
            {state === "copied" ? <Check className="size-3.5" /> : <Copy className="size-3.5" />}
            {state === "copied" ? "Copied" : "Copy"}
          </Button>
        </div>
        {fix.needs_input && <p className="text-xs text-muted-foreground">Fill in the marked values before applying this fix.</p>}
        <pre className="max-h-64 overflow-auto whitespace-pre-wrap [overflow-wrap:anywhere] rounded-sm border border-border bg-background p-3 text-xs leading-relaxed"><code>{content}</code></pre>
        {state === "copied" && <span className="sr-only" role="status">Fix copied to clipboard.</span>}
        {state === "error" && <p role="status" className="text-xs text-muted-foreground">Select the text to copy it manually.</p>}
      </div>
    </details>
  );
}
