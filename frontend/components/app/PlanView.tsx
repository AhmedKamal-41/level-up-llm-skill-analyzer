"use client";

import { motion, useReducedMotion } from "motion/react";
import { ChevronDown, FileText, TrendingUp, Zap } from "lucide-react";
import type { Element, ElementContent, Root } from "hast";
import ReactMarkdown, { type Components } from "react-markdown";

import CourseCard from "@/components/app/CourseCard";
import SkillMatchPanel from "@/components/app/SkillMatchPanel";
import { Card } from "@/components/ui";
import type { PlanDetail } from "@/lib/api/plans";
import { formatDate } from "@/lib/format";
import { ease } from "@/lib/motion";

const skillList = new Intl.ListFormat("en", { style: "long", type: "conjunction" });

const sectionStaggerVariants = {
  hidden: {},
  visible: { transition: { staggerChildren: 0.08 } },
};

// Renders a plan's content (header, skills, courses, projects). Page chrome — the
// back link and save bar for saved plans, or the guest banner — lives in the caller.
export default function PlanView({ plan }: { plan: PlanDetail }) {
  const reduced = useReducedMotion() ?? false;
  const sectionFadeUpVariants = {
    hidden: reduced ? { opacity: 0 } : { opacity: 0, y: 8 },
    visible: {
      opacity: 1,
      y: 0,
      transition: { duration: 0.25, ease: ease.out },
    },
  };

  const projects = [plan.project_one_md, plan.project_two_md];
  const coveredIds = new Set(plan.courses.flatMap((course) => course.skills_covered.map((skill) => skill.id)));
  const uncovered = plan.missing_skills.filter((skill) => !coveredIds.has(skill.id));

  return (
    <motion.div
      initial="hidden"
      animate="visible"
      variants={sectionStaggerVariants}
      className="mt-5 [overflow-wrap:anywhere]"
    >
      <motion.section variants={sectionFadeUpVariants}>
        <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">Your skill gap report</h1>
        <p className="mt-2 inline-flex items-center gap-1.5 text-[14px] text-text-muted">
          <FileText className="size-3.5" aria-hidden />
          Generated {formatDate(plan.created_at)}
        </p>
      </motion.section>

      <motion.section variants={sectionFadeUpVariants} className="mt-8">
        <SkillMatchPanel plan={plan} />
      </motion.section>

      <motion.section variants={sectionFadeUpVariants} className="mt-12">
        <SectionHeading>Recommended courses</SectionHeading>
        <div className="mt-6 space-y-4">
          {plan.courses.length ? plan.courses.map((course) => (
            <CourseCard key={course.course_id} course={course} breakdown={plan.score_breakdown} />
          )) : (
            <p className="text-sm text-text-muted">
              {plan.missing_skills.length
                ? "The course catalog has no recommendations for the gaps in this report."
                : "No missing skills were identified for a course recommendation."}
            </p>
          )}
          {plan.courses.length > 0 && uncovered.length > 0 && (
            <p className="text-sm text-text-muted">
              Study {skillList.format(uncovered.map((skill) => skill.display_name))} separately.
            </p>
          )}
        </div>
      </motion.section>

      <motion.section variants={sectionFadeUpVariants} className="mt-12">
        <SectionHeading>Recommended projects</SectionHeading>
        <div className="mt-6 space-y-4">
          {projects.map((markdown, index) => (
            <ProjectMarkdownCard key={index} markdown={markdown} isCurrent={index === 0} />
          ))}
        </div>
      </motion.section>
    </motion.div>
  );
}

function SectionHeading({ children }: { children: React.ReactNode }) {
  return (
    <div>
      <h2 className="text-2xl font-semibold tracking-tight">{children}</h2>
      <div className="mt-3 h-px bg-border" />
    </div>
  );
}

// The model sometimes wraps its whole answer in an outer ```markdown fence — strip
// only that outer fence (inner fences, e.g. in a README outline, are left alone).
const OUTER_FENCE_RE = /^```(?:markdown)?\s*\n([\s\S]*?)\n```\s*$/i;

function stripOuterFence(markdown: string): string {
  const trimmed = markdown.trim();
  const match = OUTER_FENCE_RE.exec(trimmed);
  return match ? match[1].trim() : trimmed;
}

const markdownComponents: Components = {
  h1: ({ children }) => (
    <h4 className="mb-2 mt-5 text-xl font-semibold tracking-tight text-text first:mt-0">{children}</h4>
  ),
  h2: ({ children }) => (
    <h4 className="mb-2 mt-5 text-lg font-semibold leading-snug text-text first:mt-0">{children}</h4>
  ),
  h3: ({ children }) => (
    <h5 className="mb-1.5 mt-4 text-[14px] font-semibold text-text first:mt-0">{children}</h5>
  ),
  h4: ({ children }) => (
    <h6 className="mb-1 mt-3 text-[13px] font-medium text-text-muted first:mt-0">{children}</h6>
  ),
  details: ({ children, open }) => (
    <details open={open} className="group my-3 rounded-btn border border-border bg-bg/50 px-4 open:pb-3">{children}</details>
  ),
  summary: ({ children }) => (
    <summary className="flex cursor-pointer list-none items-center justify-between gap-2 py-3 text-sm font-semibold focus-visible:outline-accent [&::-webkit-details-marker]:hidden">
      <span>{children}</span>
      <ChevronDown aria-hidden className="size-4 shrink-0 text-text-muted transition-transform group-open:rotate-180 motion-reduce:transition-none" />
    </summary>
  ),
  p: ({ children }) => (
    <p className="mb-3 text-[14px] leading-[1.7] text-text last:mb-0">{children}</p>
  ),
  ul: ({ children }) => (
    <ul className="mb-3 list-disc space-y-1 pl-5 text-[14px] leading-[1.7] text-text last:mb-0">
      {children}
    </ul>
  ),
  ol: ({ children }) => (
    <ol className="mb-3 list-decimal space-y-1 pl-5 text-[14px] leading-[1.7] text-text last:mb-0">
      {children}
    </ol>
  ),
  li: ({ children }) => <li className="pl-1 marker:text-text-muted">{children}</li>,
  strong: ({ children }) => <strong className="font-semibold text-text">{children}</strong>,
  em: ({ children }) => <em className="italic text-text">{children}</em>,
  a: ({ children, href }) => (
    <a
      href={href}
      target="_blank"
      rel="noreferrer"
      className="text-accent underline underline-offset-2 hover:text-accent-hover"
    >
      {children}
    </a>
  ),
  hr: () => <hr className="my-4 border-border" />,
  blockquote: ({ children }) => (
    <blockquote className="border-l-2 border-border pl-3 text-text-muted italic">
      {children}
    </blockquote>
  ),
  pre: ({ children }) => (
    <pre className="my-3 overflow-x-auto rounded-card border border-border bg-elevated p-4 font-mono text-[13px] leading-relaxed text-text">
      {children}
    </pre>
  ),
  code: ({ className, children }) => (
    <code
      className={
        className ?? "rounded bg-elevated px-1.5 py-0.5 font-mono text-[0.9em] text-text"
      }
    >
      {children}
    </code>
  ),
};

function headingText(node: ElementContent): string {
  if (node.type === "text") return node.value;
  return node.type === "element" ? node.children.map(headingText).join("") : "";
}

// Work on parsed Markdown so headings inside code blocks stay literal and inline
// formatting, ordered lists, and reference definitions keep their normal behavior.
function foldProjectPhases() {
  return (tree: Root) => {
    const children: Root["children"] = [];
    let phase: Element | null = null;
    let phaseDepth = 0;
    let firstPhase = true;
    for (const node of tree.children) {
      if (node.type === "element" && /^h[1-6]$/.test(node.tagName)) {
        const depth = Number(node.tagName[1]);
        if (depth <= phaseDepth) phase = null;
        if (/^phase\s+\d+\b/i.test(headingText(node).trim())) {
          phaseDepth = depth;
          phase = {
            type: "element", tagName: "details", properties: { open: firstPhase },
            children: [{ type: "element", tagName: "summary", properties: {}, children: node.children }],
          };
          children.push(phase);
          firstPhase = false;
          continue;
        }
      }
      if (phase && node.type !== "doctype") phase.children.push(node);
      else children.push(node);
    }
    tree.children = children;
  };
}

function ProjectMarkdownCard({ markdown, isCurrent }: { markdown: string; isCurrent: boolean }) {
  const Icon = isCurrent ? Zap : TrendingUp;
  return (
    <Card className="min-w-0 p-5 sm:p-6">
      <h3 className="inline-flex items-center gap-2 rounded-pill bg-[color:var(--report-tint)] px-3 py-1.5 text-sm font-semibold text-[color:var(--report-accent)]">
        <Icon className="size-4" aria-hidden />
        {isCurrent ? "Showcase project · Use your current skills" : "Learning project · Practice your skill gaps"}
      </h3>
      <div className="mt-4 max-w-[80ch]">
        {markdown.trim() ? (
          <ReactMarkdown components={markdownComponents} rehypePlugins={[foldProjectPhases]}>{stripOuterFence(markdown)}</ReactMarkdown>
        ) : <p className="text-sm text-text-muted">This report has no project brief.</p>}
      </div>
    </Card>
  );
}
