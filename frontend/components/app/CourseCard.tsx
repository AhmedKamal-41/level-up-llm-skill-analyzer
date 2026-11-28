import { ArrowUpRight } from "lucide-react";

import { Card, Chip } from "@/components/ui";
import type { PlanCourseRef, ScoreBreakdown } from "@/lib/api/plans";

const providerNames: Record<string, string> = {
  deeplearning_ai: "DeepLearning.AI",
  coursera: "Coursera",
  udemy: "Udemy",
};
const accessLabels = { free: "Free", free_audit: "Free to audit", paid: "Paid" };

const skillNames = new Intl.ListFormat("en", { style: "long", type: "conjunction" });

function coverageReason(course: PlanCourseRef, breakdown?: ScoreBreakdown | null) {
  const covered = new Map(course.skills_covered.map((skill) => [skill.id, skill.display_name]));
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
  const reason = course.selection_reason?.trim() || coverageReason(course, breakdown);
  const courseUrl = /^https?:\/\//i.test(course.url) ? course.url : null;
  const provider = providerNames[course.provider] ?? course.provider;
  const access = course.access_type === "free_audit" && course.provider === "deeplearning_ai"
    ? "Free videos · paid labs"
    : course.access_type && accessLabels[course.access_type];
  const metadata = [
    provider,
    courseDuration(course.duration_hours, course.provider),
    course.level && course.level.charAt(0).toUpperCase() + course.level.slice(1),
  ].filter(Boolean);

  return (
    <Card className="border-l-[3px] border-l-[color:var(--report-accent)] p-5 sm:p-6">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        {access && (
          <span className="rounded-pill bg-[color:var(--report-tint)] px-2.5 py-1 text-xs font-semibold text-[color:var(--report-accent)]">
            {access}
          </span>
        )}
        <p className="text-sm text-text-muted">{metadata.join(" · ")}</p>
      </div>
      <h3 className="mt-2 text-xl font-semibold leading-snug">{course.title}</h3>
      {course.description && (
        <p className="mt-3 max-w-prose text-sm leading-relaxed text-text-muted">{course.description}</p>
      )}
      {reason && (
        <div className="mt-5 border-t border-border pt-4">
          <h4 className="text-sm font-semibold">Why this course</h4>
          <p className="mt-1 text-sm leading-relaxed text-text-muted">{reason}</p>
          {!!course.role_topics?.length && (
            <dl className="mt-2 flex flex-wrap items-baseline gap-x-2 text-sm">
              <dt className="font-medium">Relevant job topics</dt>
              <dd className="text-text-muted">{course.role_topics.join(" · ")}</dd>
            </dl>
          )}
          <ul className="mt-3 flex flex-wrap gap-2" aria-label="Missing skills taught">
            {course.skills_covered.map((skill) => (
              <li key={skill.id}>
                <Chip variant="matched" className="h-auto min-h-[26px]">{skill.display_name}</Chip>
              </li>
            ))}
          </ul>
        </div>
      )}
      {courseUrl && (
        <a
          href={courseUrl}
          target="_blank"
          rel="noreferrer"
          className="mt-5 inline-flex items-center gap-1.5 rounded text-sm font-semibold text-[color:var(--report-accent)] underline underline-offset-4 hover:no-underline focus-visible:outline-accent"
        >
          View course{provider ? ` on ${provider}` : ""}<ArrowUpRight className="size-4" aria-hidden />
        </a>
      )}
    </Card>
  );
}
