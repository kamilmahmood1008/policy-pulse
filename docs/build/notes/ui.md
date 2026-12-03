# UI worker notes

Files: app.py, fixtures/sample_city_run.json, fixtures/sample_triage.json, tests/test_ui.py (run: `.venv/bin/python tests/test_ui.py`).
No ui_components.py (single file kept simple).

- `import agent` in try/except. `PP_NO_AGENT=1` forces fixture mode (tests use it).
- Agent API used: list_feed, run_triage(emit), run_city(item_id, emit, triage=), load_city_run, load_portfolio, apply_later_events (reads `fired[].item_id/trigger_text`, `watch.items`), total_spend. Triage on load is read via `steps.learn.load_triage()`, else fixture.
- Any agent failure falls back to fixtures/saved results with a visible notice ("using sample fixture").
- Spend events: UI reads `data.cost` or `data.spend_usdc` to update the running metric; otherwise shows the final run spend.
- Approve button writes results/validation_approved_<item>.json (intent only).
- Deck button disabled unless brief.deck_path exists on disk.
- Fixture is generated for Austin only; other cities show "No results".
- Seen: with the real agent present, "Run research agent" raised FileNotFoundError (steps not finished at test time); the UI caught it and showed the saved/fixture result.
- Fixture lifts are hand-built mock numbers (relative, 1-5 scale).
