"use client";

import type { ComponentProps } from "react";
import Link from "next/link";
import { useEvaluationData } from "./evaluation-data-provider";

type DashboardLinkProps = Omit<ComponentProps<typeof Link>, "href"> & { href: string };

export function DashboardLink({ href, ...props }: DashboardLinkProps) {
  const { navigationQuery } = useEvaluationData();
  const separator = href.includes("?") ? "&" : "?";
  return <Link href={navigationQuery ? `${href}${separator}${navigationQuery}` : href} {...props} />;
}
