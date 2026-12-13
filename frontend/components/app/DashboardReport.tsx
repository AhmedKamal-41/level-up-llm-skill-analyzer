import Link from "next/link";
import { ArrowRight, BookOpen, Check, ChevronDown, X } from "lucide-react";

import type { PlanDetail, SkillCoverage } from "@/lib/api/plans";
import { courseProviderName, formatDate, formatRoleLabel } from "@/lib/format";
import { pointsPerSkill } from "@/lib/skill-score";

function rankGaps(plan: PlanDetail) {
  const groups = plan.score_breakdown;
  if (!groups) {
    const total = plan.matched_skills.length + plan.missing_skills.length;
    return plan.missing_skills.map((skill) => ({ skill, points: 100 / total }));
  }

  const gains = pointsPerSkill(
    groups.required.matched_skills.length + groups.required.missing_skills.length,
    groups.preferred.matched_skills.length + groups.preferred.missing_skills.length,
  );
  const points = new Map<string, number>();
  for (const tier of ["required", "preferred"] as const) {
    for (const skill of groups[tier].missing_skills) points.set(skill.id, gains[tier]);
  }
  // Stable sort preserves the saved report's priority order for equal gains.
  return plan.missing_skills.map((skill) => ({ skill, points: points.get(skill.id) }))
    .sort((a, b) => (b.points ?? 0) - (a.points ?? 0));
}

const pointFormat = new Intl.NumberFormat("en", { maximumFractionDigits: 1 });

function CoverageRow({ label, skills }: { label: string; skills: SkillCoverage }) {
  const matched = skills.matched_skills.length;
  const total = matched + skills.missing_skills.length;
  if (total === 0) {
    return (
      <div className="py-2">
        <p className="text-sm font-medium">{label}</p>
        <p className="mt-1 text-xs text-text-muted">None identified in this posting.</p>
      </div>
    );
  }

  return (
    <details className="group min-w-0">
      <summary className="cursor-pointer list-none rounded-btn py-2 focus-visible:outline-accent [&::-webkit-details-marker]:hidden">
        <span className="flex items-center gap-2">
          <span className="grow text-sm font-medium">{label}</span>
          <span className="text-xs tabular-nums text-text-muted">{matched} of {total} matched</span>
          <ChevronDown aria-hidden className="size-3.5 shrink-0 text-text-muted group-open:rotate-180" />
        </span>
        <span aria-hidden className="mt-2.5 block h-1.5 overflow-hidden rounded-full bg-bg">
          <span className="block h-full rounded-full bg-[color:var(--report-accent)]" style={{ width: `${100 * matched / total}%` }} />
        </span>
      </summary>
      <ul aria-label={`${label} breakdown`} className="flex flex-wrap gap-1.5 pb-3 pt-2">
        {([
          { items: skills.matched_skills, state: "Matched", Icon: Check, color: "border-matched-border text-matched-text" },
          { items: skills.missing_skills, state: "Missing", Icon: X, color: "border-missing-border text-missing-text" },
        ] as const).map(({ items, state, Icon, color }) =>
          items.map((skill) => (
            <li key={skill.id} className={`inline-flex max-w-full items-center gap-1 rounded-md border px-2 py-1 text-xs ${color}`}>
              <Icon aria-hidden className="size-3 shrink-0" /><span className="sr-only">{state} </span>
              <span className="min-w-0 [overflow-wrap:anywhere]">{skill.display_name}</span>
            </li>
          )),
        )}
      </ul>
    </details>
  );
}

export default function DashboardReport({ plan, title }: { plan: PlanDetail; title: string }) {
  const breakdown = plan.score_breakdown;
  const matched = plan.matched_skills.length;
  const total = matched + plan.missing_skills.length;
  const percent = breakdown?.overall_percent ?? plan.fit_score;
  const course = plan.courses[0];
  const gaps = rankGaps(plan);
  const reportHref = `/plans/${plan.id}`;

  return (
    <section aria-label="Latest saved analysis" className="min-w-0 overflow-hidden rounded-panel border border-border bg-bg-secondary">
      <div className="grid gap-6 p-5 sm:p-6 md:grid-cols-[1.15fr_1fr] md:items-center md:gap-8">
        <div className="min-w-0">
          <p className="text-xs font-medium uppercase tracking-widest text-text-muted">Latest saved analysis</p>
          <div className="mt-4 flex items-center gap-4 sm:gap-5">
            <div className="relative grid size-24 shrink-0 place-items-center sm:size-28">
              <svg aria-hidden viewBox="0 0 100 100" className="absolute inset-0 size-full -rotate-90 fill-none">
                <circle cx="50" cy="50" r="45" stroke="var(--border)" strokeWidth="6" />
                {total > 0 && percent > 0 && (
                  <circle cx="50" cy="50" r="45" pathLength="100" stroke="var(--score)" strokeWidth="6"
                    strokeLinecap="round" strokeDasharray={`${percent} 100`} />
                )}
              </svg>
              <div className="text-center">
                <p className="text-2xl font-semibold leading-none tracking-tight tabular-nums">{total ? `${percent}%` : "N/A"}</p>
                <p className="mt-1 text-[10px] font-medium text-text-muted">Overall match</p>
              </div>
            </div>
            <div className="min-w-0">
              <h2 className="text-xl font-semibold leading-tight tracking-tight [overflow-wrap:anywhere] sm:text-2xl">{formatRoleLabel(title)}</h2>
              <p className="mt-1.5 text-xs text-text-muted">
                Saved <time dateTime={plan.created_at}>{formatDate(plan.created_at.slice(0, 10))}</time>
              </p>
              <Link href={reportHref} className="mt-3 inline-flex items-center gap-1.5 rounded text-sm font-medium text-[color:var(--report-accent)] hover:underline focus-visible:outline-accent">
                Open report <ArrowRight className="size-3.5" aria-hidden />
              </Link>
            </div>
          </div>
        </div>

        <div className="min-w-0 space-y-1 border-t border-border pt-3 md:border-l md:border-t-0 md:pl-7 md:pt-0">
          {breakdown ? (
            <>
              <CoverageRow label="Required skills" skills={breakdown.required} />
              <CoverageRow label="Preferred skills" skills={breakdown.preferred} />
            </>
          ) : <CoverageRow label="Job skills" skills={plan} />}
        </div>
      </div>

      <div className="grid divide-y divide-border border-t border-border md:grid-cols-[1.15fr_1fr] md:divide-x md:divide-y-0">
        <div className="min-w-0 p-5 sm:px-6">
          <h3 className="text-sm font-semibold">Priority gaps</h3>
          {gaps.length ? (
            <>
              <p className="mt-1 text-xs text-text-muted">Potential score gain for each skill in this role.</p>
              <ul aria-label="Priority gaps" className="mt-3 flex flex-wrap gap-1.5">
                {gaps.slice(0, 5).map(({ skill, points }) => (
                  <li key={skill.id} className="inline-flex max-w-full items-center gap-1.5 rounded-md border border-missing-border bg-missing-bg px-2 py-1 text-xs">
                    <span className="min-w-0 text-missing-text [overflow-wrap:anywhere]">{skill.display_name}</span>
                    {points !== undefined && <span className="shrink-0 text-text-muted tabular-nums">+{pointFormat.format(points)} pts</span>}
                  </li>
                ))}
              </ul>
              {gaps.length > 5 && <p className="mt-2 text-xs text-text-muted">{gaps.length - 5} more in report</p>}
            </>
          ) : (
            <p className="mt-2 text-sm text-text-muted">{total ? "You matched every identified skill in this posting." : "This report has no recorded skills."}</p>
          )}
        </div>
        <div className="min-w-0 p-5 sm:px-6">
          <h3 className="flex items-center gap-2 text-sm font-semibold"><BookOpen className="size-4 text-[color:var(--report-accent)]" aria-hidden />Recommended course</h3>
          {course ? (
            <>
              <Link href={`${reportHref}#course-${course.course_id}`} className="mt-2 inline-flex max-w-full items-baseline gap-1.5 rounded text-sm font-medium hover:underline focus-visible:outline-accent">
                <span className="min-w-0 [overflow-wrap:anywhere]">{course.title}</span>
                <ArrowRight aria-hidden className="size-3.5 shrink-0 self-center text-[color:var(--report-accent)]" />
              </Link>
              <p className="mt-1 text-xs text-text-muted [overflow-wrap:anywhere]">
                {courseProviderName(course.provider)}
                {course.skills_covered.length > 0 && ` · Covers ${course.skills_covered.map((skill) => skill.display_name).join(", ")}`}
              </p>
            </>
          ) : <p className="mt-2 text-sm text-text-muted">No course recommendation in this report.</p>}
        </div>
      </div>
    </section>
  );
}
