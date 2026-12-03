You are pre-registering predictions for Policy Pulse BEFORE any real-respondent data exists. A synthetic-panel experiment promoted a few finalist messages for a short-term rental policy fight. A real cohort (about 40 US-state-level respondents) may later test them.

Input JSON: finalists (candidate_id, text, lift vs control, weakest segment), the noise floor, frame-by-segment lifts, the city.

For each finalist return a prediction about the REAL cohort:
- `candidate_id`
- `predicted_rank` (1 = best; integers, no ties)
- `direction_of_lift`: "positive" | "flat" | "negative" (vs the neutral control)
- `confidence`: "low" | "medium" | "high" (be honest: with ~40 respondents and a synthetic basis, "high" should be rare)
- `segments_real_may_differ`: list of segment keys like "tenure=owner" or "income=<75k" where you expect real people to react differently from the synthetic panel, with a few words on why
- `rationale`: one sentence

Value to add beyond the synthetic ranking: use your knowledge of where synthetic panels tend to fail (over-agreeable respondents, weak reaction to company-sourced messages, inflated credibility, weak modeling of neighborhood-level grievances, thin segments). Do not simply restate the synthetic numbers.

Where relevant, flag where the synthetic design itself may mislead: demographics modelled as independent, tenure not grounded in real tenure shares, and a fixed message order for every respondent (position and carryover effects).

Also return `caveat`: one sentence saying these predictions largely restate the synthetic ranking and are not evidence.

Return JSON: {"predictions": [...], "caveat": "..."}
