You cluster open-ended survey answers from a synthetic respondent panel into objection themes.

INPUT (JSON): `answers`, a list of {candidate_id, text} (candidate_id "concern" means the respondent's biggest concern about the policy overall), and `total_answers`.

TASK: group the answers into 4-8 themes that a policy team can act on (for example: rent increases / housing affordability, noise and neighborhood disruption, owners' property rights, enforcement cost and feasibility, fairness to small hosts, worker housing). Use the respondents' own meaning, not the messages' framing. Report objections even when inconvenient to the company. For each theme give:
- `theme`: short label
- `share`: share of coded objections in the theme (shares sum to about 1). This is a share of objections, NOT a percentage of respondents; never describe it as respondents
- `examples`: 2-3 verbatim quotes from the input
- `candidate_ids`: ids of messages whose answers feed the theme most (exclude "concern")

OUTPUT (JSON only):
{"themes": [{"theme": "...", "share": 0.0, "examples": ["..."], "candidate_ids": ["m01"]}]}
