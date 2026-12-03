# Budget-and-notes worker
- `agent.remaining_budget()`: mock = config.MOCK_VIRTUAL_BUDGET (6.00, "virtual demo wallet, no real money"); real = max(0, TOTAL_SPEND_CEILING - fp.total_spend()). `agent.budget_label()` names the wallet; `triage.run_triage(..., wallet=)` puts it in events.
- Triage: when `_fit_budget` cuts anything, summary is regenerated in code ("Budget is the constraint ..."), because canned/Claude text predates the cut. Real mode 2.35 -> Austin light_research 1.60, Denver monitoring, remaining 0.75 (test_real_mode_budget_honest_downgrade).
- Fixtures/prompts updated: Austin 5.05, Denver keep_monitoring (vote_within_days 14), allocated 5.05 / remaining 0.95.
- Honesty: analyze.CONFIDENCE_NOTE, recruit caveats, brief.DECK_LIMITS state the probe-learned limits (independence, tenure, fixed order/position effects, uncalibrated, noise floor, no real validation).
- UI: sidebar virtual wallet / real remaining; paid banner shows cap, round cost 1.60, real remaining; amber warning when remaining < approved.
- Mock agent.py run: planned $4.80 (3 rounds); deck status is "skipped" without python-pptx, so DECK_COST is not counted (5.05 when a deck is made).
- Gates in research/improve already use config constants (unchanged).
