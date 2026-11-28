import { ArrowUpRight } from "lucide-react";

import { Card, Chip } from "@/components/ui";
import type { PlanCourseRef, ScoreBreakdown } from "@/lib/api/plans";
import { cn } from "@/lib/utils";

const providerNames: Record<string, string> = {
  deeplearning_ai: "DeepLearning.AI",
  coursera: "Coursera",
  udemy: "Udemy",
};
const accessLabels = { free: "Free", free_audit: "Free to audit", paid: "Paid" };

const skillNames = new Intl.ListFormat("en", { style: "long", type: "conjunction" });

function coverageReason(course: PlanCourseRef, breakdown?: ScoreBreakdown | null) {
  const covered = new Map((course.skills_covered ?? []).map((skill) => [skill.id, skill.display_name]));
  if (!covered.size) return null;
  if (breakdown) {
    const groups = [ { tier: "required", ...breakdown.required }, { tier: "preferred", ...breakdown.preferred } ];
    const reasons = groups.flatMap(({ tier, missing_skills }) => {
      const names = missing_skills.filter((skill) => covered.has(skill.id)).map((skill) => skill.display_name);
      if (!names.length) return [];
      return [`${skillNames.format(names)} ${names.length === 1 ? "is a" : "are"} ${tier} ${names.length === 1 ? "skill" : "skills"} you can practice in this course.`];
    });
    if (reasons.length) return reasons.join(" ");
  }
  return `This course teaches ${skillNames.format(covered.values())}, filling ${covered.size === 1 ? "a gap" : "gaps"} between your résumé and this role.`;
}

function courseDuration(hours: number | null | undefined, provider: string) {
  if (hours == null || hours <= 0) return null;
  const minutes = Math.max(1, Math.round(hours * 60));
  const wholeHours = Math.floor(minutes / 60);
  const remaining = minutes % 60;
  const duration = [wholeHours && `${wholeHours} hr`, remaining && `${remaining} min`].filter(Boolean).join(" ");
  if (provider === "coursera") return `${duration} study time`;
  if (provider === "udemy") return `${duration} video`;
  return duration;
}

type CourseCardProps = { course: PlanCourseRef; breakdown?: ScoreBreakdown | null };

export default function CourseCard({ course, breakdown }: CourseCardProps) {
  const coveredSkills = course.skills_covered ?? [];
  const reason = course.selection_reason?.trim() || coverageReason(course, breakdown);
  const courseUrl = /^https?:\/\//i.test(course.url) ? course.url : null;
  const provider = providerNames[course.provider] ?? course.provider;
  const access = course.access_type === "free_audit" && course.provider === "deeplearning_ai"
    ? "Free videos · paid labs"
    : course.access_type && accessLabels[course.access_type];
  const hasFreeAccess = course.access_type === "free" || course.access_type === "free_audit";
  const metadata = [
    { label: "Provider", value: provider },
    { label: "Duration", value: courseDuration(course.duration_hours, course.provider) },
    { label: "Level", value: course.level && course.level.charAt(0).toUpperCase() + course.level.slice(1) },
  ].filter(({ value }) => value);

  return (
    <Card
      className={cn(
        "min-w-0 break-words border-l-[3px] border-l-[color:var(--course-accent)] p-5 sm:p-6",
        hasFreeAccess
          ? "[--course-accent:var(--matched-text)] [--course-tint:var(--matched-bg)]"
          : "[--course-accent:var(--report-accent)] [--course-tint:var(--report-tint)]",
      )}
    >
      {access && (
        <span className="mb-3 inline-flex rounded-pill bg-[color:var(--course-tint)] px-2.5 py-1 text-xs font-semibold text-[color:var(--course-accent)]">
          {access}
        </span>
      )}
      <h3 className="text-xl font-semibold leading-snug tracking-tight sm:text-2xl">{course.title}</h3>
      {courseUrl && (
        <a
          href={courseUrl}
          target="_blank"
          rel="noreferrer"
          className="mt-2 inline-flex items-center gap-1.5 rounded py-1 text-sm font-semibold text-[color:var(--course-accent)] underline underline-offset-4 hover:no-underline focus-visible:outline-accent"
        >
          View course{provider ? ` on ${provider}` : ""}
          <span className="sr-only">, {course.title} (opens in a new tab)</span>
          <ArrowUpRight className="size-4 shrink-0" aria-hidden />
        </a>
      )}
      {metadata.length > 0 && (
        <dl className="mt-4 space-y-2 text-sm">
          {metadata.map(({ label, value }) => (
            <div key={label} className="grid min-w-0 grid-cols-[6rem_minmax(0,1fr)] gap-x-3 sm:grid-cols-[7.5rem_minmax(0,1fr)]">
              <dt className="font-semibold">{label}</dt>
              <dd className="text-text-muted">{value}</dd>
            </div>
          ))}
        </dl>
      )}
      {course.description && (
        <div className="mt-4 rounded-lg border border-border bg-elevated px-4 py-3">
          <h4 className="text-sm font-semibold">Description</h4>
          <p className="mt-1 text-sm leading-relaxed text-text-muted">{course.description}</p>
        </div>
      )}
      {coveredSkills.length > 0 && (
        <div className="mt-4 sm:grid sm:grid-cols-[7.5rem_minmax(0,1fr)] sm:items-baseline sm:gap-x-3">
          <h4 className="text-sm font-semibold">Skills covered</h4>
          <ul className="mt-2 flex flex-wrap gap-2 sm:mt-0" aria-label="Missing skills taught">
            {coveredSkills.map((skill) => (
              <li key={skill.id} className="min-w-0 max-w-full">
                <Chip variant="matched" className="h-auto min-h-[26px]">{skill.display_name}</Chip>
              </li>
            ))}
          </ul>
        </div>
      )}
      {reason && (
        <div className="mt-5 border-t border-border pt-4">
          <h4 className="text-sm font-semibold">Why this course</h4>
          <p className="mt-1 text-sm leading-relaxed">{reason}</p>
        </div>
      )}
      {!!course.role_topics?.length && (
        <dl className="mt-3 text-sm">
          <dt className="font-medium">Relevant job topics</dt>
          <dd className="mt-1 text-text-muted">{course.role_topics.join(" · ")}</dd>
        </dl>
      )}
    </Card>
  );
}
