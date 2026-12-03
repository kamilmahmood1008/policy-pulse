# UI redesign notes

Files: app.py (rewritten, one page, no tabs), ui_components.py (pure helpers: answer_view, chart_rows, all_tested_rows, step_state, pts, seg_label), tests/test_ui.py (rewritten). Fixtures unchanged.

- `answer_view(run, segment="all")` -> recommended message, best amendment + status (better / not_clearly_better / not_tested), trade-off sentence computed from comparison rows (owners/renters deltas vs the message in the same retest round), chart rows for every segment.
- Chart uses screen/refine-round lifts for messages and retest lifts for amendments (the recommended message's lift is +0.70 in the refine round, 0.58 in the retest; the trade-off compares within the retest).
- Amendment choice: recommended_amendment_id, else highest overall lift in comparison rows. Heads-up for agent owners: in results/austin-str-cap.json recommendation.text names a01 but its tradeoff numbers (-0.29 renters, +0.57 owners) match a02 (the best-lift amendment); the UI shows a02 with numbers computed from rows.
- Paid-mode banner, estimate, low-budget warning and `confirm_paid` checkbox are unchanged in wording and only render when MOCK_MODE=0; Run is disabled until ticked. Auto-triage on first load only in mock mode.
- Run streams inside the page, then `st.rerun()` so the answer appears without clicking. Nested expanders are not allowed, so "Show agent log" lives in the agent card, not inside an expander.
- Tests: `PP_NO_AGENT=1` fixture mode and real saved outputs (read-only). `run_city` only with PP_REAL_AGENT_TEST=1.
