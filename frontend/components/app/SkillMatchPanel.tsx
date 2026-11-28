import { Check, ChevronDown, X } from "lucide-react";

import { Card, Chip } from "@/components/ui";
import type { PlanDetail, SkillCoverage } from "@/lib/api/plans";

const percentages = new Intl.NumberFormat("en", { maximumFractionDigits: 1 });

function SkillLists({ matched_skills, missing_skills }: SkillCoverage) {
  return (
    <div className="grid gap-5 sm:grid-cols-2">
      {([
        { label: "Matched", skills: matched_skills, variant: "matched", Icon: Check },
        { label: "Missing", skills: missing_skills, variant: "missing", Icon: X },
      ] as const).map(({ label, skills, variant, Icon }) => (
        <div key={label}>
          <p className="text-sm font-medium">{label} <span className="text-text-muted">({skills.length})</span></p>
          {skills.length > 0 && (
            <ul className="mt-2 flex flex-wrap gap-2" aria-label={label}>
              {skills.map((skill) => (
                <li key={skill.id}>
                  <Chip variant={variant} icon={<Icon aria-hidden />} className="h-auto min-h-[26px]">
                    {skill.display_name}
                  </Chip>
                </li>
              ))}
            </ul>
          )}
        </div>
      ))}
    </div>
  );
}

type ScoreCardProps = {
  label: string;
  percent: number | null;
  detail: string;
  className?: string;
};

function ScoreCard({ label, percent, detail, className = "" }: ScoreCardProps) {
  return (
    <Card className={`min-w-0 p-4 text-center sm:p-5 ${className}`}>
      <dt className="text-sm font-medium text-text-muted">{label}</dt>
      <dd className="mt-2 text-[clamp(1.5rem,4vw,2.5rem)] font-semibold leading-none tracking-tight text-[color:var(--report-accent)]">
        {percent === null ? "—" : `${percentages.format(percent)}%`}
      </dd>
      <dd className="mt-2 text-xs leading-relaxed text-text-muted">{detail}</dd>
    </Card>
  );
}

export default function SkillMatchPanel({ plan }: { plan: PlanDetail }) {
  const breakdown = plan.score_breakdown;
  const groups = breakdown
    ? [{ label: "Required", ...breakdown.required }, { label: "Preferred", ...breakdown.preferred }]
    : [];
  const matched = plan.matched_skills.length;
  const total = matched + plan.missing_skills.length;

  return (
    <>
      <dl className={breakdown ? "grid grid-cols-2 gap-3 sm:grid-cols-3" : ""}>
        <ScoreCard
          className={breakdown ? "col-span-2 sm:col-span-1" : ""}
          label="Overall match"
          percent={breakdown?.overall_percent ?? plan.fit_score}
          detail={total ? `${matched} of ${total} skills matched` : "No skills identified"}
        />
        {groups.map(({ label, matched_skills, missing_skills }) => {
          const count = matched_skills.length + missing_skills.length;
          return (
            <ScoreCard
              key={label}
              label={`${label} match`}
              percent={count ? 100 * matched_skills.length / count : null}
              detail={count ? `${matched_skills.length} of ${count} skills matched` : "None identified"}
            />
          );
        })}
      </dl>
      <h2 className="mb-3 mt-7 text-xl font-semibold">Skill coverage</h2>
      {breakdown ? (
        <div className="space-y-3">
          {groups.map(({ label, ...skills }) => (
            <details key={label} className="group rounded-card border border-border bg-bg-secondary" open={skills.matched_skills.length + skills.missing_skills.length > 0}>
              <summary className="flex cursor-pointer list-none items-center justify-between gap-3 rounded-card px-5 py-4 font-medium focus-visible:outline-accent [&::-webkit-details-marker]:hidden">
                {label} skills
                <ChevronDown aria-hidden className="size-4 shrink-0 text-text-muted transition-transform group-open:rotate-180 motion-reduce:transition-none" />
              </summary>
              <div className="border-t border-border px-5 py-4"><SkillLists {...skills} /></div>
            </details>
          ))}
        </div>
      ) : (
        <Card><SkillLists matched_skills={plan.matched_skills} missing_skills={plan.missing_skills} /></Card>
      )}
    </>
  );
}
