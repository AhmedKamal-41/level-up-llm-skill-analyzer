"use client";

import { useId, useState } from "react";

import { useSession } from "@/components/session/SessionProvider";
import { EXPERIENCE_LABELS, type ExperienceLevel } from "@/lib/api/auth";

export default function TargetExperiencePicker() {
  const { session, saveTargetExperience } = useSession();
  const id = useId();
  const [pending, setPending] = useState<ExperienceLevel | null>(null);
  const [error, setError] = useState("");
  if (session.status !== "authenticated") return null;

  async function save(level: ExperienceLevel) {
    setError("");
    setPending(level);
    try {
      await saveTargetExperience(level);
    } catch {
      setError("Couldn’t save your target experience. Please try again.");
    } finally {
      setPending(null);
    }
  }

  return (
    <div>
      <label htmlFor={id} className="block text-body font-medium">Target experience</label>
      <select
        id={id}
        value={pending ?? session.user.target_experience ?? ""}
        onChange={(event) => { void save(event.target.value as ExperienceLevel); }}
        disabled={pending !== null}
        className="mt-2 h-10 w-full max-w-xs rounded-btn border border-border bg-elevated px-3 text-body text-text focus-visible:outline-accent"
      >
        <option value="" disabled>Choose a level</option>
        {Object.entries(EXPERIENCE_LABELS).map(([level, label]) => (
          <option key={level} value={level}>{label}</option>
        ))}
      </select>
      {error && <p role="alert" className="mt-2 text-caption text-missing-text">{error}</p>}
    </div>
  );
}
