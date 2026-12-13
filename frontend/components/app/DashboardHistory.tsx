import Link from "next/link";
import { ArrowUpRight } from "lucide-react";

import { formatRoleLabel } from "@/lib/format";
import type { DashboardPlan } from "@/lib/api/dashboard";

const day = new Intl.DateTimeFormat("en", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });

export default function DashboardHistory({ plans }: { plans: DashboardPlan[] }) {
  return (
    <section aria-labelledby="fit-history" className="min-w-0 rounded-card border border-border bg-bg-secondary p-5 sm:p-6">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="fit-history" className="text-xl font-semibold tracking-tight">Fit history</h2>
        <Link href="/saved" className="inline-flex items-center gap-1 rounded text-sm text-text-muted underline-offset-4 hover:text-text hover:underline focus-visible:outline-accent">
          All saved plans <ArrowUpRight className="size-3.5" aria-hidden />
        </Link>
      </div>
      <p className="mt-1 text-sm text-text-muted">Fit score by role, most recent first.</p>
      <ol className="mt-4 divide-y divide-border">
        {plans.map((plan) => (
          <li key={plan.id}>
            <Link href={`/plans/${plan.id}`} className="group grid grid-cols-[minmax(0,1fr)_auto] items-baseline gap-x-3 gap-y-1 rounded py-3 focus-visible:outline-accent">
              <span className="text-sm font-medium [overflow-wrap:anywhere] group-hover:underline">{formatRoleLabel(plan.title)}</span>
              <span className="text-right font-mono text-sm font-medium tabular-nums">{plan.fit_score}%</span>
              <div className="col-span-2 flex items-center gap-4">
                <time className="text-xs text-text-muted" dateTime={plan.created_at}>{day.format(new Date(plan.created_at))}</time>
                <div aria-hidden className="ml-auto h-1 w-20 max-w-[35%] overflow-hidden rounded-full bg-border">
                  <div className="h-full rounded-full bg-[color:var(--report-accent)]" style={{ width: `${plan.fit_score}%` }} />
                </div>
              </div>
            </Link>
          </li>
        ))}
      </ol>
    </section>
  );
}
