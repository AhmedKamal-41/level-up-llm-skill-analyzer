"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { motion, useReducedMotion } from "motion/react";
import { Filter } from "lucide-react";

import RequireSignIn from "@/components/session/RequireSignIn";
import PlanRow from "@/components/app/PlanRow";
import { Button, ButtonLink, Divider, Input } from "@/components/ui";
import { deletePlan, fetchPlanSummaries, type PlanSummary, type SavedPlansQuery } from "@/lib/api/plans";
import { ease } from "@/lib/motion";

const PAGE_SIZE = 30;
const EMPTY_FILTERS = { q: "", minFit: null };
type PageResult = { query: SavedPlansQuery; rows: PlanSummary[] | null };

const rowStaggerVariants = {
  hidden: {},
  visible: { transition: { staggerChildren: 0.04 } },
};

export default function SavedPage() {
  return (
    <RequireSignIn what="your saved plans">
      <SavedContent />
    </RequireSignIn>
  );
}

function SavedContent() {
  const reduced = useReducedMotion() ?? false;
  const rowFadeUpVariants = {
    hidden: reduced ? { opacity: 0 } : { opacity: 0, y: 8 },
    visible: {
      opacity: 1,
      y: 0,
      transition: { duration: 0.25, ease: ease.out },
    },
  };
  const [query, setQuery] = useState<SavedPlansQuery>({ ...EMPTY_FILTERS, sort: "newest", offset: 0 });
  const [result, setResult] = useState<PageResult | null>(null);
  const [filterOpen, setFilterOpen] = useState(false);
  const [deleteError, setDeleteError] = useState("");
  const deleting = useRef(new Set<string>());
  const activeFilters = Number(Boolean(query.q)) + Number(query.minFit !== null);

  useEffect(() => {
    const controller = new AbortController();
    fetchPlanSummaries(query, PAGE_SIZE + 1, controller.signal)
      .then((rows) => {
        if (controller.signal.aborted) return;
        if (!rows.length && query.offset > 0) {
          // Deleting the final row on a page can move the last page back.
          setQuery((current) => current === query ? { ...query, offset: query.offset - PAGE_SIZE } : current);
          return;
        }
        setResult({ query, rows });
      })
      .catch(() => {
        if (!controller.signal.aborted) setResult({ query, rows: null });
      });
    return () => controller.abort();
  }, [query]);

  function applyFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const score = String(data.get("minFit") ?? "");
    setQuery({ ...query, q: String(data.get("q") ?? "").trim(), minFit: score ? Number(score) : null, offset: 0 });
    setFilterOpen(false);
  }

  function clearFilters() {
    setQuery({ ...query, ...EMPTY_FILTERS, offset: 0 });
    setFilterOpen(false);
  }

  async function handleDelete(id: string) {
    if (deleting.current.has(id)) return;
    deleting.current.add(id);
    setDeleteError("");
    try {
      await deletePlan(id);
    } catch {
      setDeleteError("Couldn’t delete this plan. Please try again.");
    } finally {
      deleting.current.delete(id);
      setQuery((current) => ({ ...current }));
    }
  }

  const rows = result?.query === query ? result.rows : undefined;
  const hasNext = Boolean(rows && rows.length > PAGE_SIZE);

  return (
    <div>
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-h3">Saved plans</h1>
          <p className="mt-2 text-[14px] text-text-muted">
            Review your saved plans and skill gap analyses.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <Button type="button" variant="secondary" size="sm" leftIcon={<Filter />}
            aria-expanded={filterOpen} aria-controls="plan-filters" onClick={() => setFilterOpen(!filterOpen)}>
            {activeFilters ? `Filter (${activeFilters})` : "Filter"}
          </Button>
          <label className="flex items-center gap-2 text-caption font-medium">
            Sort by date
            <select value={query.sort}
              onChange={(event) => setQuery({ ...query, sort: event.target.value as SavedPlansQuery["sort"], offset: 0 })}
              className="h-8 rounded-btn border border-border bg-elevated px-2 text-text focus-visible:outline-accent">
              <option value="newest">Newest first</option>
              <option value="oldest">Oldest first</option>
            </select>
          </label>
        </div>
      </header>

      {filterOpen && (
        <form id="plan-filters" onSubmit={applyFilters}
          className="mt-5 flex flex-wrap items-end gap-4 rounded-card border border-border p-4">
          <label className="grid min-w-0 flex-1 basis-52 gap-1 text-caption font-medium">
            Job description keyword
            <Input name="q" defaultValue={query.q} maxLength={200} />
          </label>
          <label className="grid gap-1 text-caption font-medium">
            Minimum fit score (%)
            <Input name="minFit" type="number" min={0} max={100} step={1} defaultValue={query.minFit ?? ""} />
          </label>
          <Button type="submit" size="sm">Apply filters</Button>
          <Button type="button" variant="secondary" size="sm" onClick={clearFilters}>Clear filters</Button>
        </form>
      )}

      {deleteError && <p role="alert" className="mt-4 text-missing-text">{deleteError}</p>}
      <div className="mt-8">
        {rows === undefined ? (
          <p role="status">Loading saved plans…</p>
        ) : rows === null ? (
          <div className="flex items-center gap-3">
            <p role="alert">Couldn’t load your saved plans.</p>
            <Button variant="secondary" size="sm" onClick={() => setQuery({ ...query })}>Retry</Button>
          </div>
        ) : !rows.length && activeFilters ? (
          <div className="grid justify-items-center gap-4 py-20">
            <p>No saved plans match your filters.</p>
            {!filterOpen && <Button variant="secondary" onClick={clearFilters}>Clear filters</Button>}
          </div>
        ) : !rows.length ? (
          <EmptyState />
        ) : (
          <motion.div
            initial="hidden"
            animate="visible"
            variants={rowStaggerVariants}
          >
            {rows.slice(0, PAGE_SIZE).map((plan, i) => (
              <motion.div key={plan.id} variants={rowFadeUpVariants}>
                {i > 0 && <Divider spacing="none" />}
                <PlanRow plan={plan} onDelete={handleDelete} />
              </motion.div>
            ))}
          </motion.div>
        )}
        {rows && (query.offset > 0 || hasNext) && (
          <nav aria-label="Saved plans pages" className="mt-5 flex items-center gap-3">
            <Button variant="secondary" size="sm" disabled={query.offset === 0}
              onClick={() => setQuery({ ...query, offset: query.offset - PAGE_SIZE })}>Previous</Button>
            <span className="text-caption">Page {query.offset / PAGE_SIZE + 1}</span>
            <Button variant="secondary" size="sm" disabled={!hasNext}
              onClick={() => setQuery({ ...query, offset: query.offset + PAGE_SIZE })}>Next</Button>
          </nav>
        )}
      </div>
    </div>
  );
}

function EmptyState() {
  return (
    <div className="flex flex-col items-center py-20 text-center">
      <p className="text-body">No saved plans yet</p>
      <div className="mt-4">
        <ButtonLink href="/analyze">Start a new analysis</ButtonLink>
      </div>
    </div>
  );
}
