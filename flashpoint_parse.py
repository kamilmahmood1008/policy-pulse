"""Parse a Flashpoint panel run into canonical RespondentRecord dicts (contracts.RespondentRecord).

ASSUMPTIONS (the real return shape of panel `create_and_run` is UNDOCUMENTED; verify on the first
real call, whose raw response is cached in cache/):
  * The raw value is either the MCP wrapper (content[0].text JSON) or the already-unwrapped inner
    result. We unwrap defensively.
  * Somewhere inside there is a list of respondent dicts (under one of RESPONDENT_KEYS, or a
    list of dicts whose items carry a `data` dict). Per the docs each respondent has:
      `data`    : answers keyed by question label (see docs/build/WORKER_SPEC.md labels), string or number values
      `persona` : dict of demographics/psychographics
      `status`  : e.g. "completed"; respondents with a failed/incomplete status are dropped
      `panel_id`
  * Answer values may be bare ("4"), or a dict like {"answer": "4"} / {"value": 4}.
  * Support/credibility answers are parsed to ints 1-5 (first digit found, clipped).
  * Segment keys come from the survey's own d_tenure / d_age / d_income answers first, then fall
    back to persona fields (tenure/housing_status, age/age_band, income/income_band).
  * Exposure order = order in which post_/cred_/open_ labels first appear in `data`.

REAL PLATFORM (verified by the paid probe): panel `create_and_run` returns NO respondent answers, so
parse_panel_run only serves the MOCK round trip (mock_panel.records_to_raw) and hypothetical future
shapes. REAL answers come only from `parse_fetched_responses`, which reads the ```json array that a
second `tool_survey` call (brief + survey_id) puts in `result.final_text`.
"""
from __future__ import annotations

import json
import re
from typing import Any

RESPONDENT_KEYS = ("respondents", "responses", "results", "personas", "participants", "data")
BAD_STATUSES = {"failed", "error", "incomplete", "screened_out", "screened", "abandoned", "timeout"}
_LABEL = re.compile(r"^(post|cred|open)_(.+)$")


# --------------------------------------------------------------------------- #
# Generic helpers
# --------------------------------------------------------------------------- #
def find_key(obj: Any, names: tuple[str, ...] | str, _depth: int = 0) -> Any:
    """First value found for any of `names`, searching nested dicts/lists (depth-limited)."""
    if isinstance(names, str):
        names = (names,)
    if _depth > 6:
        return None
    if isinstance(obj, dict):
        for n in names:
            if obj.get(n) not in (None, ""):
                return obj[n]
        for v in obj.values():
            hit = find_key(v, names, _depth + 1)
            if hit is not None:
                return hit
    elif isinstance(obj, list):
        for v in obj:
            hit = find_key(v, names, _depth + 1)
            if hit is not None:
                return hit
    return None


def _inner(raw: Any) -> Any:
    from flashpoint_client import unwrap  # local import: avoids loading httpx/dotenv at import time
    return unwrap(raw)


def _find_respondents(obj: Any, _depth: int = 0) -> list[dict]:
    if _depth > 6:
        return []
    if isinstance(obj, list):
        if obj and all(isinstance(x, dict) for x in obj) and any("data" in x or "answers" in x for x in obj):
            return obj
        for v in obj:
            hit = _find_respondents(v, _depth + 1)
            if hit:
                return hit
    elif isinstance(obj, dict):
        for k in RESPONDENT_KEYS:
            v = obj.get(k)
            if isinstance(v, list) and v and all(isinstance(x, dict) for x in v):
                if any("data" in x or "answers" in x for x in v):
                    return v
        for v in obj.values():
            hit = _find_respondents(v, _depth + 1)
            if hit:
                return hit
    return []


def _scalar(v: Any) -> Any:
    if isinstance(v, dict):
        for k in ("answer", "value", "text", "response"):
            if k in v:
                return v[k]
    if isinstance(v, list) and len(v) == 1:
        return v[0]
    return v


def _int15(v: Any) -> int | None:
    v = _scalar(v)
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        n = int(round(v))
    else:
        m = re.search(r"\d+", str(v))
        if not m:
            return None
        n = int(m.group())
    return min(5, max(1, n))


def _text(v: Any) -> str:
    v = _scalar(v)
    return "" if v is None else str(v).strip()


# --------------------------------------------------------------------------- #
# Segment normalisation
# --------------------------------------------------------------------------- #
def norm_tenure(v: Any) -> str | None:
    s = _text(v).lower()
    if not s:
        return None
    if "rent" in s:
        return "renter"
    if "own" in s or "homeowner" in s or "mortgage" in s:
        return "owner"
    return None


def norm_age(v: Any) -> str | None:
    s = _text(v).lower().replace("–", "-").replace("—", "-")
    nums = [int(x) for x in re.findall(r"\d+", s)]
    if not nums:
        return None
    if len(nums) >= 2:
        a = (nums[0] + nums[1]) / 2
    elif "+" in s or "over" in s or "older" in s:
        a = nums[0] + 5
    elif "under" in s or s.startswith("<"):
        a = nums[0] - 1
    else:
        a = nums[0]
    return "18-34" if a < 35 else "35-54" if a < 55 else "55+"


def norm_income(v: Any) -> str | None:
    s = _text(v).lower().replace(",", "").replace("$", "")
    if s in ("<75k", "75-150k", "150k+"):
        return s
    vals = []
    for num, k in re.findall(r"(\d+(?:\.\d+)?)\s*(k?)", s):
        x = float(num)
        vals.append(x * 1000 if (k or x < 1000) else x)
    if not vals:
        return None
    if len(vals) >= 2:
        x = (vals[0] + vals[1]) / 2
    elif "under" in s or "less" in s or s.startswith("<"):
        x = vals[0] - 1
    elif "+" in s or "over" in s or "more" in s:
        x = vals[0] + 1
    else:
        x = vals[0]
    return "<75k" if x < 75_000 else "75-150k" if x < 150_000 else "150k+"


def derive_segment_keys(data: dict, persona: dict) -> dict:
    """segment_keys {"tenure","age","income"} from survey answers, falling back to persona."""
    def pick(label: str, *persona_keys: str) -> Any:
        if label in data:
            return data[label]
        for k in persona_keys:
            if k in persona:
                return persona[k]
        return None
    out = {
        "tenure": norm_tenure(pick("d_tenure", "tenure", "housing_status", "home_ownership")),
        "age": norm_age(pick("d_age", "age_band", "age", "age_group")),
        "income": norm_income(pick("d_income", "income_band", "income", "household_income")),
    }
    return {k: v for k, v in out.items() if v}


# --------------------------------------------------------------------------- #
# Main parser
# --------------------------------------------------------------------------- #
def parse_panel_run(raw: dict, candidates: list[dict] | None = None) -> list[dict]:
    """Convert a panel run result into a list of canonical RespondentRecord dicts.

    `candidates` (optional) restricts exposures to known candidate ids (plus c00).
    Respondents without a parseable baseline are skipped. Never raises on odd shapes.
    """
    known = {c["id"] for c in candidates} | {"c00"} if candidates else None
    records: list[dict] = []
    for i, r in enumerate(_find_respondents(_inner(raw))):
        status = str(r.get("status", "completed")).lower()
        if status in BAD_STATUSES:
            continue
        data = r.get("data") or r.get("answers") or {}
        if not isinstance(data, dict):
            continue
        data = {str(k).strip().lower() if str(k).lower() in ("baseline", "concern") else str(k).strip(): v
                for k, v in data.items()}
        baseline = _int15(data.get("baseline"))
        if baseline is None:
            continue
        persona = r.get("persona") if isinstance(r.get("persona"), dict) else {}
        post: dict[str, int] = {}
        cred: dict[str, int] = {}
        openq: dict[str, str] = {}
        exposures: list[str] = []
        for label, val in data.items():
            m = _LABEL.match(label)
            if not m:
                continue
            kind, cid = m.groups()
            if known is not None and cid not in known:
                continue
            if cid not in exposures:
                exposures.append(cid)
            if kind == "post":
                n = _int15(val)
                if n is not None:
                    post[cid] = n
            elif kind == "cred":
                n = _int15(val)
                if n is not None:
                    cred[cid] = n
            else:
                t = _text(val)
                if t:
                    openq[cid] = t
        exposures = [c for c in exposures if c in post]  # shown = has a post answer
        post = {c: post[c] for c in exposures}
        rid = r.get("respondent_id") or r.get("id") or r.get("persona_id") or f"resp-{i:03d}"
        records.append({
            "respondent_id": str(rid),
            "persona": persona,
            "segment_keys": derive_segment_keys(data, persona),
            "baseline": baseline,
            "exposures": exposures,
            "post": post,
            "credibility": {c: v for c, v in cred.items() if c in post},
            "open_ended": {c: t for c, t in openq.items() if c in post},
            "biggest_concern": _text(data.get("concern")),
        })
    return records


# --------------------------------------------------------------------------- #
# Fetched answers (the REAL path): tool_survey final_text -> records
# --------------------------------------------------------------------------- #
# Demographic answers come back as option INDEXES, in the option order of our brief
# (steps/survey.py states it explicitly). The build text in cache does not echo option text, so this
# order is ASSUMED, not verified; flashpoint_ops emits a warning about it on every real round.
OPTION_ORDER = {
    "d_tenure": {"1": "renter", "2": "owner"},
    "d_age": {"1": "18-34", "2": "35-54", "3": "55+"},
    "d_income": {"1": "<75k", "2": "75-150k", "3": "150k+"},
}
OPTION_ORDER_VERIFIED = False


def _final_text(obj: Any) -> str:
    """Pull `final_text` out of a tool_survey result (MCP wrapper, inner dict, or a bare string)."""
    if isinstance(obj, str):
        return obj
    inner = _inner(obj)
    if isinstance(inner, str):
        return inner
    ft = find_key(inner, ("final_text",))
    return ft if isinstance(ft, str) else ""


def extract_json_objects(text: str) -> tuple[list[dict], bool]:
    """Whole JSON objects from the first JSON array in `text` (fenced or not).

    Returns (objects, complete). If the array is truncated or malformed, keeps every whole object
    that parses and returns complete=False. Prose before/after the array is ignored.
    """
    m = re.search(r"```(?:json)?\s*(\[)", text)
    start = m.start(1) if m else text.find("[")
    if start < 0:
        return [], False
    dec = json.JSONDecoder()
    try:  # fast path: the whole array parses
        arr, _ = dec.raw_decode(text, start)
        if isinstance(arr, list):
            return [x for x in arr if isinstance(x, dict)], True
    except json.JSONDecodeError:
        pass
    objs: list[dict] = []
    i = start + 1
    while i < len(text):
        j = text.find("{", i)
        if j < 0:
            break
        try:
            obj, end = dec.raw_decode(text, j)
        except json.JSONDecodeError:
            break  # truncated mid-object: drop the partial respondent
        if isinstance(obj, dict):
            objs.append(obj)
        i = end
    return objs, False


def decode_option(label: str, value: Any) -> str | None:
    """Map an option index ("1") or a word to the canonical segment value; None if unmappable."""
    if value is None:
        return None
    key = str(value).strip()
    if key in OPTION_ORDER.get(label, {}):
        return OPTION_ORDER[label][key]
    if key.isdigit():
        return None  # an index outside the known options: never guess
    norm = {"d_tenure": norm_tenure, "d_age": norm_age, "d_income": norm_income}[label]
    return norm(value)


def parse_fetched_responses(result: Any, candidates: list[dict] | None = None,
                            warnings: list[str] | None = None) -> list[dict]:
    """Records from the answers-fetch `tool_survey` result (full result, inner dict or final_text).

    Each respondent is {"respondent_id", "answers": {label: value}}; values are strings, 1-5 scales
    are "1".."5", demographics are option indexes (see OPTION_ORDER). Exposures are the candidate ids
    that have a post_<id> answer (in the order they appear). Respondents without a baseline are
    skipped. Pass a list as `warnings` to receive human-readable parse warnings (partial array,
    skipped respondents, unmappable options, unverified option order). Never raises on odd shapes.
    """
    warn = warnings if warnings is not None else []
    objs, complete = extract_json_objects(_final_text(result))
    if not complete:
        warn.append(f"respondent array was truncated or malformed: kept {len(objs)} whole respondents")
    known = ({c["id"] for c in candidates} | {"c00"}) if candidates else None
    records: list[dict] = []
    skipped = unmapped = 0
    for i, r in enumerate(objs):
        answers = r.get("answers") if isinstance(r.get("answers"), dict) else r.get("data")
        if not isinstance(answers, dict):
            skipped += 1
            continue
        baseline = _int15(answers.get("baseline"))
        if baseline is None:
            skipped += 1
            continue
        post: dict[str, int] = {}
        cred: dict[str, int] = {}
        openq: dict[str, str] = {}
        order: list[str] = []
        for label, val in answers.items():
            m = _LABEL.match(str(label))
            if not m or val is None:
                continue
            kind, cid = m.groups()
            if known is not None and cid not in known:
                continue
            if kind == "post":
                n = _int15(val)
                if n is not None:
                    post[cid] = n
                    order.append(cid)
            elif kind == "cred":
                n = _int15(val)
                if n is not None:
                    cred[cid] = n
            else:
                t = _text(val)
                if t:
                    openq[cid] = t
        seg: dict[str, str] = {}
        for label, dim in (("d_tenure", "tenure"), ("d_age", "age"), ("d_income", "income")):
            v = decode_option(label, answers.get(label))
            if v:
                seg[dim] = v
            elif answers.get(label) not in (None, ""):
                unmapped += 1
        rid = r.get("respondent_id") or r.get("id") or f"resp-{i:03d}"
        records.append({
            "respondent_id": str(rid),
            "persona": dict(seg),
            "segment_keys": seg,
            "baseline": baseline,
            "exposures": order,
            "post": post,
            "credibility": {c: v for c, v in cred.items() if c in post},
            "open_ended": {c: t for c, t in openq.items() if c in post},
            "biggest_concern": _text(answers.get("concern")),
            # the real survey's scale is support for the PROPOSAL; messages argue against it (see stats._delta)
            "lift_sign": -1,
        })
    if skipped:
        warn.append(f"skipped {skipped} respondents without a usable baseline/answers")
    if unmapped:
        warn.append(f"{unmapped} demographic answers could not be mapped to a segment")
    if records and not OPTION_ORDER_VERIFIED:
        warn.append("demographic option order (d_tenure 1=renter 2=owner; d_age 1=18-34 2=35-54 3=55+; "
                    "d_income 1=<75k 2=75-150k 3=150k+) is taken from our brief and NOT verified against "
                    "the built survey")
    return records


# --------------------------------------------------------------------------- #
# Real-respondent recruitment (panel `recruit`). The MCP return shape is UNDOCUMENTED; the REST quote
# documents feasible, estimated_completes, estimated_days, cost_per_complete, total_cost, currency,
# warnings. We read those keys anywhere in the result, then a JSON object in the reply text, then
# fall back to regexes over the text. The raw reply is always kept by the caller.
# --------------------------------------------------------------------------- #
QUOTE_KEYS = ("feasible", "estimated_completes", "estimated_days", "cost_per_complete", "total_cost",
              "currency", "warnings", "conversation_id", "sample_size")


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = re.search(r"-?\d[\d,]*(?:\.\d+)?", str(v))
    return float(m.group(0).replace(",", "")) if m else None


def _first_json_object(text: str) -> dict:
    m = re.search(r"```(?:json)?\s*(\{)", text)
    start = m.start(1) if m else text.find("{")
    if start < 0:
        return {}
    try:
        obj, _ = json.JSONDecoder().raw_decode(text, start)
        return obj if isinstance(obj, dict) else {}
    except json.JSONDecodeError:
        return {}


def parse_recruit_quote(raw: Any) -> dict:
    """Quote fields from a panel `recruit` reply. Missing fields are None; `parsed` says how."""
    inner = _inner(raw)
    text = _final_text(raw) or (inner if isinstance(inner, str) else "")
    found = {k: find_key(inner, (k,)) for k in QUOTE_KEYS} if isinstance(inner, (dict, list)) else {}
    how = "fields"
    if found.get("cost_per_complete") is None and found.get("total_cost") is None and text:
        obj = _first_json_object(text)
        found = {k: find_key(obj, (k,)) for k in QUOTE_KEYS}
        how = "json_in_text"
        if found.get("cost_per_complete") is None and found.get("total_cost") is None:
            how = "text"
            per = re.search(r"\$\s?(\d+(?:\.\d+)?)\s*(?:per|/)\s*(?:complete|respondent|response)", text, re.I)
            tot = re.search(r"total(?:\s+cost)?[^$\d]{0,20}\$\s?(\d[\d,]*(?:\.\d+)?)", text, re.I)
            days = re.search(r"(\d+(?:\.\d+)?)\s*(?:business\s+)?days?", text, re.I)
            found = {"cost_per_complete": per.group(1) if per else None,
                     "total_cost": tot.group(1) if tot else None,
                     "estimated_days": days.group(1) if days else None}
    conv = find_key(inner, ("conversation_id", "conversationId")) if isinstance(inner, (dict, list)) else None
    warnings = found.get("warnings")
    if isinstance(warnings, str):
        warnings = [warnings]
    feasible = found.get("feasible")
    return {
        "cost_per_complete": _num(found.get("cost_per_complete")),
        "total_cost": _num(found.get("total_cost")),
        "estimated_days": _num(found.get("estimated_days")),
        "estimated_completes": _num(found.get("estimated_completes")),
        "feasible": feasible if isinstance(feasible, bool) else None,
        "currency": found.get("currency") or "USD",
        "warnings": [str(w) for w in (warnings or [])][:5],
        "conversation_id": found.get("conversation_id") or conv,
        "parsed": how,
        "reply_text": text[:1500],
    }


def parse_payment_intent(raw: Any) -> dict:
    """intent_id and amount from a recruit confirmation (x402_payment_required). Undocumented shape."""
    inner = _inner(raw)
    text = _final_text(raw) or (inner if isinstance(inner, str) else "")
    intent = find_key(inner, ("intent_id", "intentId", "payment_intent_id")) if isinstance(inner, (dict, list)) else None
    amount = find_key(inner, ("amount_usdc", "amount", "total_cost")) if isinstance(inner, (dict, list)) else None
    if not intent and text:
        m = re.search(r"intent[_\s-]?id[\"'\s:=]+([A-Za-z0-9_\-]{6,})", text, re.I)
        intent = m.group(1) if m else None
    return {"intent_id": str(intent) if intent else None, "amount": _num(amount), "reply_text": text[:1500]}
