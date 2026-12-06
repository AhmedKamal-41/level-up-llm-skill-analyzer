import { LoaderCircle, X } from "lucide-react";

type SkillCategorySectionProps = {
  title: string;
  skills: { id: string; name: string }[];
  totalSkills: number;
  onRemove: (id: string, name: string) => void;
  removing: string | null;
};

export default function SkillCategorySection({ title, skills, totalSkills, onRemove, removing }: SkillCategorySectionProps) {
  return (
    <div className="grid gap-x-5 gap-y-2.5 py-4 sm:grid-cols-[8.5rem_minmax(0,1fr)]">
      <div className="pt-1">
        <h3 className="flex items-baseline gap-2 text-sm font-medium capitalize text-text-muted">
          {title}<span className="font-mono text-xs tabular-nums">{skills.length}</span>
        </h3>
        <div aria-hidden className="mt-2 hidden h-1 w-16 overflow-hidden rounded-full bg-border sm:block">
          <div className="h-full rounded-full bg-[color:var(--report-accent)]" style={{ width: `${100 * skills.length / totalSkills}%` }} />
        </div>
      </div>
      <ul aria-label={title} className="flex min-w-0 flex-wrap gap-2">
        {skills.map(({ id, name }) => (
          <li className="max-w-full" key={id}>
            <button
              type="button"
              aria-label={`Remove ${name} from profile`}
              disabled={removing !== null}
              onClick={() => onRemove(id, name)}
              className="group inline-flex min-h-8 max-w-full items-center gap-2 rounded-btn border border-strong bg-elevated px-2.5 py-1 text-left text-caption text-text transition-colors hover:border-missing-border hover:bg-missing-bg focus-visible:outline-accent disabled:cursor-wait"
            >
              <span className="min-w-0 break-words">{name}</span>
              {removing === id ? (
                <LoaderCircle aria-hidden className="size-3 shrink-0 motion-safe:animate-spin" />
              ) : (
                <X aria-hidden className="size-3 shrink-0 text-subtle group-hover:text-missing-text" />
              )}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
