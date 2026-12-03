"""Central config. Change values here, not in step code."""
from __future__ import annotations

import os

MODEL_MAIN = "claude-sonnet-5-5"   # reasoning steps
MODEL_CHEAP = "claude-haiku-5-5"   # formatting / summaries
# Never use Opus or Fable: the hackathon key only allows smaller models.


def llm_mock() -> bool:
    """LLM_MOCK=1 (default): steps use canned fixtures from fixtures/llm/<name>.json, no API calls.
    Set LLM_MOCK=0 once api.anthropic.com is reachable."""
    return os.getenv("LLM_MOCK", "1") != "0"


def classify_llm() -> bool:
    """Live mode: label swept documents with Claude Haiku? Separate from LLM_MOCK so canned research can
    still use real classification (CLASSIFY_LLM=1). Default: on only when LLM_MOCK=0."""
    return os.getenv("CLASSIFY_LLM", "0" if llm_mock() else "1") != "0"


# Claude Haiku 5.5 list price, USD per million tokens (prompts up to 100K tokens).
HAIKU_USD_PER_MTOK_IN = 0.10
HAIKU_USD_PER_MTOK_OUT = 0.50

# Budget (USDC). Approved by the user on 2026-12-02.
TOTAL_SPEND_CEILING = 15.00   # hard cap on cache/spend_log.jsonl total (raised from $4.00 by the user on 2026-12-02; wallet limit)
ROUND_COST = 1.60             # REAL probe: survey build $0.50 + panel run $0.60 + answers fetch $0.50
DECK_COST = 0.25              # one `presentation` call
# Full Austin-style run = screen round + refine round + amendment retest + deck.
PER_CITY_CAP = round(3 * ROUND_COST + DECK_COST, 2)   # 5.05: needs a higher ceiling than 4.00 (see below)
LIGHT_RESEARCH_BUDGET = ROUND_COST  # demographics (cached) + one small survey round
# Mock mode uses a VIRTUAL wallet so demos show the intended behaviour without real money.
# Real mode (MOCK_MODE=0) always uses TOTAL_SPEND_CEILING minus actual spend.
MOCK_VIRTUAL_BUDGET = 6.00

# Real-people validation (steps/validate.py). A real cohort is bought through Flashpoint `panel recruit`
# (Prolific) only after a person approves the quote in the UI.
VALIDATION_PROVIDER = "prolific"
VALIDATION_SIZES = (20, 30, 40, 50)      # cohort sizes offered on the approval card
VALIDATION_DEFAULT_SIZE = 40             # docs suggest 30-50 respondents for a calibration cohort
VALIDATION_MINUTES = 4                   # estimated survey length for real people
# Flashpoint fees around the cohort itself: survey build + recruit quote (prepare) and recruit confirm (launch).
VALIDATION_PREP_FEES = 1.00
VALIDATION_LAUNCH_FEE = 0.50
# Mock mode only: a simulated team validation budget, so the approval card can be demoed for $0.
# Real mode always uses TOTAL_SPEND_CEILING minus actual spend (the hackathon wallet).
MOCK_VALIDATION_BUDGET = 250.00

# Funnel defaults
N_CANDIDATES = 14             # messages generated per full run (12-16)
PANEL_SIZE = 100              # synthetic respondents per run (1-200 allowed)
MESSAGES_PER_RESPONDENT = 4   # each respondent sees this many messages
MAX_REFINE_ROUNDS = 1         # hackathon: one refine round

CITY_ZIP = {"Austin, TX": "78701", "Denver, CO": "80202",
            "Bar Harbor, ME": "04609", "Asheville, NC": "28801",
            # live-sweep markets (downtown ZIPs; demographics are fetched for the ZIP, not the whole city)
            "Nashville, TN": "37203", "New Orleans, LA": "70112", "San Diego, CA": "92101",
            "Portland, OR": "97204"}

# Live -> research bridge: a live market at one of these tiers, with an active proposal, is investigated
# automatically after a sweep when it costs nothing (mock mode). Real spend always waits for approval.
LIVE_AUTO_TIERS = ("High", "Critical")
LIVE_AUTO_INVESTIGATE = os.getenv("LIVE_AUTO_INVESTIGATE", "1") != "0"

# Re-check trigger condition types (Watch evaluates these automatically)
TRIGGER_TYPES = ("vote_date_set", "vote_within_days", "draft_text_published",
                 "social_volume_multiple", "news_count")

# --------------------------------------------------------------------------- #
# v2: simulated clock, risk index, alerts (approved plan, 2026-12-02)
# --------------------------------------------------------------------------- #
DEMO_START = "2026-12-01"     # reset_demo puts the simulated clock here (Austin still pre-agenda)
V2_UI = os.getenv("V2_UI", "1") != "0"   # risk map + alert feed above the classic page

# Risk "triage index" (0-100). Analyst-tunable defaults, NOT a calibrated probability.
#   stakes   = severity(policy type) x exposure(log revenue)
#   pressure = stage + timing (days to vote) + momentum (social/news vs baseline)
#   score    = 100 * (W_STAKES * stakes + W_PRESSURE * pressure)
W_STAKES = 0.55
W_PRESSURE = 0.45
PRESSURE_WEIGHTS = {"stage": 0.40, "timing": 0.40, "momentum": 0.20}
SEVERITY = {"ban": 1.00, "cap": 0.85, "moratorium": 0.60, "licensing": 0.50, "study": 0.20,
            "tax": 0.40, "enforcement": 0.35, "other": 0.30, "none": 0.05}   # last four: Live mode
STAGE = {"floated": 0.20, "drafted": 0.45, "hearing_scheduled": 0.60, "on_agenda": 0.85,
         "passed": 0.30, "failed": 0.05, "none": 0.0}   # last three: Live mode
EXPOSURE_LOG_RANGE = (5.0, 8.0)   # log10(annual revenue USD): $100k -> 0, $100M -> 1 (floored at 0.05)
TIERS = (("Critical", 75), ("High", 55), ("Watch", 30), ("Low", 0))   # score >= threshold

# Alerts
ALERT_COOLDOWN_DAYS = 1       # same market + type at most once per simulated day (unless the bucket changes)
DEADLINE_BUCKETS = (1, 3, 7)  # days-to-vote thresholds that raise a deadline_near alert

# Replay: in mock mode, an investigation of a market that has a finished REAL run in results/real/
# replays that run (real Flashpoint synthetic-panel data, no new spend) instead of simulating locally.
REPLAY_REAL = os.getenv("REPLAY_REAL", "0") == "1"   # off: the scenario shows the mock panel (clear demo story); set 1 to replay results/real/

# Survey length: Flashpoint's survey builder times out at 600 s. A 64-question probe took ~590 s and a
# 56-question screen round timed out (2026-12-02), so per-message credibility questions (display-only)
# are off by default: 1 + 2 x messages + 4 questions (39 for 17 messages).
SURVEY_ASK_CREDIBILITY = os.getenv("SURVEY_ASK_CREDIBILITY", "0") == "1"
