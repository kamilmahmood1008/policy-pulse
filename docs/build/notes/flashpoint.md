# Flashpoint worker notes

Files: flashpoint_client.py (hardened), flashpoint_parse.py, flashpoint_ops.py, mock_panel.py, test_client.py,
tests/test_flashpoint.py, fixtures/flashpoint/{demographics,tool_survey,panel_create_and_run,presentation}.json.

Public API
- flashpoint_ops.get_demographics / run_survey_round / make_deck (signatures per WORKER_SPEC).
- flashpoint_client: call_tool, unwrap(result), timeout_for(tool), SpendCeilingExceeded, expected_cost; `run` removed from PANEL_PRICES (expected_cost raises for it).
- flashpoint_parse.parse_panel_run(raw, candidates=None); find_key helper; norm_tenure/age/income.
- mock_panel.simulate_panel(candidates, n, seed=7, messages_per_respondent=4); records_to_raw(records) (test helper that serializes to the assumed raw shape).

Decisions
- segment_keys is a dict {"tenure","age","income"} per contracts.RespondentRecord (WORKER_SPEC prose uses "dim=value" strings for analysis-level segment names; analysis should build those from the dict).
- Mock sign convention: post is the rating on the position the message argues for; planted effects are added to the latent baseline directly (positive = persuasive).
- Mock responses are wrapped in the real MCP shape so unwrap() works identically; inner result has `_mock: True`.
- Spend ceiling is checked in call_tool after the allow_paid check, before any network.
- Deck: python-pptx could not be installed (pip SSL error in sandbox), so the pptx path is UNTESTED; make_deck falls back to a .md next to out_path and returns status "skipped", path None, plus extra key `fallback_path`. If python-pptx is installed on the user's machine, mock status is "mock".

Unfinished / unverified
- Real-mode survey/panel/presentation paths and the raw panel-run shape are untested; parser is defensive. First real run must inspect cache/panel_*.json and adjust flashpoint_parse.
- tool_survey `brief` is cached keyed on brief text only; run `panel` args include survey_id.
