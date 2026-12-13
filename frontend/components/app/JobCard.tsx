"use client";

import { useRouter } from "next/navigation";
import { ExternalLink, MinusCircle, PlusCircle, Target } from "lucide-react";

import { Button, Card, Chip, Divider } from "@/components/ui";
import { EXPERIENCE_LABELS } from "@/lib/api/auth";
import type { JobMatch } from "@/lib/api/jobs";
import type { SkillRef } from "@/lib/api/plans";
import { formatDate, formatRoleLabel } from "@/lib/format";

const percent = new Intl.NumberFormat("en", { style: "percent", maximumFractionDigits: 1 });

type JobCardProps = {
  job: JobMatch;
  ownedSkills: ReadonlySet<string>;
  onUpdateSkill: (skill: SkillRef, add: boolean) => void;
  disabled: boolean;
};

export default function JobCard({ job, ownedSkills, onUpdateSkill, disabled }: JobCardProps) {
  const router = useRouter();
  const skills = [...job.matched_skills, ...job.missing_skills].sort(
    (a, b) => Number(ownedSkills.has(b.id)) - Number(ownedSkills.has(a.id))
      || a.display_name.localeCompare(b.display_name),
  );
  const matchedCount = skills.filter((skill) => ownedSkills.has(skill.id)).length;
  const title = formatRoleLabel(job.title);
  const company = formatRoleLabel(job.company);
  const location = job.location && formatRoleLabel(job.location);
  const postingUrl = getPostingUrl(job.url);
  const dateLabel = job.first_published_at
    ? `Opened ${formatDate(job.first_published_at.slice(0, 10))}`
    : `Updated ${formatDate(job.posted_at.slice(0, 10))}`;
  const experience = job.experience_level && EXPERIENCE_LABELS[job.experience_level];

  return (
    <Card>
      <div className="flex items-start gap-3">
        <CompanyLogo company={company} />
        <div className="min-w-0 flex-1">
          <h3 className="text-h5">{title}</h3>
          <p className="mt-1 text-[14px] text-text-muted">
            {[company, location, experience, dateLabel].filter(Boolean).join(" · ")}
          </p>
        </div>
      </div>

      <p className="mt-4 inline-flex items-center gap-1.5 text-caption uppercase tracking-wide text-text-muted">
        <Target className="size-3.5" aria-hidden />
        {skills.length > 0
          ? `Skill overlap: ${matchedCount} of ${skills.length} matched (${percent.format(matchedCount / skills.length)})`
          : "No catalog skills identified for this posting"}
      </p>

      <div className="mt-2 flex flex-wrap gap-2">
        {skills.map((skill) => (
          <SkillButton
            key={skill.id}
            skill={skill}
            add={!ownedSkills.has(skill.id)}
            disabled={disabled}
            onUpdate={onUpdateSkill}
          />
        ))}
      </div>

      <Divider spacing="md" />

      <div className="flex flex-wrap justify-end gap-3">
        {postingUrl ? (
          <a
            href={postingUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex h-10 items-center gap-2 rounded-btn border border-border px-4 font-medium text-text hover:bg-bg-secondary focus-visible:outline-accent"
          >
            <ExternalLink className="size-4" aria-hidden />
            View posting
            <span className="sr-only"> for {title} at {company} (opens in a new tab)</span>
          </a>
        ) : (
          <span className="self-center text-body text-text-muted">Posting link unavailable</span>
        )}
        <Button
          onClick={() => router.push("/analyze")}
          className="whitespace-nowrap"
        >
          Make a gap plan for this job
        </Button>
      </div>
    </Card>
  );
}

function SkillButton({ skill, add, disabled, onUpdate }: {
  skill: SkillRef;
  add: boolean;
  disabled: boolean;
  onUpdate: JobCardProps["onUpdateSkill"];
}) {
  const action = add
    ? `Add ${skill.display_name} to your profile`
    : `Remove ${skill.display_name} from your profile`;
  return (
    <button
      type="button"
      aria-label={action}
      title={action}
      aria-disabled={disabled}
      onClick={() => { if (!disabled) onUpdate(skill, add); }}
      className="rounded-pill focus-visible:ring-2 focus-visible:ring-accent hover:brightness-125"
    >
      <Chip variant={add ? "missing" : "matched"} icon={add ? <PlusCircle /> : <MinusCircle />}>
        {skill.display_name}
      </Chip>
    </button>
  );
}

function getPostingUrl(url: string) {
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" || parsed.protocol === "http:" ? parsed.href : null;
  } catch {
    return null;
  }
}

function CompanyLogo({ company }: { company: string }) {
  return (
    <div
      className="flex size-8 shrink-0 items-center justify-center rounded-md bg-elevated text-[14px] font-medium text-text-muted"
      aria-hidden
    >
      {company[0]}
    </div>
  );
}

