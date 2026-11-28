"use client";

import { useState } from "react";
import { ArrowRight, UserRound } from "lucide-react";

import { Button, Card } from "@/components/ui";
import { establishGuestSession, type GuestSession } from "@/lib/api/auth";
import { GOOGLE_LOGIN_URL } from "@/lib/api/base";

/** Start Google sign-in (the backend redirects to Google and back to /analyze). */
export function startGoogleSignIn() {
  window.location.href = GOOGLE_LOGIN_URL;
}

/**
 * The two ways in: a guest with one free analysis, or Google sign-in.
 *
 * Choosing guest only establishes this browser's guest identity (POST /guest/session)
 * — no account, no Google, and the free analysis is not spent. If that call fails
 * (e.g. offline) we still continue: the analyze page re-establishes it on submit.
 */
export default function EntryChoices({
  onGuest,
  heading = "How would you like to continue?",
}: {
  onGuest: (session: GuestSession | null) => void;
  heading?: string;
}) {
  const [choosingGuest, setChoosingGuest] = useState(false);

  async function handleGuest() {
    setChoosingGuest(true);
    let session: GuestSession | null = null;
    try {
      session = await establishGuestSession();
    } catch {
      session = null;
    }
    onGuest(session);
    setChoosingGuest(false);
  }

  return (
    <section aria-labelledby="entry-choices-heading">
      <h1 id="entry-choices-heading" className="text-h3">
        {heading}
      </h1>
      <div className="mt-6 grid gap-4 md:grid-cols-2">
        <Card className="flex flex-col">
          <UserRound className="size-5 text-text-muted" aria-hidden />
          <h2 className="mt-3 text-h4">Continue as guest</h2>
          <p className="mt-1 flex-1 text-body text-text-muted">
            One free résumé analysis. No account needed.
          </p>
          <Button
            variant="secondary"
            size="lg"
            onClick={handleGuest}
            disabled={choosingGuest}
            rightIcon={<ArrowRight />}
            className="mt-5 w-full"
          >
            {choosingGuest ? "Opening…" : "Continue as guest"}
          </Button>
        </Card>
        <Card className="flex flex-col">
          <GoogleIcon className="size-5" />
          <h2 className="mt-3 text-h4">Sign in with Google</h2>
          <p className="mt-1 flex-1 text-body text-text-muted">
            Run analyses, save plans, and use the dashboard.
          </p>
          <Button
            size="lg"
            onClick={startGoogleSignIn}
            leftIcon={<GoogleIcon />}
            className="mt-5 w-full"
          >
            Sign in with Google
          </Button>
        </Card>
      </div>
    </section>
  );
}

export function GoogleIcon({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 18 18" xmlns="http://www.w3.org/2000/svg" aria-hidden className={className}>
      <path
        fill="#4285F4"
        d="M17.64 9.205c0-.639-.057-1.252-.164-1.841H9v3.481h4.844a4.14 4.14 0 0 1-1.796 2.716v2.259h2.908c1.702-1.567 2.684-3.875 2.684-6.615z"
      />
      <path
        fill="#34A853"
        d="M9 18c2.43 0 4.467-.806 5.956-2.18l-2.908-2.259c-.806.54-1.837.86-3.048.86-2.344 0-4.328-1.584-5.036-3.711H.957v2.332A8.997 8.997 0 0 0 9 18z"
      />
      <path
        fill="#FBBC05"
        d="M3.964 10.71A5.41 5.41 0 0 1 3.682 9c0-.593.102-1.17.282-1.71V4.958H.957A8.996 8.996 0 0 0 0 9c0 1.452.348 2.827.957 4.042l3.007-2.332z"
      />
      <path
        fill="#EA4335"
        d="M9 3.58c1.321 0 2.508.454 3.44 1.345l2.582-2.58C13.463.891 11.426 0 9 0A8.997 8.997 0 0 0 .957 4.958L3.964 7.29C4.672 5.163 6.656 3.58 9 3.58z"
      />
    </svg>
  );
}
