"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import Wordmark from "@/components/landing/Wordmark";
import { useSession } from "@/components/session/SessionProvider";
import { ButtonLink } from "@/components/ui";
import { cn } from "@/lib/utils";

const SECTION_LINKS = [
  { label: "Product", href: "/#product" },
  { label: "How it works", href: "/#how-it-works" },
  { label: "Skill scoring", href: "/#skill-scoring" },
  { label: "FAQ", href: "/#faq" },
];

const linkStyle = "inline-flex items-center whitespace-nowrap rounded-btn text-sm text-text-muted transition-colors hover:text-text focus-visible:outline-accent";

export default function MarketingNav() {
  const { session } = useSession();
  const signedIn = session.status === "authenticated";
  const [scrolled, setScrolled] = useState(false);

  useEffect(() => {
    function onScroll() {
      setScrolled(window.scrollY > 8);
    }
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  return (
    <header
      className={cn(
        "sticky top-0 z-40 border-b bg-[color-mix(in_srgb,var(--bg)_92%,transparent)] backdrop-blur-lg",
        "transition-colors duration-[140ms] ease-out",
        scrolled ? "border-border" : "border-transparent",
      )}
    >
      <div className="mx-auto grid max-w-[1200px] grid-cols-[1fr_auto] items-center px-2 min-[380px]:px-4 md:h-16 md:grid-cols-[1fr_auto_1fr] md:px-6 lg:px-8">
        <Link href="/" aria-label="SkillBridge home" className="inline-flex h-14 w-fit items-center rounded-btn focus-visible:outline-accent md:h-auto">
          <Wordmark className="max-[379px]:gap-1.5" textClassName="max-[379px]:text-base" versionClassName="hidden sm:inline-flex" />
        </Link>

        <nav aria-label="Primary" className="col-span-2 row-start-2 flex items-center justify-between border-t border-border px-1 md:col-span-1 md:col-start-2 md:row-start-1 md:gap-5 md:border-0 md:px-0 lg:gap-7">
          {SECTION_LINKS.map(({ href, label }) => (
            <Link key={href} href={href} className={cn(linkStyle, "h-10")}>
              {label}
            </Link>
          ))}
        </nav>

        <div className="col-start-2 row-start-1 flex items-center justify-end gap-1 min-[380px]:gap-2 md:col-start-3 lg:gap-4">
          <Link href={signedIn ? "/dashboard" : "/signin"} className={cn(linkStyle, "h-10 font-medium text-text max-[379px]:text-[13px]")}>
            {signedIn ? "Dashboard" : "Sign in"}
          </Link>
          <ButtonLink href="/start" size="sm" className="whitespace-nowrap max-[379px]:[&>span]:px-2">
            Try the analysis
          </ButtonLink>
        </div>
      </div>
    </header>
  );
}
