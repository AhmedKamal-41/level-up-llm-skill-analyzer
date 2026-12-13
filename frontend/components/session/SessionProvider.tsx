"use client";

/**
 * The signed-in state for the whole app, from GET /me (the server session is the only
 * source of truth). The browser does not keep user details in local storage.
 *
 *   loading        → the check is in flight; render neutral UI
 *   authenticated  → 200, with the real user
 *   guest          → 401, logged out
 *   error          → network/server failure; offer retry()
 */

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

import { fetchMe, logout, patchTargetExperience, type ExperienceLevel, type Me } from "@/lib/api/auth";
import { notifyProfileChange, watchProfileChange } from "@/lib/useProfileRevision";

export type SessionState =
  | { status: "loading" }
  | { status: "authenticated"; user: Me }
  | { status: "guest" }
  | { status: "error" };

type SessionContextValue = {
  session: SessionState;
  retry: () => void;
  saveTargetExperience: (level: ExperienceLevel) => Promise<void>;
  /** Revoke the server session, drop all user state, and go to the entry screen. */
  signOut: () => Promise<void>;
};

/** Where a signed-out visitor lands: the guest / Google choice. */
export const ENTRY_PATH = "/start";

const SessionContext = createContext<SessionContextValue | null>(null);

export default function SessionProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<SessionState>({ status: "loading" });
  const version = useRef(0);

  const load = useCallback(async (background = false) => {
    const request = ++version.current;
    if (!background) setSession({ status: "loading" });
    try {
      const user = await fetchMe();
      if (request === version.current) {
        setSession(user ? { status: "authenticated", user } : { status: "guest" });
      }
    } catch {
      if (!background && request === version.current) setSession({ status: "error" });
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const authenticated = session.status === "authenticated";
  useEffect(() => {
    if (authenticated) return watchProfileChange("target", () => { void load(true); }, false);
  }, [authenticated, load]);

  const saveTargetExperience = useCallback(async (target: ExperienceLevel) => {
    const user = await patchTargetExperience(target);
    version.current += 1;
    setSession({ status: "authenticated", user });
    notifyProfileChange("target");
  }, []);

  // A page restored from the back/forward cache still shows whatever it rendered
  // before (e.g. the previous user's plans after sign-out). Reload it so it re-checks
  // the session instead.
  useEffect(() => {
    function onPageShow(event: PageTransitionEvent) {
      if (event.persisted) window.location.reload();
    }
    window.addEventListener("pageshow", onPageShow);
    return () => window.removeEventListener("pageshow", onPageShow);
  }, []);

  const signOut = useCallback(async () => {
    await logout(); // the caller shows an error if the server doesn't confirm
    setSession({ status: "guest" });
    try {
      window.sessionStorage.clear();
    } catch {
      // storage can be unavailable (private mode); nothing user-specific lives there anyway
    }
    // A full navigation (not router.push) discards every in-memory page, the client
    // router cache, and this tab's history entry for the signed-in page.
    window.location.replace(ENTRY_PATH);
  }, []);

  const value = useMemo(() => ({
    session, retry: () => { void load(); }, signOut, saveTargetExperience,
  }), [session, load, signOut, saveTargetExperience]);
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionContextValue {
  const value = useContext(SessionContext);
  if (!value) throw new Error("useSession must be used inside <SessionProvider>");
  return value;
}

/** The letter shown in the avatar: first letter of the name, else of the email. */
export function profileInitial(user: Me): string {
  const source = user.name?.trim() || user.email.trim();
  return (source[0] ?? "?").toUpperCase();
}
