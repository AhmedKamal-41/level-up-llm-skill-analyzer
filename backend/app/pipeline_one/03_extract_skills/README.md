# Step 03 — Extract skills

Both pipelines recognize specific technologies and practices from affirmative text. A candidate’s past work and a job’s requirements are assessed separately. Generic role and paradigm terms such as OOP remain context for recommendations.

For interactive analyses, `SKILL_EVIDENCE_ENABLED` enables a supplemental extraction call. It sends selected technical excerpts from each side to the model. Each proposed skill must appear in its cited excerpt and pass the context checks. Unknown names also need evidence such as a distinctive product spelling or wording that shows how a tool was used. A matching name in the other document counts when that document independently supports its use.

Unrecognized names stay local to this report and can affect the gap list. Only taxonomy mappings can establish which skills a catalog course covers. If the model is unavailable, the analysis continues with the deterministic result.

The sorted resume_skill_ids and jd_skill_ids feed gap scoring in step 04. skill_evidence_status distinguishes disabled, skipped, successful, and failed supplemental calls. The read-only evaluation can compare both paths with python -m app.skill_evaluation against the packaged fictional inputs.
