"use client";

import { useEffect, useState } from "react";

type ProfileChange = "skills" | "target";

// Only an invalidation marker is shared between tabs. Profile data stays on the server.
export function notifyProfileChange(change: ProfileChange) {
  const key = `skillbridge:profile:${change}`;
  window.dispatchEvent(new Event(key));
  try {
    window.localStorage.setItem(key, crypto.randomUUID());
  } catch {
    // Returning to the tab also revalidates when browser storage is unavailable.
  }
}

export function watchProfileChange(change: ProfileChange, refresh: () => void, local = true) {
  const key = `skillbridge:profile:${change}`;
  function onStorage(event: StorageEvent) {
    if (event.key === key) refresh();
  }
  function onVisibility() {
    if (document.visibilityState === "visible") refresh();
  }
  if (local) window.addEventListener(key, refresh);
  window.addEventListener("storage", onStorage);
  document.addEventListener("visibilitychange", onVisibility);
  return () => {
    window.removeEventListener(key, refresh);
    window.removeEventListener("storage", onStorage);
    document.removeEventListener("visibilitychange", onVisibility);
  };
}

export function useProfileRevision(local = true) {
  const [revision, setRevision] = useState(0);
  useEffect(() => watchProfileChange("skills", () => setRevision((n) => n + 1), local), [local]);
  return revision;
}
