"use client";

import { useRouter } from "next/navigation";
import { CheckCircle2, ExternalLink, PlusCircle, Target } from "lucide-react";

import { Button, Card, Chip, Divider } from "@/components/ui";
import type { JobMatch } from "@/lib/api/jobs";
import { formatDate } from "@/lib/format";

export default function JobCard({ job }: { job: JobMatch }) {
  const router = useRouter();
  const { matched_skills: matchedSkills, missing_skills: missingSkills } = job;
  const postingUrl = getPostingUrl(job.url);

  return (
    <Card>
      <div className="flex items-start gap-3">
        <CompanyLogo company={job.company} />
        <div className="min-w-0 flex-1">
          <h3 className="text-h5">{job.title}</h3>
          <p className="mt-1 text-[14px] text-text-muted">
            {[job.company, job.location, formatDate(job.posted_at)].filter(Boolean).join(" · ")}
          </p>
        </div>
      </div>

      <p className="mt-4 inline-flex items-center gap-1.5 text-caption uppercase tracking-wide text-text-muted">
        <Target className="size-3.5" aria-hidden />
        Skill overlap: {matchedSkills.length} of {matchedSkills.length + missingSkills.length} matched
      </p>

      <div className="mt-2 flex flex-wrap gap-2">
        {matchedSkills.map((skill) => (
          <Chip key={skill.id} variant="matched" icon={<CheckCircle2 />}>
            {skill.display_name}
          </Chip>
        ))}
        {missingSkills.map((skill) => (
          <Chip key={skill.id} variant="missing" icon={<PlusCircle />}>
            {skill.display_name}
          </Chip>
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
            <span className="sr-only"> for {job.title} at {job.company} (opens in a new tab)</span>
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

