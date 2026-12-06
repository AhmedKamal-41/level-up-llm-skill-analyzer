"use client";

import { useEffect, useRef, useState } from "react";

import { AddProfileSkill } from "@/components/app/AddProfileSkill";
import JobCard from "@/components/app/JobCard";
import TargetExperiencePicker from "@/components/app/TargetExperiencePicker";
import RequireSignIn from "@/components/session/RequireSignIn";
import { useSession } from "@/components/session/SessionProvider";
import { Button } from "@/components/ui";
import { patchDashboard } from "@/lib/api/dashboard";
import { fetchJobs, type JobMatch, type JobSort } from "@/lib/api/jobs";
import type { SkillRef } from "@/lib/api/plans";
import { useProfileRevision } from "@/lib/useProfileRevision";

export default function JobsPage() {
  return (
    <RequireSignIn what="your job matches">
      <JobsContent />
    </RequireSignIn>
  );
}

function JobsContent() {
  const { session } = useSession();
  const target = session.status === "authenticated" ? session.user.target_experience : null;
  const [sort, setSort] = useState<JobSort>("match");

  return (
    <div>
      <h1 className="text-h3">Your top job matches</h1>
      {!target && (
        <p className="mt-2 text-body text-text-muted">
          Complete your profile by choosing the experience level you want to target.
        </p>
      )}
      <div className="mt-6">
        <TargetExperiencePicker />
      </div>
      {target && <JobResults key={target} sort={sort} onSortChange={setSort} />}
    </div>
  );
}

type Results = {
  sort: JobSort;
  revision: number;
  attempt: number;
  jobs: JobMatch[] | null;
};

function JobResults({ sort, onSortChange }: { sort: JobSort; onSortChange: (sort: JobSort) => void }) {
  const revision = useProfileRevision();
  const [attempt, setAttempt] = useState(0);
  const [results, setResults] = useState<Results | null>(null);
  const [saving, setSaving] = useState(false);
  const savingRef = useRef(false);
  const [notice, setNotice] = useState("");
  const [editError, setEditError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    const request = { sort, revision, attempt };
    fetchJobs(sort, controller.signal)
      .then((jobs) => {
        if (!controller.signal.aborted) setResults({ ...request, jobs });
      })
      .catch(() => {
        if (!controller.signal.aborted) setResults({ ...request, jobs: null });
      });
    return () => controller.abort();
  }, [sort, revision, attempt]);

  async function updateSkill(skill: SkillRef, add: boolean) {
    if (savingRef.current) return;
    savingRef.current = true;
    setSaving(true);
    setNotice("");
    setEditError("");
    try {
      await patchDashboard(add ? { add: [skill.id] } : { remove: [skill.id] });
      setNotice(add
        ? `${skill.display_name} added to your profile.`
        : `${skill.display_name} removed from your profile.`);
    } catch {
      setEditError(`Couldn’t update ${skill.display_name}. Please try again.`);
    } finally {
      savingRef.current = false;
      setSaving(false);
    }
  }

  const current = results?.sort === sort && results.revision === revision && results.attempt === attempt;
  const jobs = results?.sort === sort ? results.jobs : null;

  return (
    <section className="mt-6" aria-label="Job matches">
      <div className="mb-4 flex flex-wrap items-center gap-4">
        <label className="flex items-center gap-2 text-caption font-medium">
          Sort jobs by
          <select
            value={sort}
            onChange={(event) => onSortChange(event.target.value as JobSort)}
            className="h-10 rounded-btn border border-border bg-bg-secondary px-3 text-body text-text focus-visible:outline-accent"
          >
            <option value="match">Best skill match</option>
            <option value="newest">Most recently opened</option>
          </select>
        </label>
        <AddProfileSkill />
      </div>

      <p className="text-caption text-text-muted">
        Select a skill on a job to add it to or remove it from your profile.
      </p>
      <p role="status" className="mt-1 text-caption text-text-muted">{notice}</p>
      {editError && <p role="alert" className="text-caption text-missing-text">{editError}</p>}

      {current && jobs === null ? (
        <div className="mt-6 flex flex-wrap items-center gap-3">
          <p role="alert">Couldn’t load your job matches.</p>
          <Button size="sm" variant="secondary" onClick={() => setAttempt((n) => n + 1)}>Retry</Button>
        </div>
      ) : (
        <div aria-busy={!current} className="mt-6 space-y-4">
          {!current && !jobs?.length && <p role="status">Loading job matches…</p>}
          {current && jobs?.length === 0 && (
            <p>No current postings match your target experience.</p>
          )}
          {jobs?.map((job) => (
            <JobCard key={job.id} job={job} onUpdateSkill={updateSkill} disabled={saving || !current} />
          ))}
        </div>
      )}
    </section>
  );
}
