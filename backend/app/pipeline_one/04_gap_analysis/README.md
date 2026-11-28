# Step 04 — Gap analysis

The gap is the set of JD skills absent from the résumé. Missing skills are ordered by taxonomy priority and then ID.

When the job description explicitly assigns every detected skill a priority, the report groups matches and gaps into required and preferred skills. The overall percentage uses the mean of bucket coverage weighted two parts required to one part preferred. Empty buckets are excluded. A skill present in both belongs to the required group.

An unclassified job description uses the percentage of all detected JD skills the résumé covers. The pipeline retains the rounded integer fit for list views. New grouped reports also expose the exact breakdown rounded to one decimal. Empty résumé or JD skill sets fail analysis with a user-facing message.
