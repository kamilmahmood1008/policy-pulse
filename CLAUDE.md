# Policy Pulse

Hackathon project (Flashpoint AI Hackathon, Amherst College). **Submission due Thu Dec 3, 4 pm ET.** 3–4 min live demo at closing ceremony.

> **Read `DESIGN.md` first.** It records the agent's design decisions (messaging funnel, triage outcomes, mock feed contents, open questions). Where it and this file differ on agent behavior, DESIGN.md is newer.

## What it is
An always-on market research agent for **corporate policy teams** (e.g., a short-term rental company tracking local regulation in 40 cities). It watches local legislatures, spots threatening proposals, tests public opinion and messaging with Flashpoint, tests compromise amendments, and briefs the team before the vote.

Demo persona: **Maya**, local policy lead at a short-term rental company. Demo city: **Austin, TX** (90-day rental cap, vote in 6 days).

## Agent loop
WATCH → TRIAGE → RESEARCH → ANALYZE → IMPROVE → BRIEF → LEARN

1. **Watch** – read proposals from `mock_feed.json` (mock agenda items; no real scraping).
2. **Triage** – Claude scores each proposal on impact, urgency, uncertainty (1–5 each), then decides whether to spend research budget. Output a short justification + approved USDC amount. The agent manages its own budget.
3. **Research** – Flashpoint tools:
   - `demographics` for the city → define segments (renters/owners, age, income)
   - `tool_survey` → framing experiment: control (neutral) + 3 frames (economic, housing, local control), baseline support (1–5), open-ended "biggest concern", demographic questions
   - `panel` (`create_and_run`) → synthetic respondents grounded in the city
4. **Analyze** – Claude computes baseline support, support by frame × segment, persuadable segments, top 3 objections (clustered from open-ends), and a confidence note.
5. **Improve** – draft 2 compromise amendments targeting the top objection, re-test, report change in support. Stop rule: max 1 round (hackathon) or when city budget is spent.
6. **Brief** – alert text + `presentation` deck (.pptx) + dashboard view.
7. **Learn** – store results per city in `cache/` / `results/` for a portfolio dashboard (seeded data OK for other cities).

## Stack
- Python 3.11+
- Anthropic SDK. Models: `claude-sonnet-5-5` (main reasoning), `claude-haiku-5-5` (cheap formatting/summaries). **The hackathon API key only allows smaller models: never use Opus or Fable.**
- Streamlit UI with a live step-by-step progress feed
- `eth-account` for wallet signing, `httpx` for HTTP, `python-dotenv`, `x402` (Coinbase) for payments

## File layout
```
CLAUDE.md
.env                  # secrets – never read aloud, print, log, or commit
flashpoint_client.py  # auth + x402 payment + tool calls + caching
agent.py              # the agent loop; each step a separate function
prompts/              # system prompts per step (triage, survey design, analysis, amendment)
mock_feed.json        # fake agenda items (Austin + 2–3 other cities)
cache/                # saved Flashpoint responses (JSON), keyed by tool + args
results/              # per-city analysis outputs
app.py                # Streamlit UI
```

## Environment variables (.env)
`ANTHROPIC_API_KEY`, `WALLET_ADDRESS`, `WALLET_PRIVATE_KEY`

## Flashpoint API
- MCP endpoint: `https://api.flashpoint.ai/mcp` (HTTP transport, JSON-RPC `tools/call`)
- Docs: https://docs.flashpoint.ai · API reference: https://docs.flashpoint.ai/api-reference · Auth: https://docs.flashpoint.ai/authentication · Overview for LLMs: https://flashpoint.ai/llms.txt

### Auth (EIP-191 wallet)
1. `POST /auth/wallet/challenge` → `{nonce, message_to_sign, expires_at}`
2. Sign `message_to_sign` with `personal_sign` (eth-account `encode_defunct` + `sign_message`)
3. `POST /auth/wallet/token` with `{address, nonce, signature}` → JWT (valid 1 hour, no refresh token)
4. Send `Authorization: Bearer <JWT>` on every `/mcp` request. Re-auth automatically on 401 or near expiry.

### Payment (x402)
- Paid tool call without payment → HTTP `402` with payment terms (payTo, asset, amount, network).
- Sign a USDC `transferWithAuthorization` on **Base** (USDC has 6 decimals: `50000` = $0.05), retry with `X-PAYMENT` header.
- On-chain payer must match the JWT wallet address.
- Failed tool calls are not settled (no charge).
- The exact `X-PAYMENT` format isn't documented by Flashpoint. Use the `x402` Python package's client helpers. If stuck, stop and tell the user (they will ask on Discord / developers@flashpoint.ai).

### Tools and prices (USDC)
| Tool | Use | Price |
|---|---|---|
| `demographics` | population stats by location, e.g. `{"location": "78701"}` | 0.05 |
| `tool_survey` | build/edit/launch/analyze/export surveys | 0.50 |
| `panel` | `create` 0.50 · `run` 0.10 · `create_and_run` 0.60 · `recruit` 0.50 (real people via Prolific/Dynata/Cint) | per action |
| `presentation` | .pptx deck. Args: `title`, `data_context` (text), `custom_instructions`, `max_slides` (2–30, default 12). Returns `download_url` or `pptx_base64` | 0.25 |
| `chat` | Flashpoint's general orchestrator (don't use; our agent is the orchestrator) | 0.01 |
| `payment_confirmation` | settles real-respondent panel payment intents | dynamic |

Avoid deprecated aliases: `get_demographics`, `create_panel`, `surveys_agent`.

## Budget rules (wallet holds ~$15 USDC)
- One full city run ≈ $2.50. That's only ~5–6 real runs total.
- **Cache every Flashpoint response** to `cache/` and reuse it. Never call a paid tool if a cached result exists, unless explicitly told to refresh.
- Build a `MOCK_MODE` flag (default ON during development) that returns cached/fake responses without paying.
- Log every paid call (tool, args, cost, timestamp) to `cache/spend_log.jsonl` and show running spend in the UI.
- Ask the user before making any paid call that isn't the one they requested.

## Security rules
- Never print, log, echo, or commit secrets from `.env`. Never put them in code, test output, or the UI.
- `.gitignore` must include `.env`, `cache/`, `__pycache__/`.

## Honesty guardrails (product)
- Only test **truthful** frames; the survey-design prompt must flag any frame that misstates what the policy does.
- Report real objections even when inconvenient.
- Synthetic respondents are simulations: label results as synthetic in the UI and deck, and favor relative comparisons (frame A beats frame B) over exact support percentages.

## Build priority
1. `flashpoint_client.py`: auth + payment working with ONE real `demographics` call ($0.05). Nothing else until this works.
2. `agent.py` end-to-end in a script (no UI), using cached results after first real run.
3. `presentation` deck output.
4. Streamlit UI: alert → triage → live progress feed → results heatmap (frame × segment) → amendment result → deck download.
5. Amendment loop (1 round).
6. Nice to have: real-respondent calibration cohort, confidence score, cross-city portfolio view.

## Conventions
- Small, testable functions; one function per agent step, each returning a dict that the UI can render.
- Every agent step emits a progress event (string) so the UI can stream it.
- Keep prompts in `prompts/*.md`, not inline.
- Prefer simple code that works over clever code. This is a 48-hour hackathon; the demo must not break.
