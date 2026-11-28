/** Analyze API client — trigger a run and poll it. */

import { apiFetch } from "./base";
import type { PlanDetail } from "./plans";

export type RunStatus = {
  run_id: string;
  status: "queued" | "running" | "completed" | "failed";
  current_stage: number | null;
  /** StageList active index (0..5); 6 means every stage is done. */
  ui_stage: number;
  error_message: string | null;
  /** Signed-in runs: the saved Plan's id (navigate to /plans/{id}). */
  plan_id: string | null;
  /** Guest runs: the plan inline (guests have no saved Plan to navigate to). */
  plan: PlanDetail | null;
};

/** A refused POST /analyze, carrying the backend's machine-readable reason. */
export class AnalyzeError extends Error {
  constructor(
    readonly status: number,
    /** e.g. "guest_trial_used", "guest_session_required", "rate_limited", "enqueue_failed" */
    readonly code: string | null,
    readonly detail: string | null,
    /** For guest_trial_used: the guest's report, if it still exists. */
    readonly runId: string | null = null,
  ) {
    super(detail ?? `POST /analyze failed: ${status}`);
  }
}

/** POST the resume + JD as multipart and return the new run id. */
export async function createAnalysis(file: File, jdText: string): Promise<string> {
  const form = new FormData();
  form.append("resume", file);
  form.append("jd_text", jdText);

  // Don't set Content-Type — the browser adds the multipart boundary.
  const response = await apiFetch("/analyze", { method: "POST", body: form });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new AnalyzeError(
      response.status,
      typeof body?.error === "string" ? body.error : null,
      typeof body?.detail === "string" ? body.detail : null,
      typeof body?.run_id === "string" ? body.run_id : null,
    );
  }
  const body = await response.json();
  return body.run_id;
}

/** Thrown by fetchRunStatus when the run is gone: expired, unknown, or not yours. */
export class RunNotFoundError extends Error {}

export async function fetchRunStatus(runId: string): Promise<RunStatus> {
  const response = await apiFetch(`/runs/${runId}`);
  if (response.status === 404) throw new RunNotFoundError(`run ${runId} not found`);
  if (!response.ok) throw new Error(`GET /runs/${runId} failed: ${response.status}`);
  return response.json();
}
