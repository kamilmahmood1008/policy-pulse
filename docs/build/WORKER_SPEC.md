# WORKER_SPEC: rules every build worker follows

You are one worker on Policy Pulse, building one slice of an agent. The user is away. **Do not ask questions; make reasonable decisions and record them.** Read first: `CLAUDE.md`, `DESIGN.md`, `contracts.py`, `config.py`, `llm.py`, `BUILD_LOG.md`.

## Hard rules
- Project root: `<repo>`. Run Python with `.venv/bin/python`.
- **Only create/edit the files you own** (listed in your task). Read anything. Do not create `__init__.py` files (namespace packages work). Do not edit `contracts.py`/`config.py`/`llm.py`: if you need a change, note it in your notes file and work around it.
- **Never read, print, log or copy `.env`.** Never write secrets anywhere.
- **No real paid Flashpoint calls.** Always `MOCK_MODE=1` (default) and `LLM_MOCK=1` (default). Never call api.anthropic.com or api.flashpoint.ai (the sandbox blocks the Anthropic host anyway). No new network use. Avoid new dependencies; if you truly need one, try one `pip install` and fall back gracefully if it fails.
- Local port binding is blocked: do not start servers. Test Streamlit with `streamlit.testing.v1.AppTest`.
- Models: only `config.MODEL_MAIN` / `config.MODEL_CHEAP`. Never Opus/Fable.
- Prompts live in `prompts/<name>.md`, loaded with `llm.load_prompt`. Canned Claude outputs for mock mode live in `fixtures/llm/<name>.json` (see `llm.py`), and must be realistic, specific and consistent with the demo scenario in `mock_feed.json`, so the whole pipeline produces a coherent demo on mocks.
- Steps never `print`; they call `emit(make_event(step, kind, message, data))`. Decisions use kind `"decision"` with a one-line "Claude decided X because Y".
- Anything derived from synthetic respondents is labeled synthetic. Mock data is labeled mock. Report relative differences (lift vs control), not absolute support percentages.
- Honesty: only truthful frames. The red-team step must reject any message that misstates what the policy does or the company's facts. Report objections even when inconvenient.
- Keep code simple, small functions, type hints, short docstrings. This is a hackathon: working > clever.
- Write plain-assert tests in `tests/test_<area>.py`, runnable as `.venv/bin/python tests/test_<area>.py` (pytest may not be installed). Run them; fix failures.
- Write short notes to `notes/<your-worker>.md`: files made, public function signatures, decisions, anything unfinished. Do NOT edit `BUILD_LOG.md` (the orchestrator merges notes).
- Final reply to the orchestrator: under 200 words: what works, file list, anything broken or deviating from the contracts.

## Shared conventions
**Scenario:** fictional company "Hosthaven"; demo city Austin, TX; proposal = 90-night annual cap on non-owner-occupied short-term rentals (owner-occupied exempt). Other cities in `mock_feed.json`.

**Segments:** `segment_keys` use `"dimension=value"` strings. Dimensions and values: `tenure=renter|owner`, `age=18-34|35-54|55+`, `income=<75k|75-150k|150k+`. Overall is `"all"`.

**Candidate ids:** messages `m01..`, amendments `a01..`, refined `r01..`; anchors: `c00` neutral control text, `n00` negative control (deliberately weak/irrelevant or mildly off-putting but truthful), `p01` a paraphrase of one message (`anchor="paraphrase_of:m03"`). Candidate `dims`: `frame` (economic|housing|local_control|neighborhood|fairness), `messenger` (local_host|longtime_resident|city_economist|company), `evidence` (number|story|comparison|none), `ask` (reject|amend|study).

**Survey question labels** (used by the survey brief, the parser and the simulator; keep exactly):
`baseline` (support 1-5 before any message), `post_<cid>` (support 1-5 after seeing candidate cid), `cred_<cid>` (credibility 1-5), `open_<cid>` (free text: what bothered you about this message), `concern` (free text: biggest concern about the policy), `d_tenure` (renter|owner), `d_age` (18-34|35-54|55+), `d_income` (<75k|75-150k|150k+). A respondent not shown a candidate has no answers for its labels. Each respondent sees `config.MESSAGES_PER_RESPONDENT` candidates plus the neutral control `c00`, in randomized order.

**Lift:** for candidate c, per respondent d = post_c - baseline; `lift_c = mean(d over those shown c) - mean(d over those shown c00)`. Segment lift is the same within a segment. `backfire_share` = share of respondents shown c whose post < baseline. **Noise floor** = absolute difference in lift between a message and its paraphrase (p01 vs its parent), floor at 0.05; `above_noise_floor` = |lift_c - lift_control| > noise_floor.

**Flashpoint access from steps goes ONLY through `flashpoint_ops.py`** (owned by the flashpoint worker):
- `get_demographics(zip_code: str, emit=noop_emit, allow_paid: bool | None = None) -> dict` returns the unwrapped inner demographics dict (works from cache/fixture).
- `run_survey_round(*, brief: str, candidates: list[Candidate], n: int, context: str, objective: str, emit, messages_per_respondent: int = 4, seed: int = 7, allow_paid: bool | None = None) -> dict` returns `{"records": list[RespondentRecord], "survey_id": str|None, "panel_id": str|None, "spend_usdc": float, "synthetic": True, "mock": bool}`. Mock mode simulates respondents with planted effects.
- `make_deck(*, title: str, data_context: str, instructions: str, out_path: str, max_slides: int = 10, emit=noop_emit, allow_paid: bool | None = None) -> dict` returns `{"path": str|None, "status": "generated"|"mock"|"skipped", "spend_usdc": float}`.

**Agent entry points** (written by the orchestrator in `agent.py`; the steps are called like):
`steps/watch.py: run_watch(emit, apply_later_events=False) -> WatchResult`
`steps/triage.py: run_triage(watch, remaining_budget, emit) -> TriageResult`
`steps/research.py: run_research(item, allocation, emit) -> ResearchResult`
`steps/analyze.py: run_analysis(research, emit) -> AnalysisResult`
`steps/improve.py: run_improve(item, research, analysis, allocation, emit) -> ImproveResult`
`steps/recruit.py: make_plan(research, analysis, emit) -> RecruitmentPlan`
`steps/brief.py` and `steps/learn.py` are written by the orchestrator.
