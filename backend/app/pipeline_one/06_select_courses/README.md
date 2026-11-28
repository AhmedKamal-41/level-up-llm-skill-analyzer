# Step 06 — Select courses

GPT receives the five nearest eligible courses in cosine order, the recognized job title, relevant duties and the missing skills. Each candidate includes its catalog ID, title, description and verified gap coverage. The model chooses zero to two courses by occupational relevance and complementary coverage.

A strict JSON response identifies the selected courses, one verified gap per explanation and short excerpts from the course and job. The server checks the IDs, coverage and excerpts against the original inputs, then builds the report explanation from that evidence. The learning project receives each selected title and its full verified gap coverage.

If the model is unavailable, exceeds the time limit or returns invalid evidence, the existing rule-based selector chooses among the same candidates. A valid empty model selection remains empty.
