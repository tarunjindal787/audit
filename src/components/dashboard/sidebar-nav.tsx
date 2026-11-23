"use client";

import { usePathname } from "next/navigation";
import { DashboardLink } from "./dashboard-link";
import { useEvaluationData } from "./evaluation-data-provider";
import {
  LayoutDashboard,
  ClipboardList,
  LayoutGrid,
  Lightbulb,
  FileBarChart,
  History,
  GitCompare,
  Bot,
  Settings,
  type LucideIcon,
} from "lucide-react";

interface NavItem {
  href: string;
  label: string;
  icon: LucideIcon;
  /** Items without a built-out page render a polished placeholder instead. */
  placeholder?: boolean;
}

export const DASHBOARD_NAV_ITEMS: NavItem[] = [
  { href: "/dashboard", label: "Overview", icon: LayoutDashboard },
  { href: "/dashboard/evaluation", label: "Website Evaluation", icon: ClipboardList },
  { href: "/dashboard/categories", label: "Category Analysis", icon: LayoutGrid },
  { href: "/dashboard/recommendations", label: "Recommendations", icon: Lightbulb },
  { href: "/dashboard/geo", label: "GEO Readiness", icon: Bot },
  { href: "/dashboard/compare", label: "Compare", icon: GitCompare },
  { href: "/dashboard/history", label: "History", icon: History },
  { href: "/dashboard/reports", label: "Reports & Export", icon: FileBarChart },
  { href: "/dashboard/settings", label: "Settings", icon: Settings, placeholder: true },
];

function isActive(pathname: string, href: string) {
  if (href === "/dashboard") return pathname === "/dashboard";
  return pathname === href || pathname.startsWith(`${href}/`);
}

export function SidebarNav({ onNavigate }: { onNavigate?: () => void }) {
  const pathname = usePathname();
  const { siteReport } = useEvaluationData();
  const items = siteReport ? DASHBOARD_NAV_ITEMS.filter((item) => ![
    "/dashboard/evaluation", "/dashboard/categories", "/dashboard/recommendations",
  ].includes(item.href)) : DASHBOARD_NAV_ITEMS;

  return (
    <nav aria-label="Dashboard" className="flex flex-col gap-1 px-3">
      {items.map((item) => {
        const active = isActive(pathname, item.href);
        return (
          <DashboardLink
            key={item.href}
            href={item.href}
            aria-current={active ? "page" : undefined}
            onClick={onNavigate}
            className={`flex min-h-10 items-center gap-3 rounded-md px-3 py-2 text-sm transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring ${
              active
                ? "bg-secondary font-medium text-flag"
                : "text-foreground/75 hover:bg-secondary/60 hover:text-foreground"
            }`}
          >
            <item.icon className="size-[18px] shrink-0" strokeWidth={1.75} />
            <span className="truncate">{item.label}</span>
          </DashboardLink>
        );
      })}
    </nav>
  );
}
