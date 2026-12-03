# REVIEW_FIXES: findings from the independent review, with the orchestrator's decisions

Read `WORKER_SPEC.md` rules first (they still apply: no network, no paid calls, no .env, own only your files, no questions, notes in `notes/<name>.md`, final report < 200 words). Re-run ALL `tests/test_*.py` before you finish; they must pass.

## Decisions (already made, do not revisit)
- `config.py` now has `ROUND_COST = 1.10`, `DECK_COST = 0.25`, `PER_CITY_CAP = 3.55` (screen round + refine round + amendment retest + deck). `LIGHT_RESEARCH_BUDGET = 1.10`. Total ceiling stays 4.00; with ~$3.95 remaining, triage should fund Austin fully (3.55) and keep Denver on monitoring (budget can't cover both). This is deliberate: the portfolio story is "scarce budget concentrated where it matters".
- **Planned spend:** mock mode spends $0, but budget logic must behave as in real mode. Track `spend_planned_usdc` = number of survey rounds run x `config.ROUND_COST` (plus `DECK_COST` for the deck). ResearchResult gets `spend_planned_usdc` (additionally to the real `spend_usdc`); ImproveResult retest RoundResult gets `spend_planned_usdc` too. All budget gates (refine allowed? retest allowed? round allowed?) use planned spend vs `allocation.approved_usdc`, never the real $0 mock spend.
- Order of budget priority for a research_now city: screen round, then refine only if `planned + ROUND_COST (refine) + ROUND_COST (retest reserve) + DECK_COST <= approved`; the amendment retest runs if `planned + ROUND_COST + DECK_COST <= approved`.
- Share labeling: objection `share` stays a field but means "share of coded objections"; add `share_basis: "coded_objections"` to every objection dict and say "share of objections" (not "% of respondents") in all text.

## Findings (numbers are the reviewer's)
1. [research.py / ops] A panel that parses to zero records must stop all further paid calls: after each round, if `len(records)==0` (or n==0) raise/stop cleanly BEFORE refine or anything else; return the partial ResearchResult with a clear warning event. Refine must not run when `promote` has no candidate with positive lift above the noise floor (research.py ~36-38 falls back to `ranked[:k]`: remove that fallback for paid rounds).
2. [improve] Retest unreachable under the old cap: fixed by the decisions above.
3. [app.py] When retest skipped, still render `imp["amendments"]` and `imp["recommendation"]` labeled "NOT TESTED: Claude's expectation".
4. [client] Spend is logged only after full success; a settled payment can go unlogged. Write a pending/unconfirmed spend entry right after sending the payment header (count pending as spent, conservative), then mark confirmed/failed.
5. [client] Tool-level errors (`isError`, failed status) must not be cached or logged as confirmed spend.
6. [ops + research] Pre-check `total_spend()+ROUND_COST <= TOTAL_SPEND_CEILING` before the FIRST paid call of a round (skip if the survey is already cached). `run_research` must refuse round 1 when `approved_usdc < ROUND_COST`.
7. [llm.py/agent] LLM results are now cached in real mode (done). `agent.run_city` must wrap each step so a failure after paid calls saves the partial CityRun with an `error` field instead of losing everything.
8. [agent.py] `apply_later_events` reads stale state: save state before calling `_watch`. Add `agent.reset_demo()` that clears `results/state.json` (later events) and the triage cache so a fresh demo starts clean; UI button calls it.
9. [redteam] Gate fails open: when `llm_mock()` is false a missing verdict = held/refused, `revise` without `revised_text` = reject, `revised_text` must be re-linted (`lint_text`).
10. [generate/improve] Lint (`redteam.lint_text`) every tested text: the paraphrase anchor p01, amendments, the `message_addendum`, and paired x0N messages.
11. [improve] Recommend only if the amendment/pair beats the message alone by MORE than the noise floor (`gain > nf`).
12. [improve] Delete the duplicate local `compute_round`; use `steps.stats.compute_round` (it takes `noise_floor`).
13. [improve] Retest must use the same panel `context`/`objective` as round 1 (`steps.segments.build_panel_context` with cached demographics), not just "city: title".
14. [parse] Parser may drop the whole panel (word-scale answers like "Strongly support"; answers keyed Q1.. instead of our labels). Add a word-to-number map for 1-5 support/credibility answers and a fallback mapping from question order/text to our labels via the brief. (Waits on the real probe result: Flashpoint worker.)
15. [client] Check the payment actually signed (decoded payload) against max_cost, Base network and the USDC asset; pin `payTo` once seen in a successful probe (log it, do not hardcode a guess).
16. [stats/analyze/app] Share labeling: see decision above.
17. [stats] Noise floor = max(pair gap, 0.05, 2 x standard error of the control-relative lift for the paraphrase-parent comparison); light runs (n<60) labeled "indicative" in confidence notes.
18. [segments] In mock demographics (`_mock` or the Austin fixture reused for another city) set segment `source` to "MOCK fixture (Austin data)" and flag it, never "census".
19. [brief] Always append `SYNTH_NOTE` in code (any mode); in real LLM mode reject/repair alert text that contains absolute support percentages (`\d+%`).
20. [app] Paid-mode UI: if not mock, show a red "LIVE PAID MODE" banner with estimated cost and a required confirm checkbox before "Run research agent" works; pass `triage` to `run_city` only if it came from `learn.load_triage()`/`run_triage`, never the sample fixture.
21. [app] Live spend meter double counts: sum only `flashpoint_ops` spend events (`data.tool` present).
22. [triage/research] Budget accounting must include overhead: demographics $0.05 if uncached, deck $0.25 for research_now. `_fit_budget` reserves `DECK_COST` per research_now city. Triage fixtures/prompts updated to the new caps (Austin 3.55, Denver keep_monitoring with a valid trigger such as `vote_within_days <= 14` plus a "budget replenished" note in text).
23. [app] Badges computed before the Run tab executes go stale: recompute after a run; show the MOCK/CANNED badge in the Results header; show deck status next to the download button.
24. [ops] Validate `download_url`: https and a flashpoint.ai host only. [research] `CITY_ZIP.get(city, "")`: if the city has no zip, skip demographics (no paid call with an empty location).
25. [app] Use `config.TOTAL_SPEND_CEILING`, not a hard-coded 4.00.
