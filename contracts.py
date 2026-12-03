"""Data contracts shared by the agent steps and the UI. Plain dicts (TypedDicts for documentation).

Rules:
  * Every step function takes `emit: Emit` and returns a dict matching its result type.
  * Steps never print; they call emit(...) so the UI can stream progress.
  * Anything derived from synthetic respondents carries "synthetic": True and is shown as such.
  * Report RELATIVE differences (lift vs control), not absolute support percentages.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable, Literal, TypedDict

# --------------------------------------------------------------------------- #
# Events (progress feed)
# --------------------------------------------------------------------------- #
EventKind = Literal["progress", "decision", "result", "warning", "spend"]


class Event(TypedDict, total=False):
    step: str            # watch | triage | research | analyze | improve | brief | learn
    kind: EventKind
    message: str         # one human-readable line; for decisions: "Claude decided X because Y"
    data: dict[str, Any] # optional structured payload
    ts: str


Emit = Callable[[Event], None]


def make_event(step: str, kind: EventKind, message: str, data: dict | None = None) -> Event:
    ev: Event = {"step": step, "kind": kind, "message": message,
                 "ts": datetime.now(timezone.utc).isoformat()}
    if data:
        ev["data"] = data
    return ev


def noop_emit(_: Event) -> None:
    return None


# --------------------------------------------------------------------------- #
# Watch
# --------------------------------------------------------------------------- #
class Signal(TypedDict, total=False):
    summary: str
    intensity: int          # 1-5
    direction: str          # negative | mixed | neutral | positive
    count: int              # news
    volume_multiple: float  # social


class FeedItem(TypedDict, total=False):
    id: str
    city: str
    proposal: dict          # title, summary, vote_date (YYYY-MM-DD|None), status
    signals: dict           # agenda/news/social -> Signal
    digest: str             # added by Watch: Claude's "what's happening" paragraph
    days_to_vote: int | None


class WatchResult(TypedDict):
    items: list[FeedItem]
    triggers_fired: list[dict]   # {item_id, trigger_text, condition}
    as_of: str


# --------------------------------------------------------------------------- #
# Triage
# --------------------------------------------------------------------------- #
Outcome = Literal["research_now", "light_research", "keep_monitoring"]


class Score(TypedDict):
    score: int       # 1-5
    evidence: str    # cited from the feed / company profile


class Condition(TypedDict, total=False):
    type: str        # one of config.TRIGGER_TYPES
    value: float


class Trigger(TypedDict):
    text: str
    condition: Condition


class Allocation(TypedDict, total=False):
    item_id: str
    city: str
    scores: dict[str, Score]      # impact, urgency, uncertainty
    decision_at_stake: str        # what the policy lead could do with the answer
    outcome: Outcome
    approved_usdc: float
    justification: str
    feasibility: str              # can research finish before the vote?
    recheck_trigger: Trigger | None   # required when outcome == keep_monitoring


class TriageResult(TypedDict):
    allocations: list[Allocation]   # ranked, most important first
    budget: dict                    # {available, allocated, remaining}
    summary: str


# --------------------------------------------------------------------------- #
# Research (messaging funnel)
# --------------------------------------------------------------------------- #
class Candidate(TypedDict, total=False):
    id: str                  # m01..., a01... (amendments), r01... (refined)
    kind: Literal["message", "amendment"]
    text: str
    dims: dict               # frame, messenger, evidence, ask
    parent_id: str | None    # set for refined candidates
    anchor: str | None       # control | negative_control | paraphrase_of:<id> | None


class RedTeamVerdict(TypedDict, total=False):
    candidate_id: str
    verdict: Literal["pass", "revise", "reject"]
    truthful: bool           # false => never tested; surfaced in UI as refused
    reasons: list[str]
    critiques: dict          # persona -> critique


class RespondentRecord(TypedDict, total=False):
    """Canonical parsed respondent (see flashpoint_parse.parse_panel_run)."""
    respondent_id: str
    persona: dict            # age_band, income_band, tenure (renter|owner), etc.
    segment_keys: dict       # {"tenure": "renter", "age": "25-34", "income": "100-150k"}
    baseline: int            # support 1-5 before any message
    exposures: list[str]     # candidate ids shown to this respondent, in order
    post: dict[str, int]     # candidate_id -> support 1-5 after that message
    credibility: dict[str, int]
    open_ended: dict[str, str]   # candidate_id -> "what bothered you"
    biggest_concern: str


class CandidateResult(TypedDict, total=False):
    candidate_id: str
    n: int
    lift_overall: float                 # mean(post - baseline) minus control's lift
    lift_by_segment: dict[str, float]   # "tenure=renter" -> lift
    backfire_share: float               # share of respondents whose support fell
    credibility: float
    above_noise_floor: bool


class RoundResult(TypedDict, total=False):
    n: int
    candidate_ids: list[str]
    results: dict[str, CandidateResult]
    anchors: dict                       # control_lift, negative_control_lift, noise_floor
    objections: list[dict]              # {theme, share, examples, candidate_ids}
    spend_usdc: float
    survey_id: str | None
    synthetic: bool


class ResearchResult(TypedDict, total=False):
    item_id: str
    city: str
    mode: str                           # full | light
    segments_defined: list[dict]        # from demographics
    candidates: list[Candidate]
    redteam: list[RedTeamVerdict]
    refused: list[dict]                 # {candidate_id, text, reason} -- shown in UI
    rounds: list[RoundResult]
    survey_brief: str
    spend_usdc: float
    synthetic: bool


# --------------------------------------------------------------------------- #
# Analyze / Improve / Recruit / Brief
# --------------------------------------------------------------------------- #
class AnalysisResult(TypedDict, total=False):
    baseline_support: dict              # {overall, by_segment}  (descriptive only)
    frame_by_segment: dict              # frame -> segment -> lift  (heatmap)
    ingredient_effects: dict            # dim -> value -> lift
    persuadable_segments: list[dict]    # {segment, why}
    top_objections: list[dict]          # top 3: {theme, share, examples}
    finalists: list[dict]               # {candidate_id, text, lift_overall, worst_segment, worst_segment_lift, why}
    noise_floor: float
    confidence_note: str
    synthetic: bool


class ImproveResult(TypedDict, total=False):
    target_objection: str
    amendments: list[Candidate]
    retest: RoundResult | None
    comparison: list[dict]              # {candidate_id, text, lift_overall, lift_by_segment}
    recommendation: dict                # {text, tradeoff, recommended_message_id, recommended_amendment_id}
    synthetic: bool


class RecruitmentPlan(TypedDict, total=False):
    status: Literal["awaiting_approval"]
    finalists: list[str]
    cohort_spec: dict                   # provider, country, us_state, age range, size, targeting caveats
    estimated_cost_usdc: float | None
    cost_basis: str                     # "docs example" | "quote" | "unknown"
    predictions: list[dict] | None      # optional pre-registered predictions
    caveats: list[str]


class BriefResult(TypedDict, total=False):
    alert_text: str
    deck_path: str | None               # .pptx path or None if not generated
    deck_status: str                    # generated | mock | skipped
    dashboard: dict                     # data for the UI
    synthetic: bool


class CityRun(TypedDict, total=False):
    item_id: str
    city: str
    watch_item: FeedItem
    allocation: Allocation
    research: ResearchResult | None
    analysis: AnalysisResult | None
    improve: ImproveResult | None
    recruitment: RecruitmentPlan | None
    brief: BriefResult | None
    events: list[Event]
    spend_usdc: float
    mock_mode: bool                     # True if Flashpoint data came from mocks
    llm_mock: bool                      # True if Claude calls were canned
    created_at: str


# --------------------------------------------------------------------------- #
# v2: sources, risk index, alerts, constituencies, entry points
# --------------------------------------------------------------------------- #
class SourceSignal(TypedDict, total=False):
    """One dated observation from a source (named to avoid clashing with `Signal` above).
    Every source adapter returns these; steps.sources.to_item_signals folds them into a FeedItem."""
    market: str              # feed item id
    kind: Literal["agenda", "news", "social"]
    date: str                # YYYY-MM-DD
    title: str
    url: str | None
    text: str
    volume: float | None     # news: story count; social: multiple of baseline
    intensity: int | None
    direction: str | None
    source: str              # "mock" | "legistar" | "news_rss" ...
    simulated: bool


class RiskScore(TypedDict, total=False):
    item_id: str
    city: str
    as_of: str
    score: int                      # 0-100 triage index (NOT a probability)
    tier: Literal["Critical", "High", "Watch", "Low"]
    delta: int | None               # vs the previous simulated day, if known
    prev_tier: str | None
    components: dict[str, float]    # points: stakes, stage, timing, momentum (sum == score)
    factors: dict[str, float]       # raw 0-1 factors: severity, exposure, stage, timing, momentum
    drivers: list[str]              # plain-language reasons, largest first
    label: str | None               # e.g. "high urgency, low stakes"
    why_not_next: str | None        # "why not Critical" near a boundary
    investigable: bool              # False for watchlist-only demo markets
    lat: float | None
    lon: float | None
    simulated: bool                 # always True in this demo


class Alert(TypedDict, total=False):
    id: str
    item_id: str
    city: str
    type: Literal["tier_change", "research_ready", "deadline_near"]
    priority: Literal["urgent", "high", "normal"]
    headline: str
    bullets: list[str]              # exactly 3
    do_now: str
    action: Literal["investigate", "approve_research", "open", "none"]
    status: Literal["new", "auto_investigate", "approval_needed", "investigating", "done", "dismissed"]
    cost_usdc: float | None         # for approval_needed
    sim_date: str                   # simulated date it fired
    dedup_key: str
    created_at: str
    simulated: bool


class Constituency(TypedDict, total=False):
    segment: str                    # "tenure=renter"
    label: str                      # "Renters"
    baseline: float | None
    movability: Literal["most movable", "movable", "somewhat", "hard to move"]
    best_lift: float
    best_candidate_id: str | None
    best_message: str
    best_frame: str | None
    top_concern: str
    concern_basis: str              # "segment" | "overall (segment-level concerns not coded)"
    noise_floor: float
    synthetic: bool


class EntryPoint(TypedDict, total=False):
    id: str
    kind: Literal["public_comment", "testimony", "office_meeting", "coalition", "data_offer"]
    title: str
    audience: str                   # a ROLE, never a named official
    when: str | None                # YYYY-MM-DD
    days_left: int | None
    ask: str
    why: str
    disclosure: str
    rank: int


# --------------------------------------------------------------------------- #
# Live mode: real public sources
# --------------------------------------------------------------------------- #
class RawDoc(TypedDict, total=False):
    """One raw document from a live source, before classification."""
    doc_id: str             # sha1(url or source+native_id)[:16]
    market: str             # live market key, e.g. "austin" (see sources.json)
    source: str             # "legistar" | "news_rss"
    kind: Literal["agenda", "news"]
    native_id: str | None   # e.g. Legistar MatterId / EventItemId
    published: str          # ISO date YYYY-MM-DD (UTC)
    title: str
    url: str
    text: str               # snippet/body, <= 2000 chars
    publisher: str | None
    meta: dict              # adapter-specific: event_date, body, matter_status, agenda_number, hints
    prefilter_pass: bool    # False: stored for counting, never classified or shown


class Classification(TypedDict, total=False):
    relevant: bool          # about STR regulation in THIS market
    market_match: bool      # about this market's jurisdiction (not another city)
    policy_type: Literal["ban", "cap", "moratorium", "licensing", "study", "tax", "enforcement", "other", "none"]
    stage: Literal["floated", "drafted", "hearing_scheduled", "on_agenda", "passed", "failed", "none"]
    vote_date: str | None   # YYYY-MM-DD if the doc states one
    stance: Literal["restrictive", "permissive", "neutral"]   # direction of the proposal vs STR hosts
    summary: str            # <= 25 words, factual
    confidence: float       # 0-1
    method: Literal["llm", "keyword"]
