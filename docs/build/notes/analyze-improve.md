# analyze / improve / recruit notes

Files: steps/analyze.py, steps/improve.py, steps/recruit.py, prompts/{analyze,improve,recruit}.md,
fixtures/llm/{analyze,improve,recruit}.json, tests/test_analyze_improve.py, tests/fixtures_research_result.py.

Signatures: run_analysis(research, emit) / run_improve(item, research, analysis, allocation, emit) /
make_plan(research, analysis, emit, *, write_preds=True).

Assumptions / requests to other workers
- Baseline support is read from `rounds[i]["anchors"]["baseline_support"] = {"overall": float, "by_segment": {seg: float}}`
  (not in contracts.py). If absent, analysis reports baseline None and persuadable ignores the baseline test.
- Lift positive = moves respondents toward the message's position (company-favorable). Records need
  segment_keys like {"tenure": "renter"}; segment strings become "dim=value".
- Frame/ingredient effects use round 1 only (balanced design); finalists use each candidate's latest-round result;
  a refined candidate replaces its parent.
- Finalist score = overall + min(worst_segment_lift, 0.5*overall); needs above noise floor and lift > 0.
- Improve: retest runs only if outcome == research_now and research.spend_usdc + config.LIGHT_RESEARCH_BUDGET <= approved_usdc.
  Pair candidates are ids x01/x02 (finalist text + amendment addendum, ask=amend). Test hook: improve._run_round.
  Objections in the retest are crude (most common exact open-ended answers). ImproveResult adds extra keys
  `refused_amendments`, `llm_mock`; amendment candidates carry policy_change, message_addendum, expected_tradeoff.
- Recruit: cost = 2.45 * 40 = $98 extrapolated from the docs datapoint (flagged as needing a real quote; likely exceeds wallet).
  predictions file is written with open("x"); a file made under LLM_MOCK is archived (renamed) when a real-LLM run
  pre-registers. NOTE: running the mock pipeline on austin-str-cap writes results/predictions_austin-str-cap.json (mock-labelled, llm_mock true).
- Analysis result adds `llm_mock`.
Unfinished: none known.
