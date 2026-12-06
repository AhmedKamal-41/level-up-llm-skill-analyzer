"use client";

import { useEffect, useId, useState } from "react";
import { Plus } from "lucide-react";

import { patchDashboard, searchProfileSkills } from "@/lib/api/dashboard";
import type { SkillRef } from "@/lib/api/plans";
import { useProfileRevision } from "@/lib/useProfileRevision";

export function AddProfileSkill() {
  const id = useId();
  const revision = useProfileRevision();
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<SkillRef[]>([]);
  const [searching, setSearching] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const term = query.trim();

  useEffect(() => {
    setError("");
    setResults([]);
    setSearching(Boolean(term));
    if (!term) return;
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const matches = await searchProfileSkills(term, controller.signal);
        if (!controller.signal.aborted) setResults(matches);
      } catch {
        if (!controller.signal.aborted) setError("Couldn’t search for skills. Please try again.");
      } finally {
        if (!controller.signal.aborted) setSearching(false);
      }
    }, 200);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [term, revision]);

  async function add(skill: SkillRef) {
    setPending(true);
    setError("");
    try {
      await patchDashboard({ add: [skill.id] });
      setQuery("");
      setNotice(`${skill.display_name} added to your profile.`);
    } catch {
      setError("Couldn’t add that skill. Please try again.");
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="max-w-md">
      <label htmlFor={id} className="block text-body font-medium">Find a skill</label>
      <input
        id={id}
        type="search"
        autoComplete="off"
        placeholder="Search skills to add"
        value={query}
        onChange={(event) => { setQuery(event.target.value); setNotice(""); }}
        onKeyDown={(event) => { if (event.key === "Escape") setQuery(""); }}
        disabled={pending}
        className="mt-2 h-10 w-full rounded-btn border border-border bg-elevated px-3 text-body text-text placeholder:text-text-muted focus-visible:outline-accent"
      />
      {term && results.length > 0 && (
        <ul className="mt-1 max-h-60 overflow-y-auto rounded-btn border border-border bg-elevated">
          {results.map((skill) => (
            <li key={skill.id}>
              <button
                type="button"
                disabled={pending}
                aria-label={`Add ${skill.display_name} to profile`}
                onClick={() => { void add(skill); }}
                className="flex w-full items-center justify-between gap-3 px-3 py-2 text-left text-body hover:bg-elevated-hi focus-visible:outline-accent"
              >
                {skill.display_name}
                <Plus aria-hidden className="size-4 text-text-muted" />
              </button>
            </li>
          ))}
        </ul>
      )}
      <p role="status" className="mt-1 text-caption text-text-muted">
        {term && searching ? "Searching…" : notice || (term && !error && !results.length ? "No matching skills to add." : "")}
      </p>
      {error && <p role="alert" className="mt-1 text-caption text-missing-text">{error}</p>}
    </div>
  );
}
