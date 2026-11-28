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
};

function ScoreCard({ label, percent, detail }: ScoreCardProps) {
  return (
    <Card className="min-w-0 px-2 py-3 text-center sm:px-4">
      <dt className="text-xs font-medium text-text-muted sm:text-sm">{label}</dt>
      <dd className="mt-2 text-[clamp(1.4rem,3vw,2rem)] font-semibold leading-none tracking-tight text-[color:var(--report-accent)]">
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
      <dl className={breakdown ? "grid grid-cols-3 gap-2 sm:gap-3" : ""}>
        <ScoreCard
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
      <details className="group mt-2 rounded-card border border-border bg-bg-secondary">
        <summary className="flex min-h-11 cursor-pointer list-none items-center justify-between gap-3 rounded-card px-4 py-2 text-sm focus-visible:outline-accent [&::-webkit-details-marker]:hidden">
          <span className="font-semibold">Skill coverage <span className="font-normal text-text-muted">· {matched} matched · {plan.missing_skills.length} missing</span></span>
          <ChevronDown aria-hidden className="size-4 shrink-0 text-text-muted transition-transform group-open:rotate-180 motion-reduce:transition-none" />
        </summary>
        <div className="space-y-5 border-t border-border p-4">
          {breakdown ? groups.map(({ label, ...skills }) => (
            <div key={label}>
              <h3 className="mb-2 font-semibold">{label} skills</h3>
              <SkillLists {...skills} />
            </div>
          )) : <SkillLists matched_skills={plan.matched_skills} missing_skills={plan.missing_skills} />}
        </div>
      </details>
    </>
  );
}
