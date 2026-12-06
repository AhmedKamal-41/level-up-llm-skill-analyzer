"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowLeft } from "lucide-react";

import RequireSignIn from "@/components/session/RequireSignIn";
import PlanView from "@/components/app/PlanView";
import StickySaveBar from "@/components/app/StickySaveBar";
import { fetchPlanDetail, type PlanDetail } from "@/lib/api/plans";

export default function PlanPage({ params }: { params: { id: string } }) {
  return (
    <RequireSignIn what="this plan">
      <PlanContent params={params} />
    </RequireSignIn>
  );
}

function PlanContent({ params }: { params: { id: string } }) {
  const [plan, setPlan] = useState<PlanDetail | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    fetchPlanDetail(params.id, controller.signal)
      .then(setPlan)
      .catch(() => { if (!controller.signal.aborted) setPlan(null); });
    return () => controller.abort();
  }, [params.id]);

  useEffect(() => {
    // The course article appears after the request, so the browser's initial fragment scroll can miss it.
    if (plan?.id !== params.id) return;
    const id = window.location.hash.slice(1);
    if (!id || !plan.courses.some((course) => id === `course-${course.course_id}`)) return;
    const target = document.getElementById(id);
    target?.focus({ preventScroll: true });
    target?.scrollIntoView({ block: "start" });
  }, [plan, params.id]);

  if (plan?.id !== params.id) return null;

  return (
    <div className="pb-32">
      <Link
        href="/saved"
        className="inline-flex items-center gap-1.5 text-caption text-text-muted transition-colors duration-[140ms] ease-out hover:text-text"
      >
        <ArrowLeft className="size-3.5" aria-hidden />
        Back to saved plans
      </Link>

      <PlanView plan={plan} />

      <StickySaveBar />
    </div>
  );
}
