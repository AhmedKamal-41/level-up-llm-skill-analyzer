/**
 * Jobs API client — the live replacement for lib/mock-data/jobs.ts.
 *
 * The backend ranks postings by overlap with the signed-in user's skills and returns
 * matched/missing as {id, display_name, category} objects. `location` may be null.
 */

import { apiFetch } from "./base";
import type { ExperienceLevel } from "./auth";
import type { SkillRef } from "./plans";

export type JobSort = "match" | "newest";

export type JobMatch = {
  id: string;
  company: string;
  title: string;
  location: string | null;
  url: string;
  posted_at: string;
  first_published_at: string | null;
  experience_level: ExperienceLevel | null;
  overlap: number;
  matched_skills: SkillRef[];
  missing_skills: SkillRef[];
};

export async function fetchJobs(sort: JobSort, signal?: AbortSignal): Promise<JobMatch[]> {
  const response = await apiFetch(`/jobs?sort=${sort}`, { signal });
  if (!response.ok) throw new Error(`GET /jobs failed: ${response.status}`);
  return response.json();
}
