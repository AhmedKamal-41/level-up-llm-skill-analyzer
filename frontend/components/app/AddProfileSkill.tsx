"use client";

import { useEffect, useId, useRef, useState } from "react";
import { LoaderCircle, Plus, Search } from "lucide-react";

import { patchDashboard, searchProfileSkills } from "@/lib/api/dashboard";
import type { SkillRef } from "@/lib/api/plans";
import { useProfileRevision } from "@/lib/useProfileRevision";

export function AddProfileSkill() {
  const id = useId();
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const revision = useProfileRevision();
  const [query, setQuery] = useState("");
  const [focused, setFocused] = useState(false);
  const [results, setResults] = useState<SkillRef[]>([]);
  const [searching, setSearching] = useState(false);
  const [pending, setPending] = useState<string | null>(null);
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
    if (pending) return;
    setPending(skill.id);
    setError("");
    try {
      await patchDashboard({ add: [skill.id] });
      setQuery("");
      setNotice(`${skill.display_name} added to your profile.`);
      input.current?.focus();
    } catch {
      setError(`Couldn’t add ${skill.display_name}. Please try again.`);
    } finally {
      setPending(null);
    }
  }

  return (
    <div
      className="relative w-full sm:w-64"
      onFocus={() => setFocused(true)}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) setFocused(false);
      }}
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          setQuery("");
          input.current?.focus();
        }
      }}
    >
      <label htmlFor={id} className="sr-only">Find a skill</label>
      <div className="relative">
        <Search aria-hidden className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-subtle" />
        <input
          id={id}
          ref={input}
          type="search"
          autoComplete="off"
          maxLength={100}
          placeholder="Search skills to add"
          value={query}
          readOnly={pending !== null}
          onChange={(event) => { setQuery(event.target.value); setNotice(""); }}
          onKeyDown={(event) => {
            if (event.key === "ArrowDown" && list.current) {
              event.preventDefault();
              list.current.querySelector("button")?.focus();
            }
          }}
          className="h-10 w-full rounded-btn border border-strong bg-elevated pl-9 pr-3 text-base text-text placeholder:text-text-muted focus-visible:outline-accent sm:text-sm"
        />
      </div>
      {focused && term && (
        <div className="absolute inset-x-0 top-full z-20 mt-1 rounded-btn border border-strong bg-elevated shadow-lg">
          {results.length > 0 && (
            <ul ref={list} aria-label="Skills to add" className="max-h-56 overflow-y-auto p-1">
              {results.map((skill) => (
                <li key={skill.id}>
                  <button
                    type="button"
                    aria-disabled={pending !== null}
                    aria-label={`Add ${skill.display_name} to profile`}
                    onClick={() => { void add(skill); }}
                    className="flex min-h-9 w-full items-center justify-between gap-3 rounded px-2 py-1.5 text-left text-sm hover:bg-bg-secondary focus-visible:outline-accent"
                  >
                    {skill.display_name}
                    {pending === skill.id
                      ? <LoaderCircle aria-hidden className="size-4 shrink-0 motion-safe:animate-spin" />
                      : <Plus aria-hidden className="size-4 shrink-0 text-text-muted" />}
                  </button>
                </li>
              ))}
            </ul>
          )}
          {!!error && <p role="alert" className="px-3 py-2 text-caption text-missing-text">{error}</p>}
          {!error && !results.length && (
            <p role="status" className="px-3 py-2 text-caption text-text-muted">
              {searching ? "Searching…" : "No matching skills to add."}
            </p>
          )}
        </div>
      )}
      <p role="status" className="sr-only">{notice}</p>
    </div>
  );
}
