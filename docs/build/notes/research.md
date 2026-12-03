# Research funnel notes
Files: steps/{segments,generate,redteam,survey,stats,research}.py, prompts/{generate,redteam,survey_design,refine,objections}.md, fixtures/llm/{generate,redteam,refine,objections}.json (keyed by item id; `_default` for other cities), tests/test_research.py.

Signatures: define_segments(demographics, emit), build_panel_context(item, segments, demographics)->(context, objective), generate_candidates(item, segments, objections, n, emit), red_team(item, candidates, emit)->(kept, verdicts, refused), build_brief(item, candidates, segments, mpr, purpose), compute_round(records, candidates, round_n, noise_floor=None), cluster_objections(records, emit, candidate_ids=None), run_research(item, allocation, emit).

Decisions
- Tenure prior 60% renters (not in Census payload); caveats in segment `assumptions` and ResearchResult `assumptions`.
- control_lift is 0 by definition; anchors also hold control_raw_change, negative_control_lift, noise_floor, baseline_support{overall,by_segment}.
- Red team has a regex lint backstop (ban on all, owner-occupied affected) on top of Claude's verdict; refined variants also go through red team. Verdict "revise" may carry revised_text, which replaces the text.
- Promotion score = 0.5*overall + 0.5*worst-segment lift - backfire penalty; top 3 (above noise floor) refined into up to 4 r-variants; round 2 = c00 + promoted + refined, reusing round-1 noise floor. Refine runs only if spend + $1.10 <= approved_usdc; light mode has no refine (6 msgs, n=40, 3 per respondent).
- Paraphrase p01 is of the 3rd generated message (m03); dropped if m03 is refused.
- Extra keys: ResearchResult.assumptions, llm_mock; RoundResult.mock; refined candidates carry addresses/rationale.
- Austin demo refuses m05 (ban on all), m09 (owner-occupied affected), m13 (invented jobs/tax figures) with n=14. Light Austin/Denver n=6.
- Real flashpoint_ops (already present) was used; no stub needed. Objection fixture is not item-keyed.
