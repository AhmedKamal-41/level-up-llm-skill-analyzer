import { notifyProfileChange } from "../useProfileRevision";
import { apiFetch, csrfHeaders } from "./base";
import type { SkillRef } from "./plans";

export type DashboardResponse = {
  last_updated_from: string | null;
  last_updated_at: string | null;
  skills_by_category: Record<string, string[]>;
  skill_names: Record<string, string>;
};

export async function fetchDashboard(): Promise<DashboardResponse> {
  const response = await apiFetch("/dashboard");
  if (!response.ok) throw new Error(`GET /dashboard failed: ${response.status}`);
  return response.json();
}

export async function searchProfileSkills(query: string, signal: AbortSignal): Promise<SkillRef[]> {
  const params = new URLSearchParams({ q: query });
  const response = await apiFetch(`/dashboard/skills?${params}`, { signal });
  if (!response.ok) throw new Error(`Skill search failed: ${response.status}`);
  return response.json();
}

export async function patchDashboard(changes: { add?: string[]; remove?: string[] }): Promise<DashboardResponse> {
  const response = await apiFetch("/dashboard", {
    method: "PATCH",
    headers: { "Content-Type": "application/json", ...csrfHeaders() },
    body: JSON.stringify(changes),
  });
  if (!response.ok) throw new Error(`PATCH /dashboard failed: ${response.status}`);
  const dashboard: DashboardResponse = await response.json();
  notifyProfileChange("skills");
  return dashboard;
}
