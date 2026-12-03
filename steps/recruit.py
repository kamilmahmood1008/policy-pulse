"""RECRUIT step: a real-respondent validation PLAN. It never recruits or spends anything.

Also writes pre-registered predictions ONCE to results/predictions_<item_id>.json. Caveat: the
predictions largely restate the synthetic ranking; the added value is Claude's view of where a
synthetic panel is likely to be wrong. A file written from canned (mock) LLM output is archived, not
treated as binding, when a later real-LLM run wants to pre-register.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

import config
import llm
from contracts import Emit, RecruitmentPlan, make_event

STEP = "recruit"
RESULTS_DIR = Path(__file__).resolve().parent.parent / "results"
DOCS_COST_PER_COMPLETE = 2.45  # only datapoint in the docs: $2.45/complete for 200 completes
COHORT_SIZE = 40               # docs suggest 30-50 for calibration


def _state(city: str) -> str | None:
    m = re.search(r",\s*([A-Z]{2})\b", city or "")
    return m.group(1) if m else None


def predictions_path(item_id: str) -> Path:
    return RESULTS_DIR / f"predictions_{item_id}.json"


def _read_or_none(p: Path) -> dict | None:
    try:
        return json.loads(p.read_text())
    except (OSError, json.JSONDecodeError):
        return None


def write_predictions(research: dict, analysis: dict, emit: Emit) -> list[dict] | None:
    """Pre-register predictions once. Never overwrites a real file; returns the stored predictions."""
    item_id = research.get("item_id", "unknown")
    path = predictions_path(item_id)
    mock = config.llm_mock()
    existing = _read_or_none(path) if path.exists() else None
    if existing is not None:
        if existing.get("llm_mock") and not mock:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
            path.rename(path.with_name(f"predictions_{item_id}.mock-{stamp}.json"))
            emit(make_event(STEP, "warning", "Archived a predictions file made from canned output; writing a real one."))
        else:
            emit(make_event(STEP, "progress", f"Predictions already pre-registered at {existing.get('created_at')}; not rewriting."))
            return existing.get("predictions")
    finalists = analysis.get("finalists", [])
    if not finalists:
        return None
    payload = {"finalists": finalists, "noise_floor": analysis.get("noise_floor"),
               "frame_by_segment": analysis.get("frame_by_segment"), "city": research.get("city")}
    out = llm.call_json(STEP, llm.load_prompt("recruit"), json.dumps(payload, indent=1), model=config.MODEL_MAIN)
    preds = out.get("predictions", [])
    doc = {"item_id": item_id, "created_at": datetime.now(timezone.utc).isoformat(), "llm_mock": mock,
           "synthetic_basis": True, "predictions": preds,
           "caveat": out.get("caveat") or "Largely restates the synthetic ranking; made before any real data.",
           "note": "Pre-registered before any real-respondent data. Do not edit."}
    RESULTS_DIR.mkdir(exist_ok=True)
    try:
        with path.open("x") as f:      # "x" refuses to overwrite
            json.dump(doc, f, indent=2)
    except FileExistsError:
        return (_read_or_none(path) or {}).get("predictions")
    emit(make_event(STEP, "result", f"Pre-registered predictions for {len(preds)} finalists at {path.name}"))
    return preds


def make_plan(research: dict, analysis: dict, emit: Emit, *, write_preds: bool = True) -> RecruitmentPlan:
    finalists = [f["candidate_id"] for f in analysis.get("finalists", [])]
    city = research.get("city", "")
    state = _state(city)
    cost = round(DOCS_COST_PER_COMPLETE * COHORT_SIZE, 2)
    plan: RecruitmentPlan = {
        "status": "awaiting_approval",
        "finalists": finalists,
        "cohort_spec": {
            "provider": "prolific", "country": "US", "us_state": state, "age_range": [18, 75],
            "size": COHORT_SIZE, "size_range": [30, 50],
            "include": finalists + ["c00"],
            "targeting_caveats": ("Renter/owner targeting and city-level targeting were NOT found in the docs. "
                                  f"The cohort is state-level ({state}, not {city}); tenure would need a screener question."),
        },
        "estimated_cost_usdc": cost,
        "cost_basis": ("docs example: $2.45/complete for 200 completes, extrapolated linearly to "
                       f"{COHORT_SIZE} completes; real quote needed (panel recruit returns one)"),
        "predictions": None,
        "caveats": [
            "NOT run for the hackathon: nothing has been recruited and no money has been spent on real respondents.",
            "Real cohorts take 24-48 hours on Prolific, so results cannot arrive before the vote.",
            f"The estimate (~${cost:.0f}) is an extrapolation from one docs datapoint and may exceed the remaining budget; "
            "it needs a real quote and human approval.",
            "State-level targeting only; renter/owner split depends on a screener question and may need over-recruiting.",
            "Why this matters: the synthetic panel is uncalibrated; its composition assumes independence between demographics, "
            "tenure is not grounded in real tenure shares, and every synthetic respondent saw all messages in one fixed order "
            "(position effects possible). Real respondents are the check on all three.",
            "Planned analysis: compare the real ranking and segment lifts with the synthetic ones and report where they diverge.",
        ],
    }
    emit(make_event(STEP, "decision",
                    f"Claude decided to propose validating {', '.join(finalists) or 'no candidates'} with a {COHORT_SIZE}-person "
                    f"{state or ''} cohort because only a real cohort can confirm what the synthetic panel suggests; awaiting human approval."))
    if write_preds:
        try:
            plan["predictions"] = write_predictions(research, analysis, emit)
        except Exception as e:  # noqa: BLE001 - predictions are optional
            emit(make_event(STEP, "warning", f"Predictions skipped ({type(e).__name__}: {e})"))
    return plan
