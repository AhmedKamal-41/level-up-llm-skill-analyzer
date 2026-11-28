"use client";

import type { ReactNode } from "react";
import { RotateCw } from "lucide-react";

import { Button, ButtonLink, Card } from "@/components/ui";

import { GoogleIcon, startGoogleSignIn } from "./EntryChoices";
import { useSession } from "./SessionProvider";

/**
 * Renders `children` only for a signed-in user. Guests get a sign-in prompt, and the
 * children (and so their data fetches) never mount. The backend still enforces
 * ownership on every endpoint — this is the UX layer, not the security boundary.
 */
export default function RequireSignIn({
  children,
  what,
}: {
  children: ReactNode;
  /** e.g. "your saved plans" — completes "Sign in to see …". */
  what: string;
}) {
  const { session } = useSession();

  if (session.status === "loading") return null;
  if (session.status === "error") return <SessionErrorNotice />;
  if (session.status === "guest") return <SignInPrompt what={what} />;
  return <>{children}</>;
}

export function SignInPrompt({ what }: { what: string }) {
  return (
    <Card className="mx-auto max-w-[480px] text-center">
      <h1 className="text-h4">Sign in to see {what}</h1>
      <p className="mt-2 text-body text-text-muted">
        Sign in with Google to run analyses, save plans, and use the dashboard.
      </p>
      <div className="mt-5 flex flex-wrap justify-center gap-3">
        <Button onClick={startGoogleSignIn} leftIcon={<GoogleIcon />}>
          Sign in with Google
        </Button>
        <ButtonLink href="/analyze" variant="secondary">
          Continue as guest
        </ButtonLink>
      </div>
    </Card>
  );
}

export function SessionErrorNotice() {
  const { retry } = useSession();
  return (
    <Card className="mx-auto max-w-[480px] text-center" role="alert">
      <h1 className="text-h4">We couldn&apos;t check your session</h1>
      <p className="mt-2 text-body text-text-muted">
        Something went wrong reaching SkillBridge. Check your connection and try again.
      </p>
      <Button onClick={retry} leftIcon={<RotateCw />} className="mt-5">
        Retry
      </Button>
    </Card>
  );
}
