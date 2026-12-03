# fixer-improve notes

Findings done: 2, 7, 8, 10, 11, 12, 13, 16, 19, 22 (+ retest budget gate).
- improve: local compute_round deleted, uses steps.stats.compute_round(noise_floor=nf). Retest gate `can_retest`:
  planned (research.spend_planned_usdc, else rounds x ROUND_COST) + ROUND_COST + DECK_COST <= approved, research_now only.
  Retest context/objective = build_panel_context(segments_defined + cached demographics, allow_paid=False), plain fallback.
  Lint (redteam.lint_text) on amendments text, message_addendum and x0N pairs (a failing pair is dropped). Recommend only if gain > noise floor.
  Skipped retest returns amendments + recommendation with `tested: False` and text starting "NOT TESTED". Retest RoundResult has spend_planned_usdc.
- analyze/brief: objections carry share_basis "coded_objections"; text says "of coded objections"; confidence note adds "indicative" for rounds n<60.
  brief always appends SYNTH_NOTE; real-LLM alert with `\d+%`/percent is replaced by the deterministic template. Deck is made ONLY for research_now (its $0.25 is in that allocation).
- triage: research_now approved_usdc is all-in (3 rounds + deck, floor ROUND_COST+DECK_COST); _fit_budget counts it via _commit. Budget-driven keep_monitoring gets a "budget replenished" trigger. Fixture: Austin 3.55, Denver keep_monitoring (vote_within_days 14). Demographics $0.05 is not reserved separately (cached for all demo cities).
- agent: run_city wraps each step; on failure saves a partial CityRun with `error` {step,type,message} and RETURNS it (does not raise); paid steps never retried. Adds run["spend_planned_usdc"]. apply_later_events saves state before _watch(refresh). reset_demo() = learn.reset_state() (deletes results/state.json and triage.json; city runs kept) + clears watch cache.
- Heads-up: real remaining budget is currently $3.45 (spend log total $0.55), so the CLI triage downgrades Austin to light research; the 3.95 scenario needs spend 0.05.
