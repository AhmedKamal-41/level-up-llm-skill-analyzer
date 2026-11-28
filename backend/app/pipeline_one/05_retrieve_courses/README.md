# Step 05 — Retrieve courses

The search embeds the missing skills along with the role title and work described in the posting. It drops compensation, employer background and other administrative sections. If the posting supplies no useful role context, the query uses the skill names.

The top candidates must have a vector and at least one verified mapping to a missing skill. The query first takes approximate nearest neighbors using the pgvector cosine index. If too few of those teach a gap, it also searches the exact eligible embeddings so a rare skill can still produce a course. Up to 128 eligible results pass to step 06 for role-aware reranking. A focused troubleshooting course can therefore outrank dozens of general courses teaching the same language. The pipeline makes one query embedding.
