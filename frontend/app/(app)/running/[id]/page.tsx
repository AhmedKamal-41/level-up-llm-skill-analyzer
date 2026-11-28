"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Clock } from "lucide-react";

import PlanView from "@/components/app/PlanView";
import StageList from "@/components/app/StageList";
import { GoogleIcon, startGoogleSignIn } from "@/components/session/EntryChoices";
import { useSession } from "@/components/session/SessionProvider";
import { Button, ButtonLink } from "@/components/ui";
import { fetchRunStatus, RunNotFoundError } from "@/lib/api/analyze";
import type { PlanDetail } from "@/lib/api/plans";

const STAGES = [
  "Parsing your resume",
  "Extracting your skills",
  "Reading the job description",
  "Finding the gap",
  "Picking your courses",
  "Generating your projects",
];

const POLL_INTERVAL_MS = 1000;

export default function RunningPage({ params }: { params: { id: string } }) {
  const router = useRouter();
  const { session } = useSession();
  // ui_stage from the API: 0..5 while running, 6 when every stage is done.
  const [uiStage, setUiStage] = useState(0);
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const [failed, setFailed] = useState(false);
  const [failureMessage, setFailureMessage] = useState<string | null>(null);
  // 404: the report expired (guest reports live one hour), or isn't this browser's.
  const [gone, setGone] = useState(false);
  // A guest has no saved plan to navigate to — the plan comes back inline.
  const [guestPlan, setGuestPlan] = useState<PlanDetail | null>(null);

  // Poll the run until it completes (→ its plan) or fails.
  useEffect(() => {
    let active = true;

    async function poll() {
      try {
        const run = await fetchRunStatus(params.id);
        if (!active) return;
        setUiStage(run.ui_stage);
        if (run.status === "completed") {
          if (run.plan_id) {
            router.push(`/plans/${run.plan_id}`); // signed-in → the saved plan
          } else if (run.plan) {
            setGuestPlan(run.plan); // guest → render inline, no navigation
          }
          return;
        }
        if (run.status === "failed") {
          setFailed(true);
          setFailureMessage(run.error_message);
          return;
        }
      } catch (err) {
        if (err instanceof RunNotFoundError) {
          if (active) setGone(true); // stop polling — it isn't coming back
          return;
        }
        // transient network/server error — keep polling
      }
      if (active) setTimeout(poll, POLL_INTERVAL_MS);
    }

    poll();
    return () => {
      active = false;
    };
  }, [params.id, router]);

  // Elapsed time ticker, 1 Hz — only while the run is still in progress.
  const finished = failed || gone || guestPlan !== null;
  useEffect(() => {
    if (finished) return;
    const interval = setInterval(() => {
      setElapsedSeconds((s) => s + 1);
    }, 1000);
    return () => clearInterval(interval);
  }, [finished]);

  if (gone) {
    return (
      <div className="mx-auto max-w-[480px] text-center">
        <h1 className="text-[24px] font-medium leading-[1.15]">This report is no longer available</h1>
        <p className="mt-2 text-body text-text-muted">
          Guest reports are kept for one hour, and only in the browser that created them.
          {session.status !== "authenticated" && " Sign in with Google to save future analyses."}
        </p>
        <div className="mt-6 flex flex-wrap justify-center gap-3">
          {session.status === "authenticated" ? (
            <ButtonLink href="/analyze">Start a new analysis</ButtonLink>
          ) : (
            <Button onClick={startGoogleSignIn} leftIcon={<GoogleIcon />}>
              Sign in with Google
            </Button>
          )}
        </div>
      </div>
    );
  }

  // Guest result: render the plan inline. There is no ownership-checked way to save a
  // guest report into an account, so we invite them to sign in for future analyses.
  if (guestPlan) {
    return (
      <div className="pb-16">
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-card border border-border bg-elevated p-4">
          <p className="text-body">
            Sign in to save future analyses.{" "}
            <span className="text-text-muted">
              This guest report stays available for one hour in this browser.
            </span>
          </p>
          <Button size="sm" onClick={startGoogleSignIn} leftIcon={<GoogleIcon />}>
            Sign in to save future analyses
          </Button>
        </div>
        <PlanView plan={guestPlan} />
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-[480px]">
      <header className="text-center">
        <h1 className="text-[24px] font-medium leading-[1.15]">
          {failed ? "Something went wrong" : "Crafting your plan"}
        </h1>
        <p className="mt-2 text-body text-text-muted">
          {failed
            ? failureMessage ?? "We couldn't finish this analysis. Head back and try again."
            : "We're analyzing your details to build your optimal plan."}
        </p>
        {failed && (
          <div className="mt-6">
            <ButtonLink href="/analyze">Try again</ButtonLink>
          </div>
        )}
      </header>

      {!failed && (
        <div className="mt-12">
          <StageList stages={STAGES} currentStage={uiStage} />
        </div>
      )}

      <div className="mt-8 text-center" hidden={failed}>
        <div className="inline-flex items-center gap-1.5 rounded-pill bg-bg-secondary px-3 py-1 text-caption text-text-muted">
          <Clock className="size-3.5" aria-hidden />
          <span className="font-mono tabular-nums">
            {formatElapsed(elapsedSeconds)}
          </span>
          <span>elapsed</span>
        </div>
        <p className="mt-2 text-caption text-text-muted">
          Usually under 30 seconds.
        </p>
      </div>
    </div>
  );
}

function formatElapsed(seconds: number): string {
  const minutes = Math.floor(seconds / 60);
  const secs = seconds % 60;
  return `${pad(minutes)}:${pad(secs)}`;
}

function pad(n: number): string {
  return n.toString().padStart(2, "0");
}
