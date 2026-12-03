"""The ONLY Flashpoint entry points the agent steps use (see docs/build/WORKER_SPEC.md).

  get_demographics(zip_code, emit, allow_paid)            -> dict (unwrapped inner result)
  run_survey_round(*, brief, candidates, n, ...)          -> {"records", "survey_id", "panel_id", ...}
  make_deck(*, title, data_context, instructions, ...)    -> {"path", "status", "spend_usdc"}

Mock mode (MOCK_MODE on, the default) never touches the network or spends anything.
Real mode needs MOCK_MODE=0 AND allow_paid (default: env ALLOW_PAID == "1").
Real-mode code paths are untested by design (no paid calls during the build), except the parser,
which is tested against the real cached probe responses.

A REAL survey round = THREE paid calls (verified by the probe): tool_survey build ($0.50) -> panel
create_and_run ($0.60, returns NO answers) -> tool_survey fetch ($0.50, answers as a ```json array
in result.final_text). config.ROUND_COST covers all three.
"""
from __future__ import annotations

import base64
import hashlib
import os
import re
from pathlib import Path
from typing import Any

import config
import flashpoint_client as fp
import flashpoint_parse
import mock_panel
from contracts import Emit, make_event, noop_emit

MOCK_BANNER = "MOCK / SYNTHETIC: illustrative data, not real survey results"


def _allow(allow_paid: bool | None) -> bool:
    return (os.getenv("ALLOW_PAID") == "1") if allow_paid is None else bool(allow_paid)


def _spend_event(emit: Emit, step: str, tool: str, before: float) -> float:
    spent = round(fp.total_spend() - before, 4)
    emit(make_event(step, "spend", f"Flashpoint {tool}: spent ${spent:.2f} USDC "
                    f"(total ${fp.total_spend():.2f})", {"tool": tool, "spend_usdc": spent,
                                                         "total_usdc": fp.total_spend()}))
    return spent


def _hash8(*parts: Any) -> str:
    return hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:8]


# --------------------------------------------------------------------------- #
# Demographics
# --------------------------------------------------------------------------- #
def get_demographics(zip_code: str, emit: Emit = noop_emit, allow_paid: bool | None = None) -> dict:
    """Return the unwrapped demographics dict (cache first; fixture in mock mode)."""
    allow = _allow(allow_paid) and not fp.is_mock_mode()
    before = fp.total_spend()
    raw = fp.call_tool("demographics", {"location": zip_code}, allow_paid=allow,
                       on_event=lambda s: emit(make_event("research", "progress", s)))
    if fp.total_spend() > before:
        _spend_event(emit, "research", "demographics", before)
    inner = fp.unwrap(raw)
    return inner if isinstance(inner, dict) else {"raw": inner}


# --------------------------------------------------------------------------- #
# Survey round
# --------------------------------------------------------------------------- #
def run_survey_round(*, brief: str, candidates: list[dict], n: int, context: str, objective: str,
                     emit: Emit = noop_emit, messages_per_respondent: int = 4, seed: int = 7,
                     allow_paid: bool | None = None) -> dict:
    """One survey + synthetic panel round. Mock mode simulates respondents with planted effects."""
    n = max(1, min(200, int(n)))
    if fp.is_mock_mode():
        emit(make_event("research", "progress",
                        f"MOCK_MODE: simulating {n} synthetic respondents (no Flashpoint call, $0.00)"))
        records = mock_panel.simulate_panel(candidates, n, seed=seed,
                                            messages_per_respondent=messages_per_respondent)
        tag = _hash8(brief, n, seed, [c["id"] for c in candidates])
        return {"records": records, "survey_id": f"mock-survey-{tag}", "panel_id": f"mock-panel-{tag}",
                "spend_usdc": 0.0, "synthetic": True, "mock": True}
    return _run_survey_round_real(brief, candidates, n, context, objective, emit, _allow(allow_paid))


class EmptyRoundError(fp.FlashpointError):
    """The round was paid for but produced no usable data. Carries what was spent; no further calls."""

    def __init__(self, message: str, spend_usdc: float, survey_id: str | None = None,
                 panel_id: str | None = None):
        super().__init__(message)
        self.spend_usdc, self.survey_id, self.panel_id = spend_usdc, survey_id, panel_id


def fetch_brief(survey_id: str, panel_id: str, run_id: str, n: int) -> str:
    """Stable (cacheable) brief asking tool_survey for the raw respondent rows as one JSON array.

    The text is identical to the one used by the paid probe, so that probe's cached answer is reused.
    """
    return (
        f"Do not change the survey. For survey_id {survey_id}, scoped to panel_id={panel_id} and run_id={run_id}, "
        f"retrieve the respondent-level responses for ALL {n} respondents (one row per respondent, one column per "
        "question label, using the exact labels: baseline, post_<id>, cred_<id>, open_<id>, concern, d_tenure, "
        "d_age, d_income, and rot if present). Do NOT summarize or aggregate. In your final answer, output the raw "
        "rows as a single JSON array of objects (one object per respondent: {\"respondent_id\": ..., \"answers\": "
        "{label: value}}), complete and untruncated. If the full table cannot fit, output as many whole respondents "
        "as fit and say how many."
    )


FETCH_BATCH = 50   # above this many respondents, answers are fetched in batches (one paid call each)


def fetch_brief_batch(survey_id: str, panel_id: str, run_id: str, n: int, first: int, last: int) -> str:
    """Brief for one batch of respondents (rows first..last, 1-based, sorted by respondent_id).

    Per-message free-text answers (open_<id>) are left out to keep the reply small enough to finish
    inside the platform's 600 s limit; the single 'concern' free-text answer is kept for objections.
    """
    return (
        f"Do not change the survey. For survey_id {survey_id}, scoped to panel_id={panel_id} and run_id={run_id}, "
        f"sort the {n} respondents by respondent_id ascending and retrieve the respondent-level responses for "
        f"respondents number {first} to {last} only (one row per respondent). Include ONLY these labels: "
        "baseline, every post_<id>, concern, d_tenure, d_age, d_income (and rot if present). Do NOT include "
        "open_<id> or cred_<id> answers. Do NOT summarize or aggregate. In your final answer, output the raw rows "
        "as a single JSON array of objects (one object per respondent: {\"respondent_id\": ..., \"answers\": "
        "{label: value}}), complete and untruncated."
    )


def _fetch_answers(survey_id, panel_id, run_id, n: int, candidates: list[dict], emit: Emit,
                   progress, warn) -> list[dict]:
    """Fetch and parse respondent rows: one call up to FETCH_BATCH respondents, else batches.
    A failed batch raises (failed calls are not charged); batches already fetched stay cached."""
    if n <= FETCH_BATCH:
        briefs = [fetch_brief(str(survey_id), str(panel_id), str(run_id), n)]
    else:
        briefs = [fetch_brief_batch(str(survey_id), str(panel_id), str(run_id), n, a, min(a + FETCH_BATCH - 1, n))
                  for a in range(1, n + 1, FETCH_BATCH)]
    records: dict[str, dict] = {}
    for i, b in enumerate(briefs, 1):
        if len(briefs) > 1:
            progress(f"fetching answers, batch {i} of {len(briefs)}")
        before = fp.total_spend()
        fetched = fp.call_tool("tool_survey", {"brief": b, "survey_id": survey_id}, allow_paid=True,
                               on_event=progress)
        _spend_event(emit, "research", "tool_survey", before)
        parse_warnings: list[str] = []
        for r in flashpoint_parse.parse_fetched_responses(fetched, candidates, warnings=parse_warnings):
            records.setdefault(r["respondent_id"], r)   # batches may overlap: keep the first copy
        for w in parse_warnings:
            if "NOT verified" not in w or i == len(briefs):
                warn(w)
    if len(briefs) > 1:
        progress(f"fetched {len(records)} unique respondents in {len(briefs)} batches "
                 "(per-message free text left out to fit the time limit)")
    return list(records.values())


def _run_scope(inner: Any) -> tuple[Any, Any]:
    """(panel_id, run_id) the answers are scoped to: run_result.result first (what the probe used)."""
    rr = flashpoint_parse.find_key(inner.get("run_result") if isinstance(inner, dict) else None, ("result",))
    rr = rr if isinstance(rr, dict) else {}
    panel_id = rr.get("panel_id") or flashpoint_parse.find_key(inner, ("panel_id", "panelId"))
    scope = rr.get("analytics_scope") if isinstance(rr.get("analytics_scope"), dict) else {}
    run_id = scope.get("run_id") or flashpoint_parse.find_key(inner, ("run_id", "runId"))
    return panel_id, run_id


def _run_survey_round_real(brief: str, candidates: list[dict], n: int, context: str, objective: str,
                           emit: Emit, allow: bool) -> dict:
    """build survey -> panel create_and_run -> fetch answers -> parse. Stops on any failure."""
    if not allow:
        raise fp.PaidCallNotAllowed(f"run_survey_round would spend ~${config.ROUND_COST:.2f} USDC; allow_paid is off")
    n = max(1, min(200, int(n)))
    build_args = {"brief": brief}
    if fp._read_cache("tool_survey", build_args) is None:
        spent_now = fp.total_spend()
        if spent_now + config.ROUND_COST > config.TOTAL_SPEND_CEILING + 1e-9:
            raise fp.SpendCeilingExceeded(
                f"a survey round costs ${config.ROUND_COST:.2f}; spend so far ${spent_now:.2f} would pass the "
                f"${config.TOTAL_SPEND_CEILING:.2f} ceiling. Nothing was paid.")
    start = fp.total_spend()
    progress = lambda s: emit(make_event("research", "progress", s))  # noqa: E731
    warnings: list[str] = []

    def warn(msg: str) -> None:
        warnings.append(msg)
        emit(make_event("research", "warning", msg))

    # 1. build the survey
    before = fp.total_spend()
    survey_raw = fp.call_tool("tool_survey", build_args, allow_paid=True, on_event=progress)
    _spend_event(emit, "research", "tool_survey", before)
    survey_id = flashpoint_parse.find_key(fp.unwrap(survey_raw), ("survey_id", "surveyId"))
    if not survey_id:
        raise fp.FlashpointError("tool_survey result had no survey_id; stopping before the panel run")

    # 2. run the synthetic panel (returns ids only, NO answers)
    before = fp.total_spend()
    panel_args = {"action": "create_and_run", "name": f"Policy Pulse {survey_id}"[:60],
                  "num_respondents": n, "research_objective": objective, "context": context,
                  "survey_id": survey_id}
    panel_raw = fp.call_tool("panel", panel_args, allow_paid=True, on_event=progress)
    _spend_event(emit, "research", "panel", before)
    inner = fp.unwrap(panel_raw)
    panel_id, run_id = _run_scope(inner)
    if not panel_id or not run_id:
        warn("panel run returned no panel_id/run_id; the answers fetch will not be scoped to this run")

    # 3. fetch the respondent rows with another tool_survey call
    records = _fetch_answers(survey_id, panel_id, run_id, n, candidates, emit, progress, warn)
    spent = round(fp.total_spend() - start, 4)

    sent = {c["id"] for c in candidates} - {"c00"}
    only_control = bool(records) and all(set(r["exposures"]) <= {"c00"} for r in records)
    if not records:
        warn(f"fetched answers contained no usable respondents; stopping. Spent ${spent:.2f} this round.")
        raise EmptyRoundError("fetched answers parsed to zero respondents", spent, str(survey_id),
                              str(panel_id) if panel_id else None)
    if sent and only_control:
        warn(f"every respondent answered only the control block although {len(sent)} other candidates were "
             f"sent (the platform skipped the message blocks); stopping. Spent ${spent:.2f} this round.")
        raise EmptyRoundError("respondents answered only the control block", spent, str(survey_id),
                              str(panel_id) if panel_id else None)
    if len(records) < n:
        warn(f"only {len(records)} of {n} respondents were parsed")
    return {"records": records, "survey_id": str(survey_id),
            "panel_id": str(panel_id) if panel_id else None, "run_id": str(run_id) if run_id else None,
            "spend_usdc": spent, "synthetic": True, "mock": False, "warnings": warnings}


# --------------------------------------------------------------------------- #
# Real-people validation (panel `recruit` through Prolific). Every call here is gated by a person's
# approval in the UI; steps/validate.py holds the state machine. Mock mode never spends or sends.
# --------------------------------------------------------------------------- #
def build_survey(brief: str, emit: Emit = noop_emit, allow_paid: bool | None = None, step: str = "validate") -> dict:
    """Build a survey from a brief ($0.50). Returns {"survey_id", "reply_text", "spend_usdc"}."""
    allow = _allow(allow_paid) and not fp.is_mock_mode()
    before = fp.total_spend()
    raw = fp.call_tool("tool_survey", {"brief": brief}, allow_paid=allow,
                       on_event=lambda s: emit(make_event(step, "progress", s)))
    spent = _spend_event(emit, step, "tool_survey", before) if fp.total_spend() > before else 0.0
    sid = flashpoint_parse.find_key(fp.unwrap(raw), ("survey_id", "surveyId"))
    if not sid:
        raise fp.FlashpointError("tool_survey returned no survey_id; stopping before any recruitment call")
    return {"survey_id": str(sid), "reply_text": flashpoint_parse._final_text(raw)[:1500], "spend_usdc": spent}


def quote_request(size: int, us_state: str, minutes: int, provider: str) -> str:
    return (f"QUOTE ONLY. Do not launch, publish, pay, email or charge anything. Quote a {provider} sample for this "
            f"survey: sample_size {int(size)} completes, country US, targeting us_state {us_state}, age_min 18. "
            f"Estimated length of interview about {int(minutes)} minutes. Report the quote as one JSON object with "
            "feasible, estimated_completes, estimated_days, cost_per_complete, total_cost, currency, warnings and "
            "conversation_id.")


def recruit_quote(*, survey_id: str, size: int, us_state: str, minutes: int, provider: str = "prolific",
                  emit: Emit = noop_emit, allow_paid: bool | None = None) -> dict:
    """Ask Flashpoint for a real-respondent quote (recruit fee $0.50; nothing is launched)."""
    allow = _allow(allow_paid) and not fp.is_mock_mode()
    args = {"action": "recruit", "survey_id": survey_id, "provider": provider,
            "request": quote_request(size, us_state, minutes, provider)}
    before = fp.total_spend()
    raw = fp.call_tool("panel", args, allow_paid=allow,
                       on_event=lambda s: emit(make_event("validate", "progress", s)))
    spent = _spend_event(emit, "validate", "panel recruit (quote)", before) if fp.total_spend() > before else 0.0
    q = flashpoint_parse.parse_recruit_quote(raw)
    if q["total_cost"] is None and q["cost_per_complete"] is not None:
        q["total_cost"] = round(q["cost_per_complete"] * size, 2)
    q.update({"provider": provider, "size": int(size), "spend_usdc": spent,
              "mock": bool(fp.unwrap(raw).get("_mock")) if isinstance(fp.unwrap(raw), dict) else False})
    return q


def recruit_launch(*, survey_id: str, conversation_id: str | None, size: int, approved_total: float,
                   provider: str = "prolific", emit: Emit = noop_emit, allow_paid: bool | None = None) -> dict:
    """Confirm the quoted recruitment, then pay the payment intent, capped at the approved total.

    Two calls: panel `recruit` confirm (fee $0.50) -> x402 payment intent -> payment_confirmation(intent_id)
    for at most `approved_total`. Stops at the first problem; nothing is retried.
    """
    allow = _allow(allow_paid) and not fp.is_mock_mode()
    if not fp.is_mock_mode() and not allow:
        raise fp.PaidCallNotAllowed("launching a real cohort needs allow_paid")
    if not conversation_id:
        raise fp.FlashpointError("the quote has no conversation_id, so it cannot be confirmed; get a new quote")
    progress = lambda s: emit(make_event("validate", "progress", s))  # noqa: E731
    args = {"action": "recruit", "survey_id": survey_id, "provider": provider, "conversation_id": conversation_id,
            "request": (f"confirm: launch exactly as quoted ({int(size)} completes), total ${approved_total:.2f}. "
                        "Do not change the sample or the price.")}
    before = fp.total_spend()
    raw = fp.call_tool("panel", args, allow_paid=allow, refresh=True, on_event=progress)
    if fp.total_spend() > before:
        _spend_event(emit, "validate", "panel recruit (confirm)", before)
    intent = flashpoint_parse.parse_payment_intent(raw)
    if not intent["intent_id"]:
        raise fp.FlashpointError("the confirmation returned no payment intent_id; nothing was paid for the cohort. "
                                 f"Reply: {intent['reply_text'][:200]}")
    if intent["amount"] is not None and intent["amount"] > approved_total + 0.01:
        raise fp.FlashpointError(f"the payment intent asks ${intent['amount']:.2f}, above the approved "
                                 f"${approved_total:.2f}; not paying")
    before = fp.total_spend()
    paid_raw = fp.call_tool("payment_confirmation", {"intent_id": intent["intent_id"]}, allow_paid=allow,
                            refresh=True, max_cost=approved_total, on_event=progress)
    paid = round(fp.total_spend() - before, 4)
    if paid:
        _spend_event(emit, "validate", "payment_confirmation", before)
    inner = fp.unwrap(paid_raw)
    return {"intent_id": intent["intent_id"], "paid_usdc": paid,
            "status": (inner.get("status") if isinstance(inner, dict) else None) or "launched",
            "reply_text": flashpoint_parse._final_text(paid_raw)[:1500],
            "mock": fp.is_mock_mode()}


# --------------------------------------------------------------------------- #
# Deck
# --------------------------------------------------------------------------- #
def _split_slides(data_context: str, instructions: str, max_content: int) -> list[tuple[str, list[str]]]:
    """Split text into (title, bullets) slides: markdown headers start a slide, long ones are chunked."""
    slides: list[tuple[str, list[str]]] = []
    title, bullets = "Overview", []

    def flush() -> None:
        nonlocal bullets
        for i in range(0, len(bullets), 6):
            t = title if i == 0 else f"{title} (cont.)"
            slides.append((t, bullets[i:i + 6]))
        bullets = []

    for line in (data_context or "").splitlines():
        line = line.strip()
        if not line:
            continue
        m = re.match(r"^#{1,4}\s+(.*)", line)
        if m:
            flush()
            title = m.group(1).strip()[:80]
        else:
            bullets.append(re.sub(r"^[-*•]\s+", "", line)[:300])
    flush()
    if instructions:
        slides.append(("Notes", [instructions.strip()[:300]]))
    return slides[:max_content]


def make_deck(*, title: str, data_context: str, instructions: str, out_path: str, max_slides: int = 10,
              emit: Emit = noop_emit, allow_paid: bool | None = None) -> dict:
    """Build a briefing deck. Mock mode builds a local .pptx (or .md fallback); real mode uses Flashpoint."""
    max_slides = max(2, min(30, int(max_slides)))
    if fp.is_mock_mode():
        return _make_deck_mock(title, data_context, instructions, out_path, max_slides, emit)
    if not _allow(allow_paid):
        raise fp.PaidCallNotAllowed("make_deck would spend ~$0.25 USDC; allow_paid is off")
    before = fp.total_spend()
    args = {"title": title, "data_context": data_context, "custom_instructions": instructions,
            "max_slides": max_slides}
    raw = fp.call_tool("presentation", args, allow_paid=True,
                       on_event=lambda s: emit(make_event("brief", "progress", s)))
    spent = _spend_event(emit, "brief", "presentation", before)
    inner = fp.unwrap(raw)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    b64 = flashpoint_parse.find_key(inner, ("pptx_base64",))
    url = flashpoint_parse.find_key(inner, ("download_url",))
    if b64:
        out.write_bytes(base64.b64decode(b64))
    elif url:
        import httpx
        r = httpx.get(url, timeout=fp.timeout_for("presentation"), follow_redirects=True)
        r.raise_for_status()
        out.write_bytes(r.content)
    else:
        emit(make_event("brief", "warning", "presentation returned no download_url or pptx_base64"))
        return {"path": None, "status": "skipped", "spend_usdc": spent}
    return {"path": str(out), "status": "generated", "spend_usdc": spent}


def _make_deck_mock(title: str, data_context: str, instructions: str, out_path: str, max_slides: int,
                    emit: Emit) -> dict:
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    slides = _split_slides(data_context, instructions, max_slides - 1)
    try:
        from pptx import Presentation
        from pptx.util import Pt
    except ImportError:
        md = out.with_suffix(".md")
        lines = [f"# {title}", f"_{MOCK_BANNER}_", ""]
        for t, bl in slides:
            lines += [f"## {t}", *[f"- {b}" for b in bl], ""]
        md.write_text("\n".join(lines))
        emit(make_event("brief", "warning", "python-pptx not installed: wrote a Markdown deck fallback "
                        f"at {md.name} (status skipped)"))
        return {"path": None, "status": "skipped", "spend_usdc": 0.0, "fallback_path": str(md)}

    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[0])
    s.shapes.title.text = title
    s.placeholders[1].text = MOCK_BANNER
    for t, bl in slides:
        s = prs.slides.add_slide(prs.slide_layouts[1])
        s.shapes.title.text = t
        tf = s.placeholders[1].text_frame
        for i, b in enumerate(bl + [MOCK_BANNER]):
            para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            para.text = b
            para.font.size = Pt(14 if i < len(bl) else 10)
    prs.save(str(out))
    emit(make_event("brief", "progress", f"Built mock deck ({len(prs.slides)} slides) at {out.name}"))
    return {"path": str(out), "status": "mock", "spend_usdc": 0.0}
