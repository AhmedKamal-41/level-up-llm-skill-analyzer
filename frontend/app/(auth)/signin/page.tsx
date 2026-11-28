"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { motion, useReducedMotion } from "motion/react";

import Wordmark from "@/components/landing/Wordmark";
import { GoogleIcon, startGoogleSignIn } from "@/components/session/EntryChoices";
import { useSession } from "@/components/session/SessionProvider";
import { Button, Card } from "@/components/ui";
import { establishGuestSession } from "@/lib/api/auth";
import { ease } from "@/lib/motion";

export default function SigninPage() {
  const reduced = useReducedMotion() ?? false;
  const router = useRouter();
  const { session } = useSession();
  const [callbackFailed, setCallbackFailed] = useState(false);

  useEffect(() => {
    // The backend sends a failed/cancelled Google sign-in back here with ?error=google.
    setCallbackFailed(new URLSearchParams(window.location.search).get("error") === "google");
  }, []);

  useEffect(() => {
    if (session.status === "authenticated") router.replace("/analyze");
  }, [session.status, router]);

  async function handleGuest() {
    await establishGuestSession().catch(() => null); // /analyze re-establishes if this failed
    router.push("/analyze");
  }

  return (
    <motion.div
      initial={reduced ? { opacity: 0 } : { opacity: 0, scale: 0.98 }}
      animate={reduced ? { opacity: 1 } : { opacity: 1, scale: 1 }}
      transition={{ duration: 0.25, ease: ease.out }}
      className="w-full max-w-[400px]"
    >
      <Card className="rounded-panel p-8">
        <div className="flex justify-center">
          <Wordmark />
        </div>
        <p className="mx-auto mt-4 max-w-[320px] text-center text-[14px] leading-[1.6] text-text-muted">
          Sign in to save your plans, build your skill profile, and get matched
          to jobs.
        </p>
        {callbackFailed && (
          <p role="alert" className="mt-4 text-center text-caption text-missing-text">
            Google sign-in didn&apos;t complete. Please try again.
          </p>
        )}
        <Button
          size="lg"
          onClick={startGoogleSignIn}
          leftIcon={<GoogleIcon />}
          className="mt-6 w-full"
        >
          Sign in with Google
        </Button>
        <Button variant="ghost" onClick={handleGuest} className="mt-2 w-full">
          Continue as guest instead
        </Button>
        <p className="mt-4 text-center text-[12px] text-text-muted">
          By continuing, you agree to our Terms and Privacy Policy.
        </p>
      </Card>
    </motion.div>
  );
}
