import { ChevronDown, TrendingUp, Zap } from "lucide-react";
import type { Element, ElementContent, Root } from "hast";
import ReactMarkdown, { type Components } from "react-markdown";

import { Card } from "@/components/ui";
import { formatProjectText } from "@/lib/format";

// The model sometimes wraps its whole answer in an outer ```markdown fence. Strip
// only that outer fence (inner fences, e.g. in a README outline, are left alone).
const OUTER_FENCE_RE = /^(`{3,})(markdown|md)?[ \t]*\r?\n([\s\S]*?)\r?\n\1$/i;

function stripOuterFence(markdown: string): string {
  const trimmed = markdown.trim();
  const match = OUTER_FENCE_RE.exec(trimmed);
  if (!match) return trimmed;
  const [, fence, language, body] = match;
  if (!language && body.split(/\r?\n/).some((line) => line.trimEnd() === fence)) return trimmed;
  return body.trim();
}

const markdownComponents: Components = {
  h1: ({ children }) => (
    <h4 className="mb-2 mt-5 text-xl font-semibold tracking-tight text-text first:mt-0">{children}</h4>
  ),
  h2: ({ children }) => (
    <h4 className="mb-2 mt-6 text-xl font-semibold leading-snug tracking-tight text-text first:mt-0">{children}</h4>
  ),
  h3: ({ children }) => (
    <h5 className="mb-2 mt-5 text-sm font-semibold text-text first:mt-0">{children}</h5>
  ),
  h4: ({ children }) => (
    <h6 className="mb-1 mt-3 text-[13px] font-medium text-text-muted first:mt-0">{children}</h6>
  ),
  details: ({ children, open }) => (
    <details open={open} className="group my-2 min-w-0 rounded-btn border border-border bg-bg px-3 open:pb-3">{children}</details>
  ),
  summary: ({ children }) => (
    <summary className="flex cursor-pointer list-none items-center justify-between gap-3 rounded-sm py-3 text-sm font-semibold focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent [&::-webkit-details-marker]:hidden">
      <span className="min-w-0">{children}</span>
      <ChevronDown aria-hidden className="size-4 shrink-0 text-text-muted transition-transform group-open:rotate-180 motion-reduce:transition-none" />
    </summary>
  ),
  p: ({ children, className }) => (
    <p className={`mb-3 text-[14px] leading-[1.7] text-text last:mb-0 ${className === "project-pitch" ? "rounded-btn border border-border bg-elevated px-4 py-3" : ""}`}>{children}</p>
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

function firstAction(list: Element): string {
  const item = list.children.find((child) => child.type === "element" && child.tagName === "li");
  if (item?.type !== "element") return "";
  const paragraph = item.children.find((child) => child.type === "element" && child.tagName === "p");
  const content = paragraph?.type === "element" ? paragraph.children : item.children;
  return content
    .filter((child) => child.type !== "element" || !["ul", "ol", "pre"].includes(child.tagName))
    .map(headingText).join("").replace(/\s+/g, " ").trim();
}

function formatProjectNode(node: Root["children"][number]) {
  if (node.type === "text") {
    node.value = formatProjectText(node.value);
    return;
  }
  if (node.type !== "element" || node.tagName === "pre" || node.tagName === "code") return;
  for (const key of ["alt", "title"]) {
    const text = node.properties[key];
    if (typeof text === "string") node.properties[key] = formatProjectText(text);
  }
  node.children.forEach(formatProjectNode);
}

// Work on parsed Markdown so headings inside code blocks stay literal and inline
// formatting, ordered lists, and reference definitions keep their normal behavior.
function foldProjectPhases() {
  return (tree: Root) => {
    tree.children.forEach(formatProjectNode);
    const children: Root["children"] = [];
    const blocks = tree.children.filter((child): child is Element => child.type === "element");
    const [title, pitch] = blocks;
    if (title && /^h[1-3]$/.test(title.tagName) && pitch?.tagName === "p") {
      pitch.properties.className = ["project-pitch"];
    }
    const numberedStep = /^(?:phase|step)\s+\d+\b/i;
    const hasNumberedSteps = blocks.some((node) =>
      /^h[1-6]$/.test(node.tagName) && numberedStep.test(headingText(node).trim()),
    );
    let firstPhase = true;
    let phase: Element | null = null;
    let phaseDepth = 0;
    let summaryForPreview: Element | null = null;
    for (const node of tree.children) {
      if (node.type === "element" && /^h[1-6]$/.test(node.tagName)) {
        const depth = Number(node.tagName[1]);
        if (depth <= phaseDepth) phase = null;
        const label = headingText(node).trim();
        if (numberedStep.test(label) || (!hasNumberedSteps && /^implementation (?:steps|phases)\s*:?$/i.test(label))) {
          phaseDepth = depth;
          summaryForPreview = { type: "element", tagName: "summary", properties: {}, children: [...node.children] };
          phase = {
            type: "element", tagName: "details", properties: { open: firstPhase },
            children: [summaryForPreview],
          };
          children.push(phase);
          firstPhase = false;
          continue;
        }
      }
      if (phase && node.type !== "doctype") {
        phase.children.push(node);
        if (summaryForPreview && node.type === "element" && node.tagName === "ol") {
          const action = firstAction(node);
          if (action) {
            summaryForPreview.children.push({
              type: "element", tagName: "span",
              properties: {
                ariaHidden: "true",
                className: ["mt-1", "line-clamp-2", "text-xs", "font-normal", "leading-relaxed", "text-text-muted", "group-open:hidden"],
              },
              children: [{ type: "text", value: formatProjectText(action) }],
            });
            summaryForPreview = null;
          }
        }
      } else children.push(node);
    }
    tree.children = children;
  };
}

export default function ProjectMarkdownCard({ markdown, isCurrent }: { markdown: string; isCurrent: boolean }) {
  const Icon = isCurrent ? Zap : TrendingUp;
  const body = stripOuterFence(markdown);
  const border = isCurrent ? "border-l-matched-text" : "border-l-violet-400 [.light_&]:border-l-violet-600";
  const badge = isCurrent
    ? "border-matched-border bg-matched-bg text-matched-text"
    : "border-violet-400/30 bg-violet-400/15 text-violet-200 [.light_&]:text-violet-800";
  return (
    <Card className={`h-full min-w-0 border-l-[3px] p-5 [overflow-wrap:anywhere] sm:p-6 ${border}`}>
      <h3 className={`inline-flex max-w-full items-center gap-2 rounded-pill border px-3 py-1 text-xs font-semibold ${badge}`}>
        <Icon className="size-3.5 shrink-0" aria-hidden />
        {isCurrent ? "Showcase project · Use your current skills" : "Learning project · Practice your skill gaps"}
      </h3>
      <div className="mt-4 min-w-0">
        {body ? (
          <ReactMarkdown components={markdownComponents} rehypePlugins={[foldProjectPhases]}>{body}</ReactMarkdown>
        ) : <p className="text-sm text-text-muted">This report has no project brief.</p>}
      </div>
    </Card>
  );
}
