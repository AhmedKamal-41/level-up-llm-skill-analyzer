/** Auth + guest-session API client. */

import { apiFetch, csrfHeaders } from "./base";

export type Me = {
  id: string;
  email: string;
  name: string | null;
  avatar_url: string | null;
};

/** GET /me → the user, or null when logged out (401). Throws on network/server errors. */
export async function fetchMe(): Promise<Me | null> {
  const response = await apiFetch("/me");
  if (response.status === 401) return null;
  if (!response.ok) throw new Error(`GET /me failed: ${response.status}`);
  return response.json();
}

/** POST /auth/google/logout — revokes the server session and clears its cookies. */
export async function logout(): Promise<void> {
  const response = await apiFetch("/auth/google/logout", {
    method: "POST",
    headers: csrfHeaders(),
  });
  if (!response.ok) throw new Error(`POST /auth/google/logout failed: ${response.status}`);
}

export type GuestSession = {
  /** Whether this browser already chose guest mode (holds a server-issued guest cookie). */
  established: boolean;
  trial_available: boolean;
  /** The guest's report, while it is still within its one-hour lifetime. */
  run_id: string | null;
};

/** GET /guest/session — status only; never creates an identity. */
export async function fetchGuestSession(): Promise<GuestSession> {
  const response = await apiFetch("/guest/session");
  if (!response.ok) throw new Error(`GET /guest/session failed: ${response.status}`);
  return response.json();
}

/**
 * POST /guest/session — "Continue as guest". Establishes (or re-confirms) this
 * browser's guest identity. Does not spend the free analysis.
 */
export async function establishGuestSession(): Promise<GuestSession> {
  const response = await apiFetch("/guest/session", { method: "POST" });
  if (!response.ok) throw new Error(`POST /guest/session failed: ${response.status}`);
  return response.json();
}
