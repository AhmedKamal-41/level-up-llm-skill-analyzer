# Step 07. Generate projects

The showcase project uses the extracted résumé skills to demonstrate work from the job description. The learning project builds on that stack and practices gaps taught by the selected courses. The generator uses short course references in its activities. The app replaces each valid reference with the catalog title when the same action names a skill the course teaches. Remaining course-backed gaps get a practical check with an expected result. If no selected course covers a gap, the project uses self-directed practice.

The showcase prompt receives the candidate’s skills and role context filtered for missing technologies. The learning prompt also receives the job description, extracted title and duties, and course coverage. Both prompts ask for a small work sample tied to a duty in the posting. Five phases follow one example from a first working version through a failure case and an interview demo. Each phase gives two actions and an expected result the candidate can check.

The worker checks showcase drafts for identified gaps and checks the named stack and tools called for in the build steps against the résumé. A rejected draft gets one correction attempt, followed by a five-phase work sample if needed.

The two `gpt-6.1-terra` calls run concurrently with reasoning effort set to `none`. A complete match needs only the showcase call. A single failed call in a two-project run leaves an unavailable message, and a run with no successful generation fails. Each call has a 2,000-token completion limit.
