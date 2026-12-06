"use client";

import { useEffect, useState } from "react";
import { Clock } from "lucide-react";

import { AddProfileSkill } from "@/components/app/AddProfileSkill";
import SkillCategorySection from "@/components/app/SkillCategorySection";
import TargetExperiencePicker from "@/components/app/TargetExperiencePicker";
import RequireSignIn from "@/components/session/RequireSignIn";
import { fetchDashboard, patchDashboard, type DashboardResponse } from "@/lib/api/dashboard";
import { formatDate } from "@/lib/format";
import { CATEGORY_LABELS, type SkillCategory } from "@/lib/mock-data/skills";
import { useProfileRevision } from "@/lib/useProfileRevision";

export default function DashboardPage() {
  return (
    <RequireSignIn what="your dashboard">
      <DashboardContent />
    </RequireSignIn>
  );
}

function DashboardContent() {
  const [dashboard, setDashboard] = useState<DashboardResponse | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [editError, setEditError] = useState("");
  const [removing, setRemoving] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const revision = useProfileRevision();

  useEffect(() => {
    let active = true;
    setLoadError(false);
    fetchDashboard()
      .then((data) => { if (active) setDashboard(data); })
      .catch(() => { if (active) setLoadError(true); });
    return () => { active = false; };
  }, [revision, attempt]);

  async function remove(id: string) {
    setRemoving(true);
    setEditError("");
    try {
      await patchDashboard({ remove: [id] });
    } catch {
      setEditError("Couldn’t remove that skill. Please try again.");
    } finally {
      setRemoving(false);
    }
  }

  return (
    <div>
      <header>
        <h1 className="text-h3">Your skill profile</h1>
        {dashboard && <p className="mt-2 inline-flex items-center gap-1.5 text-[14px] text-text-muted">
          <Clock className="size-3.5" aria-hidden />
          <LastUpdated dashboard={dashboard} />
        </p>}
      </header>

      <div className="mt-6 grid gap-5 rounded-card border border-border bg-bg-secondary p-5 sm:grid-cols-2">
        <TargetExperiencePicker />
        <AddProfileSkill />
      </div>
      {editError && <p role="alert" className="mt-4 text-body text-missing-text">{editError}</p>}
      {loadError && (
        <p role="alert" className="mt-4 text-body">
          Couldn’t load your skills.{" "}
          <button className="text-accent underline" onClick={() => setAttempt((n) => n + 1)}>Retry</button>
        </p>
      )}
      {!dashboard && !loadError && <p role="status" className="mt-4 text-body">Loading skills…</p>}
      <div className="mt-8 space-y-4">
        {dashboard && Object.entries(dashboard.skills_by_category).map(([category, ids]) => (
          <SkillCategorySection
            key={category}
            title={CATEGORY_LABELS[category as SkillCategory] ?? category}
            skills={ids.map((id) => ({ id, name: dashboard.skill_names?.[id] ?? id }))}
            onRemove={remove}
            removing={removing}
          />
        ))}
      </div>
    </div>
  );
}

function LastUpdated({ dashboard }: { dashboard: DashboardResponse }) {
  if (dashboard.last_updated_from && dashboard.last_updated_at) {
    return (
      <>
        Last updated from {dashboard.last_updated_from} on{" "}
        {formatDate(dashboard.last_updated_at)}
      </>
    );
  }
  if (dashboard.last_updated_at) {
    return <>Last updated on {formatDate(dashboard.last_updated_at)}</>;
  }
  return <>No skills yet</>;
}
