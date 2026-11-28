"use client";

// The public entry screen: a guest with one free analysis, or Google sign-in. The
// landing page's main call to action and sign-out both lead here.

import { useEffect } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";

import Wordmark from "@/components/landing/Wordmark";
import EntryChoices from "@/components/session/EntryChoices";
import { SessionErrorNotice } from "@/components/session/RequireSignIn";
import { useSession } from "@/components/session/SessionProvider";

export default function StartPage() {
  const router = useRouter();
  const { session } = useSession();

  useEffect(() => {
    if (session.status === "authenticated") router.replace("/analyze");
  }, [session.status, router]);

  return (
    <div className="w-full max-w-[760px] py-12">
      <Link
        href="/"
        className="inline-block rounded-btn outline-none focus-visible:ring-2 focus-visible:ring-accent/40"
      >
        <Wordmark />
      </Link>
      <div className="mt-8">
        {session.status === "error" ? (
          <SessionErrorNotice />
        ) : session.status === "guest" ? (
          <EntryChoices heading="Get your gap plan" onGuest={() => router.push("/analyze")} />
        ) : null}
      </div>
    </div>
  );
}
