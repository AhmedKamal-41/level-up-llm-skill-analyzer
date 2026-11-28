"use client";

import { BookOpen, Layers, type LucideIcon } from "lucide-react";

import CourseCard from "@/components/app/CourseCard";
import ProjectMarkdownCard from "@/components/app/ProjectMarkdownCard";
import SkillMatchPanel from "@/components/app/SkillMatchPanel";
import type { PlanDetail } from "@/lib/api/plans";
import { formatDate } from "@/lib/format";

const skillList = new Intl.ListFormat("en", { style: "long", type: "conjunction" });

function SectionHeading({ title, icon: Icon }: { title: string; icon: LucideIcon }) {
  return (
    <h2 className="flex items-center gap-3 border-b border-border pb-3 text-2xl font-semibold tracking-tight">
      <Icon aria-hidden className="size-6 shrink-0 text-[color:var(--report-accent)]" />
      {title}
    </h2>
  );
}

export default function PlanView({ plan }: { plan: PlanDetail }) {
  const projects = [
    { id: "showcase-project", markdown: plan.project_one_md },
    { id: "learning-project", markdown: plan.project_two_md },
  ];
  const coveredIds = new Set(plan.courses.flatMap((course) => course.skills_covered.map((skill) => skill.id)));
  const uncovered = plan.missing_skills.filter((skill) => !coveredIds.has(skill.id));

  return (
    <div className="mt-5 [overflow-wrap:anywhere]">
      <header className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">Your skill gap report</h1>
        <p className="text-sm text-text-muted">Generated {formatDate(plan.created_at)}</p>
      </header>

      <section aria-label="Skill match" className="mt-5">
        <SkillMatchPanel plan={plan} />
      </section>

      <section className="mt-9">
        <SectionHeading title="Recommended courses" icon={BookOpen} />
        {plan.courses.length ? (
          <div className="mt-4 space-y-4">
            {plan.courses.map((course) => (
              <article id={`course-${course.course_id}`} tabIndex={-1} key={course.course_id} className="min-w-0 scroll-mt-24 rounded-card focus-visible:outline-accent md:scroll-mt-20">
                <CourseCard course={course} breakdown={plan.score_breakdown} />
              </article>
            ))}
          </div>
        ) : (
          <p className="mt-4 text-sm text-text-muted">
            {plan.missing_skills.length
              ? "The course catalog has no recommendations for the gaps in this report."
              : "No missing skills were identified for a course recommendation."}
          </p>
        )}
        {plan.courses.length > 0 && uncovered.length > 0 && (
          <p className="mt-4 text-sm text-text-muted">
            Study {skillList.format(uncovered.map((skill) => skill.display_name))} separately.
          </p>
        )}
      </section>

      <section className="mt-10">
        <SectionHeading title="Recommended projects" icon={Layers} />
        <div className="mt-4 space-y-4">
          {projects.map(({ id, markdown }) => (
            <article id={id} tabIndex={-1} key={id} className="min-w-0 scroll-mt-24 rounded-card focus-visible:outline-accent md:scroll-mt-20">
              <ProjectMarkdownCard markdown={markdown || ""} isCurrent={id === "showcase-project"} />
            </article>
          ))}
        </div>
      </section>
    </div>
  );
}
