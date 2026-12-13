"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowRight, BookOpen, ChartNoAxesColumn, Layers, Plus, SlidersHorizontal, Target } from "lucide-react";

import DashboardHistory from "@/components/app/DashboardHistory";
import DashboardReport from "@/components/app/DashboardReport";
import DashboardSkills from "@/components/app/DashboardSkills";
import TargetExperiencePicker from "@/components/app/TargetExperiencePicker";
import RequireSignIn from "@/components/session/RequireSignIn";
import { Button, ButtonLink } from "@/components/ui";
import { fetchDashboard, fetchDashboardInsights, type DashboardInsights, type DashboardPlan, type DashboardResponse } from "@/lib/api/dashboard";
import { fetchPlanDetail, type PlanDetail } from "@/lib/api/plans";
import { useProfileRevision } from "@/lib/useProfileRevision";

export default function DashboardPage() {
  return (
    <RequireSignIn what="your dashboard">
      <DashboardContent />
    </RequireSignIn>
  );
}

function RetryNotice({ message, retry }: { message: string; retry: () => void }) {
  return (
    <div role="alert" className="flex flex-wrap items-center gap-3 rounded-card border border-border bg-bg-secondary p-5">
      <p className="text-sm">{message}</p>
      <Button size="sm" variant="secondary" onClick={retry}>Retry</Button>
    </div>
  );
}

function LatestReport({ latest, retry }: { latest: DashboardPlan; retry: () => void }) {
  const [plan, setPlan] = useState<PlanDetail | null>();
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    fetchPlanDetail(latest.id, controller.signal).then(setPlan).catch(() => {
      if (!controller.signal.aborted) setPlan(null);
    });
    return () => controller.abort();
  }, [latest.id, attempt]);

  if (plan === undefined) return <p role="status" className="text-sm text-text-muted">Loading latest analysis…</p>;
  if (!plan) return <RetryNotice message="Couldn’t load your latest analysis." retry={() => {
    setPlan(undefined);
    setAttempt((n) => n + 1);
    retry();
  }} />;
  return <DashboardReport plan={plan} title={latest.title} />;
}

function DashboardContent() {
  const revision = useProfileRevision();
  const [profile, setProfile] = useState<DashboardResponse | null>();
  const [insights, setInsights] = useState<DashboardInsights | null>();
  const [profileAttempt, setProfileAttempt] = useState(0);
  const [insightsAttempt, setInsightsAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    fetchDashboard(controller.signal).then(setProfile).catch(() => {
      if (!controller.signal.aborted) setProfile(null);
    });
    return () => controller.abort();
  }, [revision, profileAttempt]);

  useEffect(() => {
    function refreshOnReturn() {
      if (document.visibilityState === "visible") setInsightsAttempt((n) => n + 1);
    }
    document.addEventListener("visibilitychange", refreshOnReturn);
    return () => document.removeEventListener("visibilitychange", refreshOnReturn);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    fetchDashboardInsights(controller.signal).then(setInsights).catch(() => {
      if (!controller.signal.aborted) setInsights(null);
    });
    return () => controller.abort();
  }, [insightsAttempt]);

  const categories = profile ? Object.values(profile.skills_by_category).filter((skills) => skills.length) : [];
  const metrics = [
    { label: "Profile skills", value: profile ? new Set(categories.flat()).size : null, Icon: Layers },
    { label: "Skill categories", value: profile ? categories.length : null, Icon: ChartNoAxesColumn },
    { label: "Saved plans", value: insights?.saved_plan_count, Icon: BookOpen },
  ];
  const latest = insights?.recent_plans[0];

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">Dashboard</h1>
          <p className="mt-2 text-sm text-text-muted sm:text-base">Your skill profile and fit across the roles you’ve analyzed.</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <ButtonLink href="#skill-inventory" variant="secondary" size="sm" leftIcon={<SlidersHorizontal />}>Manage skills</ButtonLink>
          <ButtonLink href="/analyze" size="sm" leftIcon={<Plus />}>New analysis</ButtonLink>
        </div>
      </header>

      <dl aria-label="Account overview" className="grid grid-cols-3 divide-x divide-border rounded-card border border-border bg-bg-secondary py-4 sm:py-5">
        {metrics.map(({ label, value, Icon }) => (
          <div key={label} className="flex min-w-0 flex-col gap-2 px-3 sm:px-6">
            <dt className="flex min-h-8 items-center gap-2 text-xs leading-4 text-text-muted sm:min-h-0 sm:text-sm">
              <Icon className="hidden size-4 text-[color:var(--report-accent)] sm:block" aria-hidden />{label}
            </dt>
            <dd className="text-2xl font-semibold leading-none tracking-tight tabular-nums sm:text-3xl">{value ?? "N/A"}</dd>
          </div>
        ))}
      </dl>

      {insights === undefined && <p role="status" className="text-sm text-text-muted">Loading saved analyses…</p>}
      {insights === null && <RetryNotice message="Couldn’t load your saved analyses." retry={() => setInsightsAttempt((n) => n + 1)} />}
      {insights && (latest ? (
        <LatestReport key={latest.id} latest={latest} retry={() => setInsightsAttempt((n) => n + 1)} />
      ) : (
        <section className="rounded-card border border-border bg-bg-secondary p-6 sm:p-8">
          <Target className="mb-4 size-7 text-[color:var(--report-accent)]" aria-hidden />
          <h2 className="text-xl font-semibold tracking-tight">Analyze your first role</h2>
          <p className="mb-4 mt-2 max-w-prose text-sm leading-relaxed text-text-muted">Compare your résumé with a job description to see your fit score, missing skills, and recommended courses here.</p>
          <ButtonLink href="/analyze" variant="secondary" size="sm" rightIcon={<ArrowRight />}>Start an analysis</ButtonLink>
        </section>
      ))}

      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
        <div className="min-w-0 scroll-mt-24" id="skill-inventory">
          {profile === undefined && <p role="status" className="text-sm text-text-muted">Loading skills…</p>}
          {profile === null && <RetryNotice message="Couldn’t load your skills." retry={() => setProfileAttempt((n) => n + 1)} />}
          {profile && <DashboardSkills dashboard={profile} />}
        </div>
        <div className="min-w-0 space-y-5">
          {latest && insights && <DashboardHistory plans={insights.recent_plans} />}
          <section className="rounded-card border border-border bg-bg-secondary p-5 sm:p-6">
            <h2 className="text-xl font-semibold tracking-tight">Job preferences</h2>
            <p className="mb-4 mt-1 text-sm text-text-muted">Choose the level you want to see in your job matches.</p>
            <TargetExperiencePicker />
            <Link className="mt-5 inline-flex items-center gap-1.5 rounded text-sm font-medium text-text underline-offset-4 hover:underline focus-visible:outline-accent" href="/jobs">
              View job matches <ArrowRight aria-hidden className="size-3.5" />
            </Link>
          </section>
        </div>
      </div>
    </div>
  );
}
