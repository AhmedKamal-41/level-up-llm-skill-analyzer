"use client";

import { useEffect, useRef, useState } from "react";

import JobCard from "@/components/app/JobCard";
import TargetExperiencePicker from "@/components/app/TargetExperiencePicker";
import RequireSignIn from "@/components/session/RequireSignIn";
import { useSession } from "@/components/session/SessionProvider";
import { Button } from "@/components/ui";
import { patchDashboard, type DashboardResponse } from "@/lib/api/dashboard";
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
  ownedSkills: Set<string>;
};

function JobResults({ sort, onSortChange }: { sort: JobSort; onSortChange: (sort: JobSort) => void }) {
  // Our PATCH returns the saved profile. Keep these cards in place while editing.
  const revision = useProfileRevision(false);
  const [attempt, setAttempt] = useState(0);
  const [results, setResults] = useState<Results | null>(null);
  const [edit, setEdit] = useState<{ id: string; add: boolean } | null>(null);
  const pendingWrite = useRef<Promise<DashboardResponse> | null>(null);
  const [notice, setNotice] = useState("");
  const [editError, setEditError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    const request = { sort, revision, attempt };
    async function load() {
      // A tab can regain focus during a save. Read the jobs after that write settles.
      if (pendingWrite.current) await pendingWrite.current.catch(() => {});
      if (controller.signal.aborted) return;
      try {
        const jobs = await fetchJobs(sort, controller.signal);
        if (controller.signal.aborted) return;
        const ownedSkills = new Set(jobs.flatMap((job) => job.matched_skills.map((skill) => skill.id)));
        setResults({ ...request, jobs, ownedSkills });
      } catch {
        if (!controller.signal.aborted) setResults({ ...request, jobs: null, ownedSkills: new Set() });
      }
    }
    void load();
    return () => controller.abort();
  }, [sort, revision, attempt]);

  async function updateSkill(skill: SkillRef, add: boolean) {
    if (pendingWrite.current) return;
    const write = patchDashboard(add ? { add: [skill.id] } : { remove: [skill.id] });
    pendingWrite.current = write;
    setEdit({ id: skill.id, add });
    setNotice("");
    setEditError("");
    try {
      const dashboard = await write;
      const ownedSkills = new Set(Object.values(dashboard.skills_by_category).flat());
      setResults((current) => current && { ...current, ownedSkills });
      setNotice(add
        ? `${skill.display_name} added to your profile.`
        : `${skill.display_name} removed from your profile.`);
    } catch {
      setEditError(`Couldn’t update ${skill.display_name}. Please try again.`);
    } finally {
      pendingWrite.current = null;
      setEdit(null);
    }
  }

  const current = results?.sort === sort && results.revision === revision && results.attempt === attempt;
  const jobs = results?.sort === sort ? results.jobs : null;
  const ownedSkills = new Set(results?.ownedSkills);
  if (edit) {
    if (edit.add) ownedSkills.add(edit.id);
    else ownedSkills.delete(edit.id);
  }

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
            <JobCard key={job.id} job={job} ownedSkills={ownedSkills} onUpdateSkill={updateSkill} disabled={edit !== null || !current} />
          ))}
        </div>
      )}
    </section>
  );
}
