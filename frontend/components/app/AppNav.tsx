"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { motion, AnimatePresence, useReducedMotion } from "motion/react";
import { useEffect, useRef, useState } from "react";
import { ChevronDown, RotateCw } from "lucide-react";

import Wordmark from "@/components/landing/Wordmark";
import { profileInitial, useSession } from "@/components/session/SessionProvider";
import { Button, ButtonLink } from "@/components/ui";
import type { Me } from "@/lib/api/auth";
import { ease } from "@/lib/motion";
import { cn } from "@/lib/utils";

const ANALYZE_TAB = { label: "Analyze", href: "/analyze", matchPrefixes: ["/analyze", "/running"] };
// Private navigation — only rendered for a signed-in user.
const SIGNED_IN_TABS = [
  ANALYZE_TAB,
  { label: "Dashboard", href: "/dashboard", matchPrefixes: ["/dashboard"] },
  { label: "Saved Plans", href: "/saved", matchPrefixes: ["/saved", "/plans"] },
  { label: "Job Matches", href: "/jobs", matchPrefixes: ["/jobs"] },
];
const GUEST_TABS = [ANALYZE_TAB];

const UNDERLINE_TRANSITION = {
  duration: 0.24,
  ease: ease.drawer, // [0.32, 0.72, 0, 1]
};

export default function AppNav() {
  const pathname = usePathname();
  const { session, retry } = useSession();
  // While the session check is loading (or failed) the header stays neutral: no tabs,
  // no account controls — nothing that could be wrong for this visitor.
  const tabs =
    session.status === "authenticated"
      ? SIGNED_IN_TABS
      : session.status === "guest"
        ? GUEST_TABS
        : [];

  const showFullNav = session.status === "authenticated";

  return (
    <header
      className={cn(
        "sticky top-0 z-40 h-14 border-b border-border backdrop-blur-md",
        showFullNav && "max-md:h-auto",
        "bg-[color-mix(in_srgb,var(--bg)_60%,transparent)]",
      )}
    >
      <div className={cn(
        "mx-auto flex h-full max-w-[1180px] items-center justify-between px-4 sm:px-6",
        showFullNav && "max-md:grid max-md:grid-cols-[1fr_auto] max-md:gap-y-1 max-md:pt-2",
      )}>
        <Link
          href="/"
          className="rounded-btn outline-none focus-visible:ring-2 focus-visible:ring-accent/40"
        >
          <Wordmark />
        </Link>

        <nav aria-label="Application" className={cn(
          "flex h-full items-stretch",
          showFullNav && "max-md:col-span-2 max-md:row-start-2 max-md:h-10 max-md:w-full max-md:justify-between max-md:overflow-x-auto",
        )}>
          {tabs.map((tab) => {
            const isActive = tab.matchPrefixes.some((prefix) =>
              pathname === prefix || pathname.startsWith(`${prefix}/`),
            );
            return (
              <Link
                key={tab.href}
                href={tab.href}
                className={cn(
                  "relative inline-flex shrink-0 items-center whitespace-nowrap px-3 text-body",
                  showFullNav && "max-md:px-1.5 max-md:text-sm",
                  "outline-none focus-visible:ring-2 focus-visible:ring-accent/40",
                  "transition-colors duration-[140ms] ease-out",
                  isActive ? "text-text" : "text-text-muted hover:text-text",
                )}
              >
                {tab.label}
                {isActive && (
                  <motion.div
                    layoutId="active-tab-underline"
                    className="absolute inset-x-0 -bottom-px h-[2px] bg-accent"
                    transition={UNDERLINE_TRANSITION}
                  />
                )}
              </Link>
            );
          })}
        </nav>

        <div className="flex min-w-[88px] justify-end">
          {session.status === "authenticated" && <AvatarMenu user={session.user} />}
          {session.status === "guest" && (
            <ButtonLink href="/signin" size="sm">
              Sign in
            </ButtonLink>
          )}
          {session.status === "error" && (
            <Button variant="secondary" size="sm" leftIcon={<RotateCw />} onClick={retry}>
              Retry
            </Button>
          )}
        </div>
      </div>
    </header>
  );
}

function AvatarMenu({ user }: { user: Me }) {
  const reduced = useReducedMotion() ?? false;
  const { signOut } = useSession();
  const [open, setOpen] = useState(false);
  const [signingOut, setSigningOut] = useState(false);
  const [signOutError, setSignOutError] = useState(false);

  async function handleSignOut() {
    setSigningOut(true);
    setSignOutError(false);
    try {
      await signOut(); // navigates away on success
    } catch {
      setSignOutError(true);
      setSigningOut(false);
    }
  }
  const wrapperRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;

    function handleClickOutside(event: MouseEvent) {
      if (
        wrapperRef.current &&
        !wrapperRef.current.contains(event.target as Node)
      ) {
        setOpen(false);
      }
    }

    function handleEscape(event: KeyboardEvent) {
      if (event.key === "Escape") setOpen(false);
    }

    document.addEventListener("mousedown", handleClickOutside);
    document.addEventListener("keydown", handleEscape);
    return () => {
      document.removeEventListener("mousedown", handleClickOutside);
      document.removeEventListener("keydown", handleEscape);
    };
  }, [open]);

  return (
    <div ref={wrapperRef} className="relative">
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`Account menu for ${user.name ?? user.email}`}
        className={cn(
          "inline-flex items-center gap-1.5 rounded-pill p-0.5 pr-2",
          "outline-none focus-visible:ring-2 focus-visible:ring-accent/40",
          "transition-colors duration-[140ms] ease-out hover:bg-bg-secondary",
        )}
      >
        <span
          aria-hidden
          className="inline-flex size-8 items-center justify-center rounded-full bg-bg-secondary text-caption font-medium text-text-muted"
        >
          {profileInitial(user)}
        </span>
        <ChevronDown
          className={cn(
            "size-3.5 text-text-muted",
            !reduced && "transition-transform duration-[140ms] ease-out",
            !reduced && open && "rotate-180",
          )}
          aria-hidden
        />
      </button>

      <AnimatePresence>
        {open && (
          <motion.div
            initial={reduced ? { opacity: 0 } : { opacity: 0, y: -4 }}
            animate={reduced ? { opacity: 1 } : { opacity: 1, y: 0 }}
            exit={reduced ? { opacity: 0 } : { opacity: 0, y: -4 }}
            transition={{ duration: 0.14, ease: ease.out }}
            role="menu"
            className="absolute right-0 top-full mt-2 min-w-[200px] rounded-card border border-border bg-elevated p-1"
          >
            <div className="px-3 py-2">
              {user.name && <p className="truncate text-body text-text">{user.name}</p>}
              <p className="truncate text-caption text-text-muted">{user.email}</p>
            </div>
            <button
              type="button"
              role="menuitem"
              onClick={handleSignOut}
              disabled={signingOut}
              className={cn(
                "block w-full rounded-[6px] px-3 py-2 text-left text-body text-text",
                "transition-colors duration-[140ms] ease-out hover:bg-bg-secondary",
                "disabled:opacity-60",
              )}
            >
              {signingOut ? "Signing out…" : "Sign out"}
            </button>
            {signOutError && (
              <p role="alert" className="px-3 pb-2 text-caption text-missing-text">
                Couldn&apos;t sign out. Please try again.
              </p>
            )}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
