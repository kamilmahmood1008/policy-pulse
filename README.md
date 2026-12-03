# Policy Pulse

**An always-on research agent for policy teams.** It watches local governments, decides what deserves attention, tests which arguments actually persuade residents, and recommends what to say, who should say it and where. It never spends money or contacts anyone without a person's approval.

Built for the Flashpoint AI Hackathon, Amherst College, December 2026.

**[Live demo](https://policy-pulse-kvdg7b5qyd2nkdwms6unow.streamlit.app/)** · **[3-minute video](LINK_TBD)** · [Design notes](DESIGN.md) · [Outreach principles](docs/AGENT_OUTREACH_PRINCIPLES.md)

---

## The problem

Companies regulated city by city face hundreds of councils with a policy team of a few people. They hear about a proposal late, pick arguments on instinct because a local poll costs thousands of dollars and takes weeks, and only contact officials when something is already wrong.

## What the agent does

```mermaid
flowchart LR
    W[Watch<br/>council records + news] --> T[Triage<br/>risk index + budget]
    T -->|threat| R[Research<br/>Flashpoint synthetic panel]
    R --> A[Analyze + Improve<br/>who moves, amendments]
    A --> B[Brief<br/>plan, message, action dates]
    B --> V[Validate<br/>real people, after approval]
    T -->|opportunity| O[Outreach<br/>relationship building, after approval]
    V --> L[Learn]
    O --> L
```

### 1. Watch
- Sweeps 8 real markets on a schedule (`sweep.py --loop`, every 4 hours by default; the hosted demo shows a saved sweep from Dec 2–3): council records through the Legistar API for Austin, Denver and Nashville, and local news for all 8.
- Filters out noise in code before any AI runs: other cities with the same name, national stories, unrelated "rental" news.
- Claude Haiku labels each remaining document: is it relevant, is it restrictive or permissive, and what stage is it at (floated, drafted, on the agenda, passed). A full sweep of 81 documents costs about half a cent.
- Stores every document once in a local database, so the agent knows what is new since the last sweep and can track how much news a market normally gets.

### 2. Triage
- Scores every market on a transparent 0–100 risk index. **Stakes**: how severe the policy is × how much of the company's revenue is exposed in that city. **Pressure**: process stage, days until the vote, and news momentum compared to normal.
- Shows what drives each score and why a market is not in the next tier ("8 points short of Watch, mainly because news is still normal").
- Decides how to spend its own research budget: full research, light research, or keep monitoring. Monitoring comes with a specific re-check trigger, such as "a vote date is set" or "news doubles".
- Every decision has a written justification and a dollar amount, and the plan is cut to fit the money that is actually left.
- Raises alerts when a market changes tier, a deadline gets close, or research finishes.

### 3. Research
A messaging funnel on Flashpoint's synthetic panel, designed so that its differences can be trusted:
- **Grounded segments.** Pulls the city's demographics and defines who to test: renters and owners, age groups, income groups.
- **Messages from a grid**, not free-form: frame (economic, housing, local control, neighbourhood, fairness) × messenger (local host, longtime resident, economist, the company) × evidence (number, personal story, comparison) × ask (reject, amend, study first). The agent can then say which *ingredients* persuade, not just which sentence won.
- **Red team before spending.** Claude plays a skeptical renter, an annoyed neighbour, a council staffer and a reporter, and critiques every message. A truthfulness gate refuses any message that misstates what the policy does; refusals and their reasons are shown in the UI.
- **Survey design with built-in checks.** Each respondent gives a baseline view, then reacts to 3–4 rotated messages. Every survey carries a neutral control, a deliberately weak negative control, and a paraphrase of one message that measures the noise floor. Only differences above the noise floor are reported.
- **More than support.** It also measures how believable each message is, who it backfires with, and what bothered people, in their own words.
- **Refinement.** The agent reads the objections to the top messages, rewrites them to answer those objections, and tests them again.

### 4. Analyze and improve
- Support by segment, not only the average: a message that wins overall but loses homeowners is flagged.
- Finalists are chosen partly by their **worst** segment, so the recommendation does not alienate a group that matters.
- Identifies the groups that can actually be moved, and by which frame.
- Groups open-ended answers into the top objections with their share (for example: rents 27%, noise 21%, property rights 17%).
- Drafts compromise amendments aimed at the top objection, re-tests them, and states the trade-off in plain words ("+X with renters, −Y with owners").

### 5. Brief
- **The plan in one sentence**, then the lead message with who should say it and where.
- A fallback compromise if the council wants one.
- A dated action plan built from the real process: hearing, public-comment deadline, amendment window, sponsors' offices.
- Who to win over, and a lobbying-registration reminder for the jurisdiction.
- A full trace of every step the agent took, with the numbers behind it.

### 6. Validate with real people
- Synthetic respondents are used to rule messages out cheaply; real people pick the winner. The top 3 messages go into a 4-minute survey for real residents of the state, recruited through Flashpoint (Prolific).
- The survey includes an attention check and ends with a debrief that discloses the statements were written for the study and who sponsored it.
- Before any answers arrive, the agent records its predictions (which message wins, where real people will disagree with the synthetic panel), so it can be scored against reality.
- The approval card shows the live quote itemised (respondents, quality scoring, fraud screening), the budget left, and a preview of the survey. One button launches it; payment is capped at the approved amount and any higher charge is refused.

### 7. Outreach
- Built on **evidence-backed outreach principles** we researched and wrote down ([docs/AGENT_OUTREACH_PRINCIPLES.md](docs/AGENT_OUTREACH_PRINCIPLES.md)): what legislative staff say they actually read, disclosure and public-records rules, lobbying registration, gift limits, harassment of local officials, AI-written constituent mail, and human oversight. Each rule cites its source, from the Congressional Management Foundation and the American Bar Association to National League of Cities surveys and peer-reviewed research.
- Finds opportunities in the public record: a market that acted in a way that matters to the company, such as a favourable rule that passed.
- Researches who acted: the sponsor's current role, body and committees from Legistar. Only the **role** is kept; names and emails are dropped in code.
- Drafts one short, specific, disclosed message to that office: who we are, the action by file number and date, why it matters locally, and at most one soft offer.
- Checks every draft against the principles before it can be approved: says who we are, cites the public record, under 200 words, one soft ask, no gifts, pressure or campaign talk, addressed to a role.
- A person edits and approves. Approved messages go to a local outbox; real sending needs an official address, mail settings and counsel's sign-off.
- Markets with good news show as **green** on the live map, with the details on hover.

The same loop runs on any live market with a short-term rental proposal or rule on record: one click on **Investigate**, or automatically when a market reaches High risk (automatic runs are free simulations; real spend always waits for approval).

## What makes it different

- **It acts, not just alerts.** It decides what is worth money, runs the research and returns a plan.
- **It pays for its own tools.** A wallet signs in to Flashpoint and pays per call in USDC (x402 on Base), under a hard spend ceiling, with every call logged.
- **Research methods built in.** Negative controls, a measured noise floor, within-person change, rotated messages, finalists chosen by their worst segment, predictions recorded before real data.
- **Synthetic people filter; real people decide.** A $1.60 synthetic round rules out weak messages so the real survey only tests the survivors.
- **Offence and defence.** Threats get research and a plan; opportunities get relationship-building outreach.
- **Honest by construction.** Truthful frames only, refusals shown, synthetic results labelled, real objections reported, nothing sent or spent without a person.

## Who it is for

Any organisation whose business or mission depends on decisions made in many local governments at once:

| Who | What the agent watches and tests |
|---|---|
| Short-term rental platforms | Night caps, licensing, zoning and moratoriums; which arguments move renters versus homeowners |
| Delivery and ride-hail companies | Fee caps, minimum pay for drivers, curb and airport rules |
| Scooter and bike-share operators | Permit caps, sidewalk riding bans, parking zones |
| Data centre and energy developers | Zoning, water and power use, tax incentives; how to answer neighbours' concerns |
| Solar and EV charging companies | Permitting rules, siting limits, interconnection fees |
| Cannabis and alcohol retailers | Licence caps, buffer zones, local opt-out votes |
| Housing developers and landlords | Rent stabilisation, inclusionary zoning, height and density changes |
| Restaurants and hospitality groups | Outdoor dining permits, delivery-app fee caps, local wage rules |
| Telecom and broadband providers | Tower and small-cell siting, right-of-way fees |
| Trade associations | The same signals across all members' markets, with one shared evidence base |
| Advocacy groups and nonprofits | Tenant protections, transit, public health: which truthful message builds support before a vote |

Adding a market takes three configuration entries (`sources.json` for sources, `company_profile.json` for revenue exposure, `config.CITY_ZIP` for demographics); any city that publishes through Legistar works the same way.

## Flashpoint tools used

| Tool | Used for | Price |
|---|---|---|
| `demographics` | City segments (renters/owners, age, income) | $0.05 |
| `tool_survey` | Build the survey, fetch answers | $0.50 per call |
| `panel` `create_and_run` | Synthetic respondents grounded in the city | $0.60 |
| `panel` `recruit` | Quote and launch a real cohort (Prolific) | $0.50 + per complete |
| `payment_confirmation` | Pay for a real cohort, capped at the approved total | dynamic |
| `presentation` | Brief as a .pptx deck | $0.25 |

Every response is cached by request, so nothing is paid for twice. A failed call is never retried automatically.

## Try it

**Hosted:** [policy-pulse-kvdg7b5qyd2nkdwms6unow.streamlit.app](https://policy-pulse-kvdg7b5qyd2nkdwms6unow.streamlit.app/). It runs in mock mode, so no clicks spend money. Live opens on a real sweep from Dec 2–3, 2026 (**Sweep now** is off on the shared hosted app); Scenario opens on Dec 2, the morning Austin turns Critical.

**Real vs simulated.** Live mode reads real Legistar records and news. Scenario mode's proposals, dates and the company (Hosthaven) are fictional, and its results come from a local simulated panel. A real Flashpoint synthetic run for Austin is saved in `results/real/`. The real-people cohort was quoted on Flashpoint (40 Texas adults) but not launched.

**Locally** (free by default):

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/streamlit run app.py
```

- **Live** tab: the 8-market map (Nashville in green), the outreach card, and **Investigate** on Austin, Nashville and San Diego (the markets with a short-term rental proposal or rule on record).
- **Scenario** tab: opens on Dec 2 with Austin already Critical and researched. To watch it happen, open the sidebar, click **Reset demo** (back to Dec 1), then **Advance 1 day**: Austin turns Critical, the agent researches it on its own, and the recommendation and real-people approval card appear. The hosted app's clock is shared by all visitors; if it shows a later date, click **Reset demo**.

Optional settings in `.env` (see `.env.example`):

| Setting | Effect |
|---|---|
| `LLM_MOCK=0` + `ANTHROPIC_API_KEY` | Real Claude calls (Sonnet for reasoning, Haiku for labels) |
| `CLASSIFY_LLM=1` | Haiku labels in live sweeps even with canned research (on by default when `LLM_MOCK=0`; about $0.005 for a first full sweep, less after) |
| `MOCK_MODE=0 ALLOW_PAID=1` + wallet | Real paid Flashpoint calls, under the ceiling in `config.py` |

Tests: `bash scripts/run_tests.sh` (20 test files plus a secret scan).

## How it is built

- **Python 3.11+, Streamlit, Anthropic SDK** (`claude-sonnet-5-5` for reasoning, `claude-haiku-5-5` for labelling), `eth-account` + `x402` for payments, SQLite for the signal store.
- `agent.py`: the loop; each step in `steps/` is one function returning a dict the UI renders, and emits progress events for the live feed.
- `flashpoint_client.py`: wallet auth, x402 payment, caching, spend log and ceiling.
- `sweep.py` + `steps/sources/`: Legistar and news adapters, Haiku classification, risk scoring.
- `steps/validate.py`, `steps/outreach.py`: real-people validation and outreach, both behind approval.
- `prompts/`: every system prompt, one file per step.
