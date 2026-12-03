# Policy Pulse

An always-on policy-risk agent for corporate policy teams. It watches local legislation across markets, scores risk, pushes alerts when something matters, and, for the market that needs it, tests messages and compromise amendments on synthetic respondents (via [Flashpoint](https://flashpoint.ai)) to tell the team who can be moved, by what, and where to make the case before the vote.

**Demo scenario (fictional):** Maya, local policy lead at "Hosthaven", a short-term rental company watching 8 markets. On the simulated morning of Dec 2, Austin's 90-night rental cap lands on the council agenda with a vote in 6 days. See `DEMO_SCRIPT.md`.

## How it works

WATCH -> RISK -> ALERT -> TRIAGE -> RESEARCH -> ANALYZE -> IMPROVE -> BRIEF -> LEARN (design: `DESIGN.md`).

- **Watch + risk:** every market gets a transparent 0-100 risk index: stakes (policy severity x revenue exposure) plus pressure (process stage, time to vote, news and social momentum). Weights are tunable defaults in `config.py`; the score is a ranking aid, not a probability.
- **Alerts:** risk changes, near deadlines and finished research become short alerts (headline, 3 bullets, one "do now"). In live mode, research spend waits for a person's approval.
- **Triage:** decides where the research budget goes, and where it should not (e.g. a vote in 3 days with tiny stakes).
- **Research funnel:** ~14 messages across angle x messenger x evidence x ask, a red-team truthfulness gate that refuses messages misstating the policy, a survey round with control / negative-control / paraphrase anchors, refinement from respondents' own objections, then compromise amendments and a re-test.
- **Constituencies + entry points:** which groups move and on which angle; ranked legitimate channels (public comment, testimony, sponsors' offices, coalitions, data) with disclosure reminders.

## What is real and what is simulated

- **Simulated (Scenario mode, the default):** the legislative feed and all risk signals (`mock_feed.json`, `mock_markets.json`; fictional scenarios), and the simulated clock. The company profile (listings and revenue) is fictional in both modes.
- **Real public sources (Live mode):** council records through the Legistar API (Austin, Denver, Nashville) and Google News headlines for all 8 markets. Social media is not monitored. Documents are labelled by Claude Haiku, or by keyword rules without it; either can be wrong, so open the source before acting.
- **Synthetic:** all respondent results are simulations (locally in mock mode, Flashpoint's synthetic panel in live mode). Compare options relatively; do not read them as support percentages. No real people were surveyed.
- **Real:** Flashpoint wallet auth, x402 USDC payment, and one end-to-end paid probe (survey build, panel run, answer fetch).
- **Canned unless `LLM_MOCK=0`:** Claude's reasoning text in Scenario mode (Live classification is controlled separately by `CLASSIFY_LLM`). Scores, alerts, constituencies and entry points are computed in code either way.

## Live mode

Switch to **Live (real sources)** in the app to see the same risk formula applied to today's public records. A sweep runs: fetch -> store (`data/live/signals.sqlite`, de-duplicated) -> filter in code -> label -> score all 8 markets -> alert. The UI only reads the last finished sweep (`results/live/latest.json`), so it works offline. Live data never touches Scenario files, and no Flashpoint research is run from Live mode.

```bash
CLASSIFY_LLM=1 .venv/bin/python sweep.py --once              # one sweep, Haiku labels (about a cent or less)
```

```bash
CLASSIFY_LLM=1 .venv/bin/python sweep.py --loop --every 4h   # keep sweeping in a terminal tab; Ctrl+C stops
```

```bash
.venv/bin/python sweep.py --status                           # last sweep, stored documents, errors
```

```bash
.venv/bin/python sweep.py --snapshot                         # freeze today's data in case the network fails
```

To show a snapshot, turn on **Use snapshot** in the Live sidebar (newest one), or start the app with `LIVE_SNAPSHOT=<folder>`. Leave out `CLASSIFY_LLM=1` (or add `--no-llm`) for free keyword labels. Only one sweep runs at a time (`data/live/sweep.lock`), and the app's **Sweep now** button waits 30 minutes between sweeps. On macOS, `scripts/install_launchd.sh` can schedule a sweep every 4 hours instead of the loop.

Limits: only 3 of the 8 cities have a council API; news comes from headlines, filtered to local publishers or stories naming the city; "usual" news volume needs about two weeks of sweeps to mean much; Live markets are never researched automatically.

## Run

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env                  # only needed for live mode
.venv/bin/python -c "import agent; agent.reset_demo()"
.venv/bin/streamlit run app.py        # UI (mock mode, free)
.venv/bin/python agent.py             # agent in the terminal (mock mode, free)
bash scripts/run_tests.sh             # all tests + secret scan
```

Flags: `MOCK_MODE=0 ALLOW_PAID=1` makes real paid Flashpoint calls (hard ceiling in `config.py`, every paid call logged to `cache/spend_log.jsonl`); `LLM_MOCK=0` makes real Claude calls (needs `ANTHROPIC_API_KEY`); `V2_UI=0` shows the classic single-city page; `REPLAY_REAL=1` makes the scenario replay the saved real Flashpoint run (`results/real/`) instead of the mock panel. Defaults are free and safe.

Built for the Flashpoint AI Hackathon (Amherst College, Dec 2026).
