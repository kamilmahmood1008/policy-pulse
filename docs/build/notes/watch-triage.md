# watch-triage worker notes
Files: steps/watch.py, steps/triage.py, prompts/watch_digest.md, prompts/triage.md, fixtures/llm/{watch_digest,triage}.json, tests/test_watch_triage.py.

API
- `run_watch(emit, apply_later_events=False, feed_path=None, profile_path=None) -> WatchResult`
- `evaluate_trigger(condition, item) -> bool`; `check_triggers(allocations, items) -> list[{item_id, trigger_text, condition}]`
- `run_triage(watch, remaining_budget, emit, profile_path=None) -> TriageResult`; `_heuristic_triage(items, profile, budget)`

Decisions
- Extra FeedItem fields added by Watch: `digest_headline`, `threat_level` (UI may use them).
- watch_digest fixture is keyed by item id; `<id>:later` keys are used for items updated by later_events.
- `triggers_fired` from run_watch(apply_later_events=True) = the `fires` of each later event (plus `event_id`); `check_triggers` is the allocation-aware check (keep_monitoring only).
- draft_text_published = "draft" in proposal.status. Denver (status "Committee hearing scheduled") does not match it, per spec.
- Code enforces: outcome/amount consistency, cap, budget fit (downgrade lowest-ranked: research_now -> light if it fits, else keep_monitoring with default trigger), valid triggers (invalid replaced by a default), scores clamped 1-5. Items Claude omits get heuristic allocations, ranked last. LLM order is kept as the ranking.
- Triage emits `decision` events ("Claude decided <city>: ... because ...") per city, `warning` on fallback/budget downgrades, and a `result` summary.
- Bar Harbor "brief alert" is in justification text only (no contract field); Brief/agent may surface it.
- Mock fixtures give Austin 2.50, Denver 1.10 = 3.60 (fits the 3.95 remaining of the 4.00 ceiling).
