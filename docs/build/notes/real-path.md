# real-path worker notes

Files: flashpoint_client.py, flashpoint_parse.py, flashpoint_ops.py, mock_panel.py, steps/survey.py, prompts/survey_design.md, tests/test_flashpoint.py, tests/test_survey_real_shape.py.

## Public changes
- `steps.survey.build_brief(item, candidates, segments, messages_per_respondent=0, purpose="screen", seed=7)`: LINEAR brief; arg ignored. `fixed_order(candidates, seed=7)` = c00 then seeded shuffle. Contains one `HARD CONSTRAINTS` negative line (no randomization/display logic/variables/quotas/terminating screeners); demographics options explicit (1=renter 2=owner; 1=18-34 2=35-54 3=55+; 1=<75k 2=75-150k 3=150k+).
- `flashpoint_parse.parse_fetched_responses(result, candidates=None, warnings=None)`; `extract_json_objects`; `OPTION_ORDER`, `OPTION_ORDER_VERIFIED=False`. Real answers come ONLY from the fetch; `parse_panel_run` is for the mock round trip.
- `flashpoint_ops._run_survey_round_real`: build -> panel -> fetch -> parse; ceiling precheck (skipped if build cached); `EmptyRoundError(spend_usdc, survey_id, panel_id)` on zero records or control-only with more candidates sent; result also has `run_id`, `warnings`. `fetch_brief()` is byte-identical to the probe's, so the probe's cached fetch is reused. panel_id/run_id come from `run_result.result` (what the probe used), not the top-level panel_id.
- `flashpoint_client`: spend log entries now `{id,status,...}` (pending|confirmed|failed, append-only status updates); `total_spend()` counts pending+confirmed; legacy lines count as confirmed. `log_spend` returns id; `mark_spend`, `spend_entries`, `tool_error`, `verify_signed_payload`. `build_payment_headers` now returns `(headers, info)`. Pending entry is written before the paid retry. isError/failed status -> marked failed, not cached. HTTP error after paying stays pending (settlement unknown, counted).
- `mock_panel.simulate_panel`: everyone answers every candidate in fixed order; `messages_per_respondent` ignored. Labeled mock-only drift `POSITION_DRIFT=0.015`/slot, `NOISE_PER_SLOT=0.008`.

## Decisions / caveats
- Signed-payload check decodes the x402 `PaymentPayload` (v1 `network`/`payload.authorization`, v2 `accepted`): amount from the signed EIP-3009 `value` <= max_cost, network in {base, eip155:8453}. payTo is logged, not pinned. Asset is returned but not asserted (not present in v1 payload).
- Demographic option order is NOT verifiable from the cached build text; a warning event is emitted every real round.
- Other workers still call `run_survey_round(..., messages_per_respondent=...)`: harmless. Their fakes (tests/test_analyze_improve.py) still sample subsets: their business.
- A mock record now has all candidates in `exposures` (research/analysis code that assumed "4+control" should not depend on it).
