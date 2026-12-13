"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { motion, useReducedMotion } from "motion/react";
import { ArrowRight } from "lucide-react";

import ResumeDropzone, {
  type SelectedFile,
} from "@/components/app/ResumeDropzone";
import EntryChoices, {
  GoogleIcon,
  startGoogleSignIn,
} from "@/components/session/EntryChoices";
import { SessionErrorNotice } from "@/components/session/RequireSignIn";
import { useSession } from "@/components/session/SessionProvider";
import { Button, Textarea } from "@/components/ui";
import { AnalyzeError, createAnalysis } from "@/lib/api/analyze";
import {
  establishGuestSession,
  fetchGuestSession,
  type GuestSession,
} from "@/lib/api/auth";
import { fadeUp } from "@/lib/motion";

const TRIAL_USED_MESSAGE =
  "You’ve used your free analysis. Sign in with Google to run another and save your plans.";
const GENERIC_ERROR = "We couldn't start your analysis. Please try again.";
const SESSION_EXPIRED = "Your session expired. Please sign in again.";

// Logged-out visitors: "unknown" until GET /guest/session answers.
type GuestView =
  | { kind: "unknown" }
  | { kind: "choose" }
  | { kind: "form"; trialAvailable: boolean; runId: string | null };

export default function AnalyzePage() {
  const { session, retry } = useSession();
  const [guestView, setGuestView] = useState<GuestView>({ kind: "unknown" });
  // Set when the signed-in form was refused because the session expired. Kept at page
  // level so the message survives the session re-check (which flips us to logged-out).
  const [sessionExpired, setSessionExpired] = useState(false);

  // For a logged-out visitor, ask the backend whether this browser already chose
  // guest mode. A first-time visitor gets the choice; a returning guest the form.
  useEffect(() => {
    if (session.status !== "guest") return;
    let active = true;
    fetchGuestSession()
      .then((guest) => active && setGuestView(viewFor(guest)))
      .catch(() => active && setGuestView({ kind: "choose" }));
    return () => {
      active = false;
    };
  }, [session.status]);

  if (sessionExpired && session.status !== "authenticated") {
    return <SessionExpiredNotice />;
  }
  if (session.status === "loading") return null;
  if (session.status === "error") return <SessionErrorNotice />;

  if (session.status === "authenticated") {
    return (
      <AnalyzeForm
        mode="signed-in"
        needsTarget={!session.user.target_experience}
        onSessionExpired={() => {
          setSessionExpired(true);
          retry(); // re-check /me so the header drops the signed-in navigation
        }}
      />
    );
  }

  if (guestView.kind === "unknown") return null;
  if (guestView.kind === "choose") {
    return (
      <EntryChoices
        heading="Start your analysis"
        onGuest={(guest) =>
          setGuestView(guest ? viewFor(guest) : { kind: "form", trialAvailable: true, runId: null })
        }
      />
    );
  }
  return (
    <AnalyzeForm
      mode="guest"
      trialAvailable={guestView.trialAvailable}
      reportRunId={guestView.runId}
      onTrialUsed={(runId) => setGuestView({ kind: "form", trialAvailable: false, runId })}
    />
  );
}

function SessionExpiredNotice() {
  return (
    <div
      role="alert"
      className="mx-auto max-w-[480px] rounded-card border border-border bg-elevated p-6 text-center"
    >
      <p className="text-body">{SESSION_EXPIRED}</p>
      <Button onClick={startGoogleSignIn} leftIcon={<GoogleIcon />} className="mt-5">
        Sign in with Google
      </Button>
    </div>
  );
}

function viewFor(guest: GuestSession): GuestView {
  if (!guest.established) return { kind: "choose" };
  return { kind: "form", trialAvailable: guest.trial_available, runId: guest.run_id };
}

type AnalyzeFormProps =
  | { mode: "signed-in"; needsTarget: boolean; onSessionExpired: () => void }
  | {
      mode: "guest";
      trialAvailable: boolean;
      reportRunId: string | null;
      onTrialUsed: (runId: string | null) => void;
    };

function AnalyzeForm(props: AnalyzeFormProps) {
  const router = useRouter();
  const reduced = useReducedMotion() ?? false;
  const [file, setFile] = useState<SelectedFile | null>(null);
  const [jdText, setJdText] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Synchronous guard: a double-click fires twice before `submitting` re-renders.
  const inFlight = useRef(false);

  const isGuest = props.mode === "guest";
  const apiMode = isGuest ? "guest" : "user";
  const trialUsed = isGuest && !props.trialAvailable;
  const isReady = file !== null && jdText.trim().length > 0 && !trialUsed;

  async function handleAnalyze() {
    if (!file || inFlight.current) return;
    inFlight.current = true;
    setSubmitting(true);
    setError(null);
    try {
      let runId: string;
      try {
        runId = await createAnalysis(file.file, jdText, apiMode);
      } catch (err) {
        // A guest whose identity is missing (cleared cookies, or the guest-session call
        // failed earlier): establish it, then retry exactly once.
        if (isGuest && err instanceof AnalyzeError && err.code === "guest_session_required") {
          await establishGuestSession();
          runId = await createAnalysis(file.file, jdText, apiMode);
        } else {
          throw err;
        }
      }
      router.push(`/running/${runId}`);
      return; // keep the button disabled while we navigate
    } catch (err) {
      handleError(err);
    }
    inFlight.current = false;
    setSubmitting(false);
  }

  function handleError(err: unknown) {
    if (!(err instanceof AnalyzeError)) {
      setError(GENERIC_ERROR);
      return;
    }
    if (err.code === "guest_trial_used" && props.mode === "guest") {
      props.onTrialUsed(err.runId);
      return;
    }
    if (err.code === "session_expired" && props.mode === "signed-in") {
      // The backend refused before touching any guest allowance or starting a run.
      setError(SESSION_EXPIRED);
      props.onSessionExpired();
      return;
    }
    if (err.status === 422 && err.detail) {
      setError(err.detail);
      return;
    }
    if (err.status === 429) {
      setError("Too many analyses from your network today. Please try again later.");
      return;
    }
    setError(err.detail ?? GENERIC_ERROR);
  }

  return (
    <div>
      <motion.div {...fadeUp(0, reduced)}>
        <h1 className="text-h3">Start a new analysis</h1>
        <p className="mt-2 text-body text-text-muted">
          Drop your resume, paste the job description, and we&apos;ll build your
          plan.
        </p>
      </motion.div>

      {props.mode === "signed-in" && props.needsTarget && (
        <p className="mt-5 rounded-card border border-border bg-elevated p-4 text-body">
          <Link href="/jobs" className="font-medium text-accent underline">Complete your job profile</Link>
          {" "}to see openings at your target experience level.
        </p>
      )}

      {props.mode === "guest" && (
        <motion.div
          {...fadeUp(0.03, reduced)}
          role={trialUsed ? "alert" : undefined}
          className="mt-6 flex flex-wrap items-center justify-between gap-3 rounded-card border border-border bg-elevated p-4"
        >
          <p className="text-body">
            {trialUsed ? (
              TRIAL_USED_MESSAGE
            ) : (
              <>
                Guest mode includes one free analysis.{" "}
                <span className="text-text-muted">Sign in to save your plans.</span>
              </>
            )}
          </p>
          <div className="flex items-center gap-3">
            {trialUsed && props.reportRunId && (
              <Link
                href={`/running/${props.reportRunId}`}
                className="text-caption text-accent hover:text-accent-hover"
              >
                View your report
              </Link>
            )}
            <Button
              size="sm"
              variant={trialUsed ? "primary" : "secondary"}
              onClick={startGoogleSignIn}
              leftIcon={<GoogleIcon />}
            >
              Sign in with Google
            </Button>
          </div>
        </motion.div>
      )}

      <motion.div
        {...fadeUp(0.05, reduced)}
        className="mt-8 grid gap-6 md:grid-cols-2 md:gap-y-2"
      >
        <div className="grid min-w-0 gap-y-2 md:row-span-3 md:grid-rows-subgrid">
          <label htmlFor="resume" className="block text-body font-medium">
            Resume
          </label>
          <ResumeDropzone
            inputId="resume"
            file={file}
            onFileSelect={setFile}
            onClear={() => setFile(null)}
          />
        </div>
        <div className="grid min-w-0 gap-y-2 md:row-span-3 md:grid-rows-subgrid">
          <label htmlFor="jd" className="block text-body font-medium">
            Job description
          </label>
          <Textarea
            id="jd"
            value={jdText}
            onChange={(event) => setJdText(event.target.value)}
            placeholder="Paste the full job description here..."
            aria-describedby="jd-tip"
            className="min-h-[240px]"
          />
          <p id="jd-tip" className="text-caption text-text-muted">
            Tip: include the full posting for the best skill match.
          </p>
        </div>
      </motion.div>

      <motion.div {...fadeUp(0.1, reduced)} className="mt-8">
        <Button
          size="lg"
          rightIcon={<ArrowRight />}
          onClick={handleAnalyze}
          disabled={!isReady || submitting}
          className="w-full md:w-auto"
        >
          {submitting ? "Starting…" : "Analyze the gap"}
        </Button>
        {error && (
          <p role="alert" className="mt-3 text-caption text-missing-text">
            {error}
          </p>
        )}
      </motion.div>
    </div>
  );
}
