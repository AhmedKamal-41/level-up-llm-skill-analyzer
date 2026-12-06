import { X } from "lucide-react";

import { Card } from "@/components/ui";

type SkillCategorySectionProps = {
  title: string;
  skills: { id: string; name: string }[];
  onRemove: (id: string) => void;
  removing: boolean;
};

export default function SkillCategorySection({ title, skills, onRemove, removing }: SkillCategorySectionProps) {
  return (
    <Card>
      <h2 className="text-h5">{title}</h2>
      <ul className="mt-3 flex flex-wrap gap-2">
        {skills.map(({ id, name }) => (
          <li key={id}>
            <button
              type="button"
              aria-label={`Remove ${name} from profile`}
              disabled={removing}
              onClick={() => onRemove(id)}
              className="inline-flex min-h-8 items-center gap-2 rounded-pill border border-border px-3 text-caption hover:border-text-muted focus-visible:outline-accent disabled:opacity-60"
            >
              {name}<X aria-hidden className="size-3 text-text-muted" />
            </button>
          </li>
        ))}
      </ul>
    </Card>
  );
}
