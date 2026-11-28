# Step 05 — Retrieve courses

A search embeds the missing skill names together with the job title and work described in the posting. When the posting supplies no useful role context, the query uses the skill names. A report with no gaps skips the embedding call.

PostgreSQL computes cosine distance for every course with an embedding and a verified mapping to at least one missing skill. It returns the five closest IDs, or fewer if the catalog has fewer eligible courses. Equal distances are ordered by course ID. Step 06 reads the shortlisted courses and chooses up to two for the report.
