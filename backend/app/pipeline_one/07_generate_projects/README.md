# Step 07 — Generate projects

The showcase project uses the extracted résumé skills to demonstrate work from the job description. The learning project builds on that stack and practices gaps taught by the selected courses. The generator uses short course references in its activities. The app replaces each valid reference with the catalog title when the same action names a skill the course teaches. Remaining course-backed gaps get a practical check with an expected result. If no selected course covers a gap, the project uses self-directed practice.

Showcase evidence includes résumé skills and role responsibilities with gap-bearing clauses removed. Learning evidence includes the full JD, gaps and course coverage. The worker checks showcase drafts for identified gaps and validates named stack technologies against the résumé. A rejected draft gets one correction attempt, followed by a grounded three-phase work sample if needed. Each project includes a concrete deliverable, a technology stack, three numbered implementation phases, and a reproducible demonstration.

The two calls run concurrently. A complete match needs only the showcase call. A single failed call in a two-project run leaves an unavailable message, and a run with no successful generation fails. Output is bounded by the model token limit.
