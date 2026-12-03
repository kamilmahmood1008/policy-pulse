# Policy Pulse: Design Decisions

> Running record from the Dec 1–2 build. Since then, Live mode (real Legistar and news sweeps), the real-people approval card and outreach were built; where this file says "mock feed only" or "planned", [README.md](README.md) describes the current system.

Running record of big-picture design decisions. CLAUDE.md holds the stack, budget and security rules; this file holds the *why* and the agent's shape. Last updated 2026-12-02 (v2: risk map, alerts, constituencies, entry points; see section 9).

Status key: **DECIDED**, **OPEN**, **UNVERIFIED** (an assumption to check against Flashpoint docs).

---

## 1. What the agent is

An always-on research agent for corporate policy teams. It watches local legislation, decides what is worth spending research money on, runs an opinion and messaging experiment on a synthetic panel, tests compromise amendments, and briefs the team before the vote.

**Core pitch (DECIDED):** an agent that spends a research budget like a good analyst. Broad and cheap first, expensive validation only where it matters, with its reasoning visible.

**Demo center (DECIDED):** Claude considers many policy and messaging responses and shows how support is likely to change under each, by segment. The main view is a before/after comparison (baseline, each frame, each amendment, by segment) plus a recommendation that states the trade-off, e.g. "+8 renters, -3 owners". Focus on the agent now; demo details come later.

**Visible decisions (DECIDED):** the live feed shows one-line "Claude decided X because Y" for: (a) frame selection, (b) budget, (c) which objection to target with amendments. Triage and the funnel's promotion step are decisions too.

---

## 2. Watch

**Three sources with different jobs (DECIDED):**

| Source | Role |
|---|---|
| City council agendas / bill text | **Trigger.** Only an actual proposal starts a run. Gives wording, vote date, sponsor. |
| News | Corroboration and context: attention, framing, who is for/against. |
| Social media | Early-warning and mood: is the public mobilizing, which arguments circulate. |

- Social sentiment is **not** treated as public opinion. It informs urgency and uncertainty in triage. The panel measures opinion. The brief may contrast the two (online chatter vs. panel result).
- **Mock feed, no real scrapers (DECIDED).** `mock_feed.json` is fake, hand-written data in the shape real connectors would return. The README and UI must say it is mocked and name the intended real sources. The cities and proposals are fictional scenarios inspired by real debates.
- Each feed item: `proposal` (city, title, summary, vote_date, status) plus `signals` (agenda, news, social), each with a short summary and an intensity/direction.
- Watch step has Claude read the signals and write a short "what's happening" digest per proposal before triage.
- Add `company_profile.json` (listings and revenue per city) so impact scoring is grounded (DECIDED). Austin ~2,400 listings, Bar Harbor ~35, etc.

**Feed contents (DECIDED):**

| # | City | Proposal | Expected I/U/? | Expected outcome |
|---|---|---|---|---|
| 1 | Austin, TX | 90-night annual cap on non-owner-occupied rentals, vote in 6 days | 5/5/4 | Research now ($5.05 all-in) |
| 2 | Denver, CO | Stricter licensing + fee hike, hearing in ~5 weeks | 3/2/3 | Light research or keep monitoring |
| 3 | Bar Harbor, ME (pop ~5,500) | Select board vote in 3 days on moratorium on new STR registrations; ~35 listings | 2/5/2 | Keep monitoring (+ brief alert to local lead, no research spend) |
| 4 | Asheville, NC | Council member floats a "study"; no text, no date | 1/1/5 | Keep monitoring |

Bar Harbor also gives a second reason not to spend: a panel grounded in a town of ~5,500 is a thin basis, and a full run costs the same as Austin's while protecting far fewer listings.

**OPEN:** whether the demo opens with a new item arriving live ("always-on") or with Austin already flagged.

---

## 3. Triage

**Scores (DECIDED, per CLAUDE.md):** Claude rates each proposal 1-5 on:
- **Impact:** how much it hurts the business (grounded in `company_profile.json` and proposal severity).
- **Urgency:** how soon the decision is.
- **Uncertainty:** how unclear the outcome and public opinion are. High uncertainty means research is *more* valuable.

Claude must cite evidence for each score.

**Outcomes (DECIDED):** three states, not "decline":
- **Research now:** full run, $5.05 all-in (3 survey rounds at $1.60 + $0.25 deck; see config.PER_CITY_CAP).
- **Light research:** partial run, ~$0.50-1.00.
- **Keep monitoring:** no spend. Every keep-monitoring decision includes a **re-check trigger**, a condition that would change the call (e.g. "re-evaluate when draft text or a vote date appears").

Claude chooses the dollar amount itself, within a per-city cap, with a short justification. It is a judgment, not a formula (DECIDED).

**Triage design (DECIDED 2026-12-02):**
- **Portfolio allocation.** Claude sees the whole feed, `company_profile.json` and the remaining budget at once, ranks the proposals and allocates. Funding one city visibly changes what is left for others.
- **Name the decision at stake.** For each proposal Claude states what the policy lead could do with the answer (oppose, push an amendment, mobilize hosts, prepare a statement). If research cannot change the decision, it is not worth the money. Weigh this above the raw scores.
- **Per-item output:** three scores with cited evidence, the decision at stake, outcome (research now / light research / keep monitoring), approved USDC within the per-city cap plus a short justification, a feasibility check (can research finish before the vote?), and for keep-monitoring a re-check trigger.
- **Light research** = demographics + one small survey round (~6 messages, smaller panel, $1.60 after the real probe). **Full research** = the whole funnel with refine rounds and amendments ($5.05 after the real probe showed a round costs $1.60).
- **Machine-checkable re-check triggers.** Each trigger is written in plain language AND as a structured condition from a small fixed set: `vote_date_set`, `vote_within_days <= N`, `draft_text_published`, `social_volume_multiple >= X`, `news_count >= N`. Watch evaluates them on new feed items, so a trigger can visibly fire.
- **Caps:** per-city cap $5.05 for a full run (config.PER_CITY_CAP), plus a total real-spend ceiling (config.TOTAL_SPEND_CEILING, $15.00 since 2026-12-02). Values are defaults; set in one config place.

---

## 4. Research: the messaging funnel (the ambitious core)

**Goal (DECIDED):** the agent tests many messaging options and amendments cheaply, then forwards the promising ones toward real validation.

| Stage | What happens |
|---|---|
| 1. Generate | Claude drafts ~12-20 candidate messages and compromise amendments from the proposal text, objections and demographics. A **truthfulness gate** drops any frame that misstates the policy; the UI shows what was refused and why. |
| 2. Screen (synthetic) | Survivors run on the synthetic panel. Claude scores support lift by segment. |
| 3. Refine | Claude reads why top variants worked or failed (open-ended answers), writes improved variants, re-tests. 1-2 rounds. |
| 4. Validate (real) | Top 2-3 plus control go to a real cohort via `panel` `recruit`. |
| 5. Compare | Claude reports where synthetic and real agreed or diverged, then recommends. |

- Promotion is based on **segment results**, not only the overall average. A message can win overall and lose a segment that matters.
- The agent decides how many variants graduate and what validation costs.
- Report relative comparisons (A beats B) over exact percentages. Label everything synthetic.
- Baseline survey design: control (neutral) + frames (economic, housing, local control), baseline support 1-5, open-ended "biggest concern", demographics.

### Funnel quality design (DECIDED 2026-12-02)

Goal: make the agent likely to produce genuinely good messages and a survey whose differences can be trusted. None of this raises Flashpoint cost; it changes what goes into the same survey + panel round and adds cheap Claude calls.

1. **Generate across dimensions, not free-form.** Build candidates from a small grid: **frame** (economic, housing, local control, neighborhood character...) x **messenger** (local host, longtime resident, city economist, the company) x **evidence** (concrete number, personal story, comparison to another city) x **ask** (reject, amend, study first). Keep ~12-16 candidates total (a sampled subset of the grid, not the full product). The agent can then report which *ingredients* drive support ("a local-host messenger beats the company in every frame"), and refinement recombines winning ingredients.
2. **Red-team before spending (free, Claude only).** Claude plays a skeptical renter, an annoyed neighbor, a council staffer and a reporter and critiques each candidate. It also fact-checks each against the proposal text and `company_profile.json`. Weak, misleading or backfire-prone candidates never reach the paid stage. The truthfulness gate lives here; its refusals are surfaced in the UI.
3. **Survey built for trustworthy differences.**
   - Within-respondent change: baseline support first, then support after each message shown.
   - Each respondent sees only 3-4 messages (rotated, order randomized, balanced across respondents), not all 16. Still one survey, one run.
   - Anchors in every survey: a neutral control, a deliberately weak message (negative control), and a **paraphrase of one message** to estimate the noise floor. The agent reports only differences that exceed the noise floor.
   - Measure more than support: credibility, backfire (who got *less* supportive), and an open-ended "what bothered you about this message?".
4. **Refine from respondents' own words.** Cluster open-ended objections to each top message; rewrite to address them directly (e.g. "renters said the economic frame ignores rent increases, so lead with housing impact"), then re-test.
5. **Promote robust winners.** Choose finalists by worst-performing segment as well as the average. Recommendations state trade-offs (e.g. "+8 renters, -3 owners").

Skipped for now: a large message grid; real-cohort calibration (stays a plan).

**Stage 4 is a recruitment *plan*, not a run (DECIDED).** A real cohort is unlikely to finish in time, and cost and turnaround are unknown. Claude produces: the finalists, the cohort spec (e.g. Austin renters/owners, size), estimated cost, and its predictions. Then it **waits for human approval**. Stated plainly in the product and demo: real validation is the next step and was not run for the hackathon.

**Pre-registered predictions (OPEN, lean optional).** Before any real data, Claude writes a timestamped, immutable file with predicted rank, direction of lift and confidence per finalist, plus segments where it expects real to differ from synthetic. Caveat: mostly restates the synthetic ranking; the added value is Claude's judgment about where synthetic panels are likely wrong. If no real cohort runs, it is weak. Keep only if cheap to build; otherwise cut and keep just the recruitment plan.

### What the Flashpoint docs say (read 2026-12-02; secondhand via a doc-reading subagent, so confirm with real calls)

**Consequences for the funnel (DECIDED):**
- **Many messages per survey, not one survey per message.** Panel `run` is "Not supported on the direct path" (the llms.txt price table still lists it at 0.10; the docs conflict). Each `create_and_run` ($0.60) builds fresh personas. So testing 16 variants as 16 runs would cost ~$10 and is out. Instead, put all candidate messages in ONE survey (each respondent rates every message, order randomized) and run it once per funnel round. One round is about $1.10 (survey $0.50 + run $0.60). Watch for order and carryover effects; mitigate with randomized order and by reporting relative rankings only.
- Re-running a saved panel on new surveys works only through `chat` (~$0.01 per call, "Have my panel take this new survey"). CLAUDE.md says avoid `chat`; revisit this only if fresh personas per round prove to be a problem (it also adds panel-to-panel noise between rounds).
- **Panel size:** 1-200 personas; docs suggest 20-50 for fast iteration. Use enough to read segments (probably 100+), cost is per call not per persona (UNVERIFIED).
- **Grounding:** pass `demographics` output as the panel's `context`. Personas have demographics, psychographics, behaviors and survey traits (engaged/skeptical/rushed).
- **`tool_survey` takes a natural-language `brief`, not structured args** (params: `brief`, optional `survey_id`, `conversation_id`; takes 60-600 s). Build, edit, analyze and export are all done through the brief. Our survey-design prompt therefore writes a good brief; there is no per-question schema to code against. Likely returns a `survey_id`.
- **Do our own analysis.** Synthetic respondent answers are keyed by question label (`{"Q1": "1", ...}`) with persona metadata. Compute lift, segment cuts and objection clustering ourselves with pandas and Claude instead of paying for `tool_survey` analyze. The exact returned shape of `create_and_run` is NOT documented: the first real call must be saved raw to `cache/` and the parser written against it.
- `create_and_run` can run long (up to ~45 min streams). The client needs a long timeout and progress handling.

**Real cohort (confirms stage 4 stays a plan):**
- Prolific turnaround is "24-48 hours" (Dynata 2-7 days). Cannot finish for the demo.
- Flow: `tool_survey` builds survey, `panel(action="recruit", survey_id, provider)` returns a **quote** (cost per complete, total, availability, warnings), then `payment_confirmation(intent_id)` pays. The quote step can be used to put a *real* cost estimate in the recruitment plan without paying (the recruit action itself is listed at $0.50; confirm whether a quote is charged).
- Prolific can target country, age, sex, education, household income (US), US state and region. **No renter/owner targeting found**, and no city-level targeting. Texas, not Austin. Say so in the plan's caveats.
- No published per-respondent price (the example is $2.45 per complete for 200). No minimum cohort size found; docs recommend 30-50 for calibration.

### VERIFIED by the real probe (2026-12-02, $1.15 spent, results cached in `cache/`)

- Auth + x402 payment + `tool_survey` + `panel create_and_run` all work end to end on the real platform.
- **`tool_survey`** (brief -> survey): ~590 s and 42 internal iterations for our 14-message, 64-question brief. It returned `result.survey_id` and `result.final_text`. It built our exact question labels (`baseline`, `post_*`, `cred_*`, `open_*`, `concern`, demographics), a balanced 13-group rotation (control always shown + 4 messages per respondent), and left the refused messages out. It asked for a publish confirmation, which synthetic runs do not need.
- **`panel create_and_run`** (40 personas): ~70 s for the panel + the run; $0.60 settled. Returns `panel_id`, `create_result` (composition, sample personas) and `run_result` (`responses_submitted`, `status_breakdown`, `analytics_scope.run_id`). **It does NOT return respondent-level answers.** Answers are stored on the survey and must be retrieved with another `tool_survey` call (export / analytics), scoped to `panel_id` + `run_id`.
- **So a real round costs three paid calls: survey build $0.50 + panel run $0.60 + data fetch $0.50 = $1.60** (not $1.10). Optimization to implement later: fold the previous round's data fetch into the next round's survey-build call (one `tool_survey` brief doing both = $0.50).
- Synthetic respondents are generated by Flashpoint's own model (`inference_model` gpt-5.4-mini, `calibration_version: uncalibrated`). Panel composition notes say age/some dimensions were *invented* where no Census counts exist and that the joint distribution assumes independence between dimensions (marginals matched, correlation not modelled). Tenure (renter/owner) is not a panel dimension, so it is asked as `d_tenure` and respondents are not grounded in real tenure shares. **These limits must appear in every confidence note.**

**Still unknown (check with a real call or the unread pages):**
- Return shape of `create_and_run`; `panel` `audience` object fields; whether `num_respondents` is accepted on `recruit`.
- Dynata/Cint filters and prices; the `/mcp-capabilities` and `/surveys-build` pages and most of `llms-full.txt` were not read.
- Whether an error mid-run is truly unbilled for long runs ("a call whose worker returns an error is not settled").

---

## 5. Analyze, Improve, Brief, Learn

Per CLAUDE.md. Additions from this discussion:
- **Improve:** amendments target the top clustered objection and are tested as part of the funnel. Stop rule: max 1 round for the hackathon, or when the city budget is spent.
- **Brief:** alert text, `presentation` deck (.pptx), dashboard. Everything labeled synthetic.
- **Learn:** per-city results in `results/`; portfolio view uses seeded data for other cities and says so.

**OPEN:** detailed design of Analyze, Improve, Brief, Learn; per-city budget cap value; how Watch re-check triggers fire during a session.

---

## 6. Build and spend policy

- Build everything against `MOCK_MODE` (cached or hand-written fake responses). Almost all development costs $0.
- Real spend is small and deliberate: one `demographics` call ($0.05) to prove auth + x402, one real Austin full run ($5.05 + $0.05 demographics) for genuine cached results. $1.65 already spent on the real probe; ceiling raised to $15.00 by the user on 2026-12-02.
- Hand-written mock responses are for testing code only. They must never be shown as real findings. If shown as illustration, label them.
- All spend logged to `cache/spend_log.jsonl`; paid calls beyond the requested one need user approval (CLAUDE.md).

---

## 7. Honesty guardrails (product-level, DECIDED)

- Only test truthful frames; the survey-design prompt flags misleading ones, and the UI surfaces refusals.
- Report real objections even when inconvenient.
- Synthetic respondents are simulations; label as such; favor relative comparisons.
- Mocked inputs (feed, seeded portfolio cities) are disclosed in README and UI.
- Social sentiment is a signal, not a measurement of opinion.

---

## 8. Submission

**OPEN:** exact submission requirements unknown (CLAUDE.md only gives the deadline Thu Dec 3, 4 pm ET and the 3-4 min live demo). Check the submission form. Likely: repo (no secrets), README noting what is mocked, short written description, maybe a demo video. Record a backup demo video once the UI works.


---

## 9. v2: from "deck" to proactive alerts (DECIDED 2026-12-02, plan reviewed by Opus)

Prompted by outside advice: policy teams don't want decks; they want an always-on agent that pushes the right alert at the right time with actionable info, a risk map across markets, the constituencies each message can move, and lobbying entry points. The messaging funnel is unchanged; it is now the deep investigation behind the alerts.

- **Front door:** portfolio risk map (8 markets: the 4 feed items plus 4 watchlist-only markets that are scored and mapped but never investigated) and an alert feed. The deck is an optional export.
- **Hero market: Austin.** It starts on Dec 1 as "Watch" (draft circulating); a dated feed event posts it to the agenda on Dec 2, which is exactly the scenario the canned fixtures were written for. Only Austin gets investigated.
- **Simulated clock:** `results/state.json` stores `as_of` (default `config.DEMO_START` = 2026-12-01). `agent.advance_time(days)` replays dated `later_events`, re-scores risk, fires re-check triggers, re-runs triage and raises alerts. `apply_later_events` remains as the old "jump" wrapper.
- **Risk index (steps/risk.py):** fully code-built, 0-100, NOT a probability. stakes = severity(policy type) x exposure(log10 revenue); pressure = stage + time to vote + momentum (social multiple, news count). Weights live in config.py as analyst-tunable defaults. Tiers: Critical >= 75, High >= 55, Watch >= 30. UI shows each factor's contribution, a "why not <next tier>" line near boundaries, and labels like "high urgency, low stakes".
- **Triage and risk:** the risk index is the single source for severity and urgency. In mock mode, once the clock moves off the canned scenario, triage is rule-based from the risk tier (Critical -> research now, High -> light, else keep monitoring) and labeled as such. Real-Claude triage receives the risk index as input.
- **Sources (steps/sources/):** a `Source` interface returning dated `SourceSignal`s and a `MockSource`. Live adapters (Legistar agendas, news RSS) are planned only; see sources.json. Social listening is out of scope (closed/paid platforms; Reddit API terms).
- **Alerts (steps/alerts.py):** three types: `tier_change` (rise into High/Critical), `deadline_near` (vote within 7/3/1 days), `research_ready`. Each = headline, 3 bullets, a do-now line, an action. Dedup by (market, type, tier or bucket); cooldown in simulated days; a tighter deadline supersedes the older one. Mock mode auto-investigates a Critical investigable market on the next render ($0). Real mode requires approval and re-checks the spend ceiling at approval time. Stored in results/alerts.json; never sent outside the app. Every alert says "simulated signals".
- **Constituencies (analyze.constituencies):** per segment: movability (best lift vs noise floor; top 2 = "most movable"), the message and angle that move it most, baseline, and top concern (overall, labeled, because concerns are not coded per segment yet). Note on every view: for testimony and coalition-building, not voter-file targeting.
- **Entry points (steps/entrypoints.py):** code-built from the proposal's process info: public comment, testimony, sponsors' offices, coalitions, data offers, ranked by deadline. Roles only (never named officials, never "swing vote"), a disclosure line on each (lobbyist registration may apply), and a guardrail check that rejects astroturfing and similar tactics. Missed deadlines are dropped.
- **Fresh demo:** `reset_demo()` records a reset time; saved runs older than it are hidden in the live view (kept on disk, viewable from the sidebar).
- **Not done:** live source adapters, survey additions (awareness/comprehension), per-segment objection coding.
