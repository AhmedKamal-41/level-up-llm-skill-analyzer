# Step 05 — Retrieve courses

The query is one embedding of the distinct catalog-backed missing skills. Each candidate course has an embedding of its mapped skills built with the same formatter and model. A report with no catalog-backed gaps skips the embedding call.

PostgreSQL counts the distinct missing skills each eligible course teaches, sorts by that count descending, and uses exact cosine distance to order courses with the same count. Course ID breaks any remaining ties. The first five distinct course IDs go to selection. Fewer are returned when fewer eligible courses have a verified gap and a usable skill vector. Changing the job description while keeping the same gaps yields the same shortlist.
