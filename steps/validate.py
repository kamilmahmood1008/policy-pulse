"""VALIDATE step: take the messages that survived the synthetic panel to REAL people.

The agent writes a short survey for real respondents, asks Flashpoint (`panel recruit`, Prolific) for a quote,
and waits. Nothing is sent and nothing is paid until a person approves the quote on the approval card.

States (results/validation_<item_id>.json):
  draft     survey and cohort written; no quote yet (real mode: getting a quote costs Flashpoint fees)
  quoted    a quote is in; awaiting a person's approval
  launched  approved, confirmed and paid; the provider is recruiting
  failed    a call failed; the error is recorded and nothing is retried automatically

Mock mode (the default) gets a mock quote for $0 and "launches" without sending or paying anything; the
card says so. The real path (MOCK_MODE=0, ALLOW_PAID=1) spends only through flashpoint_ops, inside the ceiling.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import config
import flashpoint_client as fp
import flashpoint_ops
from contracts import Emit, make_event, noop_emit
from steps import learn

STEP = "validate"
US_STATES = {"TX": "Texas", "CO": "Colorado", "ME": "Maine", "NC": "North Carolina", "TN": "Tennessee",
             "LA": "Louisiana", "CA": "California", "OR": "Oregon"}
SCALE = ["Strongly oppose", "Somewhat oppose", "Neither support nor oppose", "Somewhat support", "Strongly support"]
BELIEVE = ["Not at all believable", "Slightly", "Moderately", "Very", "Extremely believable"]


def recruit_state(city: str | None) -> str | None:
    """'San Diego, CA' -> 'CA' (light-research runs have no recruitment plan to read it from)."""
    from steps.recruit import _state
    return _state(city or "")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def path_for(item_id: str) -> Path:
    return learn.RESULTS / f"validation_{item_id}.json"


def load(item_id: str) -> dict | None:
    p = path_for(item_id)
    try:
        return json.loads(p.read_text()) if p.exists() else None
    except (OSError, json.JSONDecodeError):
        return None


def save(v: dict) -> dict:
    learn.RESULTS.mkdir(parents=True, exist_ok=True)
    path_for(v["item_id"]).write_text(json.dumps(v, indent=2))
    return v


def _log(v: dict, status: str, note: str) -> None:
    v["status"] = status
    v.setdefault("history", []).append({"at": _now(), "status": status, "note": note})


def is_locked(v: dict) -> bool:
    """A real record viewed from simulated mode is read-only."""
    return v.get("mode") == "real" and fp.is_mock_mode()


def clear_mock() -> int:
    """Remove mock validation files (demo reset). Real ones, which may record a paid launch, are kept."""
    n = 0
    for p in learn.RESULTS.glob("validation_*.json"):
        try:
            if json.loads(p.read_text()).get("mode") == "mock":
                p.unlink()
                n += 1
        except (OSError, json.JSONDecodeError):
            continue
    return n


# --------------------------------------------------------------------------- #
# Budget
# --------------------------------------------------------------------------- #
def budget(v: dict | None = None) -> dict:
    """What a launch can be paid from. Real: the wallet ceiling minus actual spend. Mock: a simulated budget."""
    if fp.is_mock_mode() and (v or {}).get("mode") != "real":
        return {"available": config.MOCK_VALIDATION_BUDGET, "label": "Team validation budget (simulated)",
                "simulated": True}
    return {"available": round(config.TOTAL_SPEND_CEILING - fp.total_spend(), 2),
            "label": "Research wallet (USDC, left under the spend ceiling)", "simulated": False}


def launch_total(v: dict) -> float | None:
    q = v.get("quote") or {}
    return None if q.get("total_cost") is None else round(float(q["total_cost"]) + config.VALIDATION_LAUNCH_FEE, 2)


def can_launch(v: dict) -> tuple[bool, str]:
    """(ok, reason). The approve button is enabled only when ok."""
    if v.get("status") != "quoted":
        return False, "Needs a quote first." if v.get("status") == "draft" else f"Status is {v.get('status')}."
    q = v.get("quote") or {}
    if v.get("mode") == "real" and fp.is_mock_mode():
        return False, ("This is a real Flashpoint quote. Launching it needs live payments (MOCK_MODE=0, ALLOW_PAID=1); "
                       "the app is in simulated mode.")
    if q.get("feasible") is False:
        return False, "The provider says this cohort is not feasible. Change the size or targeting."
    total = launch_total(v)
    if total is None:
        return False, "The quote has no price. Get a new quote."
    b = budget(v)
    if total > b["available"] + 1e-9:
        return False, (f"Needs ${total:,.2f}; only ${b['available']:,.2f} is available "
                       f"({b['label'].lower()}). Choose a smaller cohort or add funds.")
    return True, ""


# --------------------------------------------------------------------------- #
# The survey for real people
# --------------------------------------------------------------------------- #
def _finalists(run: dict) -> list[dict]:
    an = run.get("analysis") or {}
    out = []
    for f in (an.get("finalists") or [])[:3]:
        out.append({"id": f["candidate_id"], "text": f.get("text", ""), "synthetic_lift": f.get("lift_overall"),
                    "worst_segment": f.get("worst_segment"), "why": f.get("why")})
    return out


def _control(run: dict) -> str:
    for c in (run.get("research") or {}).get("candidates") or []:
        if c.get("anchor") == "control" or c.get("id") == "c00":
            return c.get("text", "")
    p = (run.get("watch_item") or {}).get("proposal") or {}
    return f"{run.get('city', '')} is considering a proposal: {p.get('title', '')}. {p.get('summary', '')}".strip()


def questions(run: dict, finalists: list[dict]) -> list[dict]:
    """The real survey, question by question (shown on the card and sent to tool_survey as a brief).

    Labels match the synthetic survey (baseline, post_<id>, concern, d_*), so the same parser and analysis
    apply. Support is asked about the PROPOSAL, so a message works if support for the cap goes DOWN.
    """
    city = run.get("city", "the city")
    qs: list[dict] = [
        {"label": "intro", "type": "info", "text": (
            f"This 4-minute study is about a proposed rule on short-term rentals (like Airbnb) in {city}. "
            "You will read a few short statements written for this study. There are no right answers.")},
        {"label": "d_area", "type": "single", "text": "Where do you live?",
         "options": [f"{city.split(',')[0]} metro area", "Another city or town in the state", "A rural area in the state",
                     "Outside the state"]},
        {"label": "baseline", "type": "scale", "text": _control(run) + " How much do you support or oppose it?",
         "options": SCALE},
    ]
    for f in finalists:
        qs.append({"label": f"post_{f['id']}", "type": "scale", "block": f["id"],
                   "text": f"Statement: \"{f['text']}\" After reading this, how much do you support or oppose the proposal?",
                   "options": SCALE})
        qs.append({"label": f"cred_{f['id']}", "type": "scale", "block": f["id"],
                   "text": "How believable was that statement?", "options": BELIEVE})
    letters = [f"Statement {chr(65 + i)}: {f['text'][:70]}…" for i, f in enumerate(finalists)]
    qs += [
        {"label": "best_msg", "type": "single", "text": "Which statement was MOST convincing?", "options": letters},
        {"label": "worst_msg", "type": "single", "text": "Which statement was LEAST convincing?", "options": letters},
        {"label": "attn", "type": "single", "text": "To show you are reading, please choose \"Somewhat oppose\".",
         "options": SCALE},
        {"label": "concern", "type": "text",
         "text": "In a sentence or two: what is your biggest concern about short-term rentals where you live?"},
        {"label": "d_tenure", "type": "single", "text": "Do you rent or own your home?",
         "options": ["Rent", "Own", "Other"]},
        {"label": "d_age", "type": "single", "text": "Your age", "options": ["18-34", "35-54", "55+"]},
        {"label": "d_income", "type": "single", "text": "Household income",
         "options": ["Under $75k", "$75k-$150k", "Over $150k", "Prefer not to say"]},
        {"label": "debrief", "type": "info", "text": (
            "Thank you. The statements were written for this research and are not quotes from real people. The study "
            "is sponsored by an organization with an interest in short-term rental policy.")},
    ]
    return qs


def survey_brief(run: dict, qs: list[dict]) -> str:
    lines = [
        "Build a short survey for REAL respondents recruited through a panel provider. Build it only: do not publish, "
        "do not email anyone, do not recruit and do not charge anything.",
        "Use EXACTLY these question labels, wording and answer options, in this order. Randomize the order of the "
        "statement blocks (each block = the post_<id> question and the cred_<id> question that follows it) for every "
        "respondent. Mark 'attn' as an attention check (correct answer: Somewhat oppose).",
    ]
    for q in qs:
        opts = f" Options: {' | '.join(q['options'])}." if q.get("options") else ""
        lines.append(f"- [{q['label']}] ({q['type']}) {q['text']}{opts}")
    lines.append("Reply with the survey_id.")
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# State transitions
# --------------------------------------------------------------------------- #
def _reusable_survey_id(old: dict | None, finalists: list[dict]) -> str | None:
    """Keep an already-built (paid) survey when only the cohort size changes."""
    if not old or not (old.get("survey") or {}).get("survey_id"):
        return None
    if old.get("mode") != ("mock" if fp.is_mock_mode() else "real"):
        return None   # never send a mock survey_id to the real platform (or the reverse)
    if not fp.is_mock_mode() and str(old["survey"]["survey_id"]).startswith("mock-"):
        return None
    same = [f["id"] for f in old.get("finalists") or []] == [f["id"] for f in finalists]
    return old["survey"]["survey_id"] if same else None


def prepare(run: dict, emit: Emit = noop_emit, size: int | None = None) -> dict:
    """Write (or rewrite, for a new cohort size) the validation draft. Mock mode also gets a mock quote ($0).
    Never overwrites a launched validation."""
    item_id = run["item_id"]
    old = load(item_id)
    if old and old.get("status") == "launched":
        return old
    if old and old.get("mode") == "real" and fp.is_mock_mode():
        return old   # a real (paid) quote is never replaced by a simulated one
    finalists = _finalists(run)
    if not finalists:
        raise ValueError("no finalists to validate")
    plan = run.get("recruitment") or {}
    st = (plan.get("cohort_spec") or {}).get("us_state") or recruit_state(run.get("city")) or ""
    qs = questions(run, finalists)
    v = {
        "item_id": item_id, "city": run.get("city"), "mode": "mock" if fp.is_mock_mode() else "real",
        "created_at": _now(), "finalists": finalists,
        "cohort": {"provider": config.VALIDATION_PROVIDER, "country": "US", "us_state": US_STATES.get(st, st) or "US",
                   "age_min": 18, "size": int(size or (old or {}).get("cohort", {}).get("size")
                                            or config.VALIDATION_DEFAULT_SIZE),
                   "screeners": ["Lives in the metro area (asked, not targeted)", "Rent or own (asked)",
                                 "Attention check"]},
        "survey": {"questions": qs, "minutes": config.VALIDATION_MINUTES, "brief": survey_brief(run, qs),
                   "survey_id": _reusable_survey_id(old, finalists)},
        "quote": None, "launch": None, "predictions": plan.get("predictions"), "history": [],
        "prep_fees_usdc": config.VALIDATION_PREP_FEES,
    }
    _log(v, "draft", f"Survey for real people drafted: {len(finalists)} finalist messages, "
                     f"{sum(q['type'] != 'info' for q in qs)} questions.")
    emit(make_event(STEP, "decision",
                    f"Claude decided to test {', '.join(f['id'] for f in finalists)} on {v['cohort']['size']} real "
                    f"people in {v['cohort']['us_state']} before anyone says them in public; waiting for approval."))
    save(v)
    if fp.is_mock_mode():
        v = get_quote(item_id, emit)
    return v


def get_quote(item_id: str, emit: Emit = noop_emit, allow_paid: bool | None = None) -> dict:
    """Build the survey on Flashpoint and get a recruitment quote. Real mode: ~$1.00 in fees, no cohort bought."""
    v = load(item_id)
    if not v:
        raise ValueError(f"no validation draft for {item_id}")
    if v["status"] == "launched":
        return v
    c = v["cohort"]
    try:
        sid = str(v["survey"].get("survey_id") or "")
        if not fp.is_mock_mode() and sid.startswith("mock-"):
            v["survey"]["survey_id"] = None   # a mock id must never reach the real platform
        if not v["survey"].get("survey_id"):
            built = flashpoint_ops.build_survey(v["survey"]["brief"], emit, allow_paid=allow_paid)
            v["survey"]["survey_id"] = built["survey_id"]
        q = flashpoint_ops.recruit_quote(survey_id=v["survey"]["survey_id"], size=c["size"], us_state=c["us_state"],
                                         minutes=v["survey"]["minutes"], provider=c["provider"], emit=emit,
                                         allow_paid=allow_paid)
    except Exception as e:  # noqa: BLE001 - record and stop; paid calls are never retried here
        v["error"] = f"{type(e).__name__}: {str(e)[:300]}"
        _log(v, "failed", f"Quote failed: {v['error']}")
        return save(v)
    v["quote"], v["error"] = {**q, "quoted_at": _now()}, None
    tot = f"${q['total_cost']:,.2f}" if q.get("total_cost") is not None else "no price"
    _log(v, "quoted", f"{'Mock quote' if q.get('mock') else 'Flashpoint quote'}: {c['size']} completes, {tot}.")
    emit(make_event(STEP, "result", f"Recruitment quote: {c['size']} people via {c['provider']}, {tot}"))
    return save(v)


def approve_and_launch(item_id: str, approved_by: str, emit: Emit = noop_emit, allow_paid: bool | None = None) -> dict:
    """A person approved the quote: confirm, pay (capped at the quoted total) and launch. Mock: nothing is sent."""
    v = load(item_id)
    if not v:
        raise ValueError(f"no validation draft for {item_id}")
    ok, why = can_launch(v)
    if not ok:
        raise ValueError(why)
    q = v["quote"]
    v["approval"] = {"approved_at": _now(), "approved_by": approved_by, "approved_total_usdc": float(q["total_cost"]),
                     "size": v["cohort"]["size"]}
    try:
        res = flashpoint_ops.recruit_launch(survey_id=v["survey"]["survey_id"], conversation_id=q.get("conversation_id"),
                                            size=v["cohort"]["size"], approved_total=float(q["total_cost"]),
                                            provider=v["cohort"]["provider"], emit=emit, allow_paid=allow_paid)
    except Exception as e:  # noqa: BLE001
        v["error"] = f"{type(e).__name__}: {str(e)[:300]}"
        _log(v, "failed", f"Launch failed after approval: {v['error']}")
        return save(v)
    v["launch"] = {**res, "launched_at": _now(), "completes": 0, "target": v["cohort"]["size"]}
    note = ("MOCK launch: nothing was sent, no one was recruited, no money moved." if res.get("mock")
            else f"Sent to {v['cohort']['provider']}: paid ${res['paid_usdc']:.2f}; recruiting {v['cohort']['size']} people.")
    _log(v, "launched", note)
    emit(make_event(STEP, "result", note))
    return save(v)
