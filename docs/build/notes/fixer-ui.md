# fixer-ui notes
Files: app.py, fixtures/sample_city_run.json, fixtures/sample_triage.json, tests/test_ui.py.
- #3: amendments + recommendation shown when retest skipped, labeled "NOT TESTED" / "NOT TESTED: Claude's expectation".
- #16: objections show "share of objections" honoring `share_basis` (default coded_objections).
- #20: MOCK_MODE=0 -> red LIVE PAID MODE banner (Run tab, Watch tab, sidebar), estimated cost = approved budget (else PER_CITY_CAP), confirm checkbox `confirm_paid`; Run button disabled until ticked. `triage` is passed to run_city only if `triage_source == "agent"` (learn.load_triage or run_triage).
- #21: live spend meter sums only events with `data.tool`. #23: sidebar rendered last (badges/spend fresh), badges in Results/Brief, deck status near download. #25: CEILING from config.
- Reset demo button (sidebar) calls agent.reset_demo via getattr; falls back to clearing the session only.
- Planned spend shown beside real spend in mock mode (sidebar caption, run metric delta).
- Red-team refused list (research.refused + improve.refused_amendments) now sits above the charts as a red box.
- Fixtures: share_basis, spend_planned_usdc (3.55), real spend 0.0, Austin 3.55, Denver keep_monitoring (vote_within_days 14).
- Tests: `PP_REAL_AGENT_TEST=1 .venv/bin/python tests/test_ui.py` also runs the real-agent mock click-through (writes results/).
