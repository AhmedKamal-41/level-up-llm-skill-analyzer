"use client";

import { useId, useState } from "react";
import { Clock3, FileText } from "lucide-react";

import { AddProfileSkill } from "@/components/app/AddProfileSkill";
import SkillCategorySection from "@/components/app/SkillCategorySection";
import { patchDashboard, type DashboardResponse } from "@/lib/api/dashboard";
import { formatDate } from "@/lib/format";
import { CATEGORY_LABELS, SKILL_CATEGORIES, type SkillCategory } from "@/lib/mock-data/skills";

export default function DashboardSkills({ dashboard }: { dashboard: DashboardResponse }) {
  const heading = useId();
  const [removing, setRemoving] = useState<string | null>(null);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const groups = dashboard.skills_by_category;
  const categories = [
    ...SKILL_CATEGORIES,
    ...Object.keys(groups).filter((key) => !SKILL_CATEGORIES.includes(key as SkillCategory)).sort(),
  ].filter((key) => groups[key]?.length);

  const totalSkills = categories.reduce((sum, key) => sum + groups[key].length, 0);

  async function remove(id: string, name: string) {
    setRemoving(id);
    setError("");
    setNotice("");
    try {
      await patchDashboard({ remove: [id] });
      setNotice(`${name} removed from your profile.`);
    } catch {
      setError(`Couldn’t remove ${name}. Please try again.`);
    } finally {
      setRemoving(null);
    }
  }

  return (
    <section aria-labelledby={heading} className="min-w-0 rounded-panel border border-border bg-bg-secondary">
      <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-4 border-b border-border p-5 sm:px-6">
        <div>
          <h2 id={heading} className="text-h5">Skill inventory</h2>
          <p className="mt-1 text-caption text-text-muted">Your job matches use these skills.</p>
        </div>
        <AddProfileSkill />
      </div>
      {error && <p role="alert" className="px-5 pt-4 text-caption text-missing-text sm:px-6">{error}</p>}
      <p role="status" className="sr-only">{notice}</p>
      <div className="divide-y divide-border px-5 sm:px-6">
        {categories.map((category) => (
          <SkillCategorySection
            key={category}
            title={CATEGORY_LABELS[category as SkillCategory] ?? (category === "technique" ? "Techniques" : category)}
            skills={groups[category]
              .map((id) => ({ id, name: dashboard.skill_names?.[id] ?? id }))
              .sort((a, b) => a.name.localeCompare(b.name))}
            totalSkills={totalSkills}
            onRemove={remove}
            removing={removing}
          />
        ))}
        {!categories.length && (
          <p className="py-7 text-sm text-text-muted">No skills in your profile yet. Search above to add your first skill.</p>
        )}
      </div>
      {(dashboard.last_updated_at || dashboard.last_updated_from) && (
        <footer className="flex flex-wrap gap-x-5 gap-y-1.5 border-t border-border px-5 py-3 text-caption text-text-muted sm:px-6">
          {dashboard.last_updated_at && (
            <span className="inline-flex items-center gap-1.5">
              <Clock3 aria-hidden className="size-3.5 shrink-0" />
              Updated {formatDate(dashboard.last_updated_at)}
            </span>
          )}
          {dashboard.last_updated_from && (
            <span className="inline-flex min-w-0 items-center gap-1.5">
              <FileText aria-hidden className="size-3.5 shrink-0" />
              <span className="break-all">Latest résumé · {dashboard.last_updated_from}</span>
            </span>
          )}
        </footer>
      )}
    </section>
  );
}
