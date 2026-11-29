# Step 06 — Select courses

Both recommendations use the same shortlist from step 05. The first course must teach the most distinct missing skills. A single leader wins automatically. For a tie, GPT gets only the missing skills and the tied courses' descriptions and verified mappings. It chooses which lessons teach those skills most directly.

For the second recommendation GPT also receives the job title, duties, job description and required skill flags. It ranks courses by how closely their lessons apply to that work. When the first winner is already known, it is excluded from the job decision. When the first choice is tied, the two requests run concurrently and the job decision can supply a runner-up. The server validates each choice and supporting excerpt. It skips the first course when resolving the second choice.

Each failed or invalid model decision falls back independently. The first fallback uses the shortlist order among equally broad courses. The second favors shared job topics, then transferable training and additional missing skills. A report includes two different catalog courses whenever at least two eligible courses exist. With one eligible course it includes just that course. With zero it includes none. The reasons and skills taught are saved with the recommendations and passed to the report and project generator.
