"""Pure (Streamlit-free) view helpers for the Policy Pulse UI. Safe to import and unit-test anywhere.

`answer_view(city_run)` turns a CityRun dict into the plain-language "answer" the page shows:
the recommended message, the best compromise amendment with its trade-off, and chart rows per segment.
All lifts are SYNTHETIC shifts in support vs the neutral message, in points on a 1-5 scale.
"""
from __future__ import annotations

SEGMENT_ORDER = ["all", "tenure=renter", "tenure=owner", "age=18-34", "age=35-54", "age=55+",
                 "income=<75k", "income=75-150k", "income=150k+"]
ANCHOR_IDS = {"c00", "n00", "p01"}
SEG_NAMES = {"all": "All", "tenure=renter": "Renters", "tenure=owner": "Owners"}


def g(d, *keys, default=None):
    """Defensive nested get (dict keys and list indexes)."""
    for k in keys:
        if isinstance(d, dict):
            d = d.get(k)
        elif isinstance(d, list) and isinstance(k, int) and -len(d) <= k < len(d):
            d = d[k]
        else:
            return default
        if d is None:
            return default
    return d


def num(x, default=None):
    try:
        return float(x)
    except Exception:  # noqa: BLE001
        return default


def pts(x, default: str = "") -> str:
    """'+0.7 pts' (shift in support vs the neutral message, 1-5 scale)."""
    v = num(x)
    if v is None:
        return default
    v = round(v, 1)
    if v == 0:
        v = 0.0
    return f"{v:+.1f} pts" if v else "0.0 pts"


def seg_label(key: str) -> str:
    """Plain label for a segment key like 'tenure=renter' -> 'Renters', 'age=18-34' -> 'Age 18-34'."""
    key = str(key)
    if key in SEG_NAMES:
        return SEG_NAMES[key]
    if key.startswith("age="):
        return "Age " + key[4:]
    if key.startswith("income="):
        return "Income " + key[7:]
    return key.replace("=", " ")


def short_label(text: str, n: int = 8) -> str:
    words = str(text or "").replace("\n", " ").split()
    out = " ".join(words[:n])
    return out + ("..." if len(words) > n else "")


def first_sentence(text: str, limit: int = 170) -> str:
    t = str(text or "").strip().replace("\n", " ")
    cut = t.find(". ", 20)
    if cut > 0:
        t = t[: cut + 1]
    t = t.rstrip(";, ")
    return t if len(t) <= limit else t[: limit - 3].rstrip() + "..."


def candidate_index(run: dict) -> dict:
    idx: dict = {}
    for c in (g(run, "research", "candidates", default=[]) or []):
        if isinstance(c, dict) and c.get("id"):
            idx[c["id"]] = c
    for c in (g(run, "improve", "amendments", default=[]) or []):
        if isinstance(c, dict) and c.get("id"):
            idx.setdefault(c["id"], c)
    return idx


def amendment_ids(run: dict) -> set:
    return {c.get("id") for c in (g(run, "improve", "amendments", default=[]) or []) if isinstance(c, dict)}


def segment_options(run: dict) -> list[str]:
    """Segment keys present in the data, in a stable demo order ('all' first)."""
    seen = {"all"}
    for rd in (g(run, "research", "rounds", default=[]) or []):
        for r in (rd.get("results") or {}).values():
            seen.update((r.get("lift_by_segment") or {}).keys())
    for r in (g(run, "improve", "comparison", default=[]) or []):
        seen.update((r.get("lift_by_segment") or {}).keys())
    ordered = [s for s in SEGMENT_ORDER if s in seen]
    return ordered + sorted(s for s in seen if s not in SEGMENT_ORDER)


def lift_for(row: dict, segment: str = "all"):
    if not row:
        return None
    if segment in (None, "", "all"):
        return num(row.get("lift_overall"))
    return num((row.get("lift_by_segment") or {}).get(segment))


def _screen_results(run: dict) -> dict:
    """candidate_id -> result row, latest round wins (the screen + refine rounds, not the amendment retest)."""
    out: dict = {}
    for rd in (g(run, "research", "rounds", default=[]) or []):
        for cid, r in (rd.get("results") or {}).items():
            out[cid] = r
    return out


def _comparison_rows(run: dict) -> dict:
    return {r.get("candidate_id"): r for r in (g(run, "improve", "comparison", default=[]) or [])
            if isinstance(r, dict)}


def noise_floor(run: dict) -> float:
    nf = num(g(run, "analysis", "noise_floor"))
    if nf is None:
        nf = num(g(run, "research", "rounds", -1, "anchors", "noise_floor"), 0.05)
    return nf if nf is not None else 0.05


def refused_ids(run: dict) -> set:
    return {r.get("candidate_id") for r in (g(run, "research", "refused", default=[]) or [])}


def worst_segment(row: dict):
    """(segment_key, lift) of the lowest segment lift, excluding 'all'."""
    segs = {k: num(v) for k, v in (row.get("lift_by_segment") or {}).items() if num(v) is not None}
    if not segs:
        return None, None
    k = min(segs, key=segs.get)
    return k, segs[k]


def chart_rows(run: dict, segment: str = "all", top_messages: int = 6, top_amendments: int = 2) -> list[dict]:
    """Rows for the 'What moves support' chart for one segment. Refused messages never appear."""
    idx = candidate_index(run)
    amend = amendment_ids(run)
    res = _screen_results(run)
    comp = _comparison_rows(run)
    nf = noise_floor(run)
    refused = refused_ids(run)
    rows: list[dict] = []

    def add(cid, text, kind, lift):
        if lift is None:
            return
        above = abs(lift) > nf
        grp = {"control": "Reference", "negative_control": "Reference"}.get(
            kind, ("Amendment" if kind == "amendment" else "Message") if above else "Below noise floor")
        rows.append({"id": cid, "label": short_label(text), "text": text, "lift": round(lift, 3), "kind": kind,
                     "above_noise": above, "group": grp})

    msgs = []
    for cid, r in res.items():
        if cid in ANCHOR_IDS or cid in refused or cid in amend:
            continue
        v = lift_for(r, segment)
        if v is not None:
            msgs.append((v, cid))
    msgs.sort(reverse=True)
    for v, cid in msgs[:top_messages]:
        add(cid, g(idx, cid, "text", default=cid), "message", v)

    ams = [(lift_for(r, segment), cid) for cid, r in comp.items() if cid in amend]
    ams = sorted([(v, c) for v, c in ams if v is not None], reverse=True)
    for v, cid in ams[:top_amendments]:
        add(cid, g(idx, cid, "text", default=cid), "amendment", v)

    ctrl = g(idx, "c00", "text", default="")
    rows.append({"id": "c00", "label": "Neutral description (zero line)", "text": ctrl, "lift": 0.0,
                 "kind": "control", "above_noise": False, "group": "Reference"})
    if "n00" in res:
        v = lift_for(res["n00"], segment)
        if v is not None:
            rows.append({"id": "n00", "label": "Deliberately weak message", "text": g(idx, "n00", "text", default=""),
                         "lift": round(v, 3), "kind": "negative_control", "above_noise": abs(v) > nf,
                         "group": "Reference"})
    seen: dict = {}
    for r in rows:  # unique axis labels
        n = seen.get(r["label"], 0)
        seen[r["label"]] = n + 1
        if n:
            r["label"] += f" ({n + 1})"
    rows.sort(key=lambda r: r["lift"], reverse=True)
    return rows


def _best_message_id(run: dict):
    rec = g(run, "improve", "recommendation", default={}) or {}
    cid = rec.get("recommended_message_id")
    if cid:
        return cid
    return g(run, "analysis", "finalists", 0, "candidate_id")


def _tradeoff(run: dict, base_id, am_row: dict, comp: dict, nf: float):
    """(sentence, deltas, gain_overall) comparing the amendment with the message in the SAME retest round."""
    base = comp.get(base_id)
    if base is None:  # fixtures may retest a sibling message; use the first non-amendment, non-control row
        amend = amendment_ids(run)
        base = next((r for cid, r in comp.items() if cid not in amend and cid not in ANCHOR_IDS), None)
    if base is None or am_row is None:
        return "", {}, None
    deltas = {}
    for key, name in (("tenure=owner", "Owners"), ("tenure=renter", "Renters")):
        a, b = lift_for(am_row, key), lift_for(base, key)
        if a is not None and b is not None:
            deltas[name] = round(a - b, 3)
    gain = None
    a, b = lift_for(am_row), lift_for(base)
    if a is not None and b is not None:
        gain = round(a - b, 3)
    if deltas:
        sentence = ", ".join(f"{k.lower() if i else k} {pts(v)}" for i, (k, v) in enumerate(deltas.items()))
        sentence += " vs the message alone"
    elif gain is not None:
        sentence = f"Overall {pts(gain)} vs the message alone"
    else:
        sentence = ""
    return sentence, deltas, gain


def answer_view(run: dict | None, segment: str = "all") -> dict:
    """Plain-language answer for one CityRun. Never raises on missing keys."""
    run = run or {}
    idx = candidate_index(run)
    nf = noise_floor(run)
    segs = segment_options(run)
    view: dict = {"available": False, "recommended": None, "amendment": None, "tradeoff": "",
                  "noise_floor": nf, "segments": segs, "segment": segment,
                  "chart_rows": [], "chart_rows_by_segment": {}, "error": run.get("error"),
                  "retest_tested": False}
    fin = g(run, "analysis", "finalists", default=[]) or []
    res = _screen_results(run)
    mid = _best_message_id(run)
    if not mid and not fin:
        return view
    frow = next((f for f in fin if f.get("candidate_id") == mid), None) or (fin[0] if fin else {})
    row = res.get(mid) or frow or {}
    lift = num(frow.get("lift_overall"), lift_for(row))
    ws, wl = frow.get("worst_segment"), num(frow.get("worst_segment_lift"))
    if ws is None and row:
        ws, wl = worst_segment(row)
    text = g(idx, mid, "text") or frow.get("text") or ""
    reason = first_sentence(frow.get("why") or "")
    if ws is not None and wl is not None:
        worst = (f"Weakest group: {seg_label(ws).lower() if ws.startswith('tenure') else seg_label(ws)} "
                 f"at {pts(wl)}" + (", still positive." if wl > 0 else ", negative there."))
    else:
        worst = ""
    view["recommended"] = {"id": mid or frow.get("candidate_id"), "text": text, "lift": lift, "lift_label": pts(lift),
                           "worst_segment": ws, "worst_lift": wl, "worst_note": worst, "reason": reason,
                           "backfire_share": num(frow.get("backfire_share"))}
    view["available"] = bool(text)

    # Compromise amendment
    imp = run.get("improve") or {}
    rec = imp.get("recommendation") or {}
    comp = _comparison_rows(run)
    amend = amendment_ids(run)
    tested = bool(imp.get("retest")) and bool(comp) and rec.get("tested", True) is not False
    view["retest_tested"] = tested
    am_row = None
    am_id = rec.get("recommended_amendment_id")
    if am_id and am_id in comp:
        am_row = comp[am_id]
    else:
        cands = [(lift_for(r), cid) for cid, r in comp.items() if cid in amend and lift_for(r) is not None]
        if cands:
            am_id = max(cands)[1]
            am_row = comp[am_id]
        elif amend:
            am_id = rec.get("recommended_amendment_id") or sorted(amend)[0]
    if am_id:
        cand = idx.get(am_id, {})
        am_text = (cand.get("text") or (am_row or {}).get("text") or "")
        tradeoff, deltas, gain = ("", {}, None)
        if tested and am_row:
            tradeoff, deltas, gain = _tradeoff(run, mid, am_row, comp, nf)
        if not tested or not am_row:
            status, label = "not_tested", "NOT TESTED"
            expectation = cand.get("expected_tradeoff") or ""
            tradeoff = tradeoff or (f"Claude's expectation (untested): {expectation}" if expectation else "")
        elif gain is not None and gain <= nf:
            status, label = "not_clearly_better", "Not clearly better than the message alone"
        else:
            status, label = "better", "Beats the message alone"
        view["amendment"] = {"id": am_id, "text": am_text, "status": status, "status_label": label,
                             "lift": lift_for(am_row), "lift_label": pts(lift_for(am_row)),
                             "gain": gain, "deltas": deltas, "tradeoff": tradeoff,
                             "recommended": bool(rec.get("recommended_amendment_id")),
                             "expectation": cand.get("expected_tradeoff") or ""}
        view["tradeoff"] = tradeoff
    for s in segs:
        view["chart_rows_by_segment"][s] = chart_rows(run, s)
    view["chart_rows"] = view["chart_rows_by_segment"].get(segment) or chart_rows(run, segment)
    return view


def all_tested_rows(run: dict) -> list[dict]:
    """Table rows for every tested (non-refused) message and amendment."""
    idx = candidate_index(run)
    nf = noise_floor(run)
    refused = refused_ids(run)
    amend = amendment_ids(run)
    out = []
    items = [(cid, r, "Message") for cid, r in _screen_results(run).items() if cid not in ANCHOR_IDS]
    items += [(cid, r, "Amendment") for cid, r in _comparison_rows(run).items() if cid in amend]
    for cid, r, kind in items:
        if cid in refused:
            continue
        lift = lift_for(r)
        ws, wl = worst_segment(r)
        out.append({"Message": short_label(g(idx, cid, "text", default=cid), 14), "Type": kind,
                    "Shift vs neutral (pts)": None if lift is None else round(lift, 2),
                    "Weakest group": seg_label(ws) if ws else "",
                    "Weakest group shift (pts)": None if wl is None else round(wl, 2),
                    "Above noise floor?": "Yes" if lift is not None and abs(lift) > nf else "No"})
    out.sort(key=lambda r: (r["Shift vs neutral (pts)"] is None, -(r["Shift vs neutral (pts)"] or 0)))
    return out


STEPS = ["watch", "triage", "research", "analyze", "improve", "brief"]
STEP_MAP = {"recruit": "improve", "learn": "brief"}


def step_state(events: list[dict], finished: bool = False, error_step: str | None = None) -> dict:
    """Stepper state: {step: 'done'|'active'|'todo'|'failed'} from the events so far."""
    seen = [STEP_MAP.get(e.get("step"), e.get("step")) for e in events or []]
    seen = [s for s in seen if s in STEPS]
    cur = max((STEPS.index(s) for s in seen), default=-1)
    out = {}
    for i, s in enumerate(STEPS):
        if error_step and STEP_MAP.get(error_step, error_step) == s:
            out[s] = "failed"
        elif finished and not error_step:
            out[s] = "done"
        elif i < cur:
            out[s] = "done"
        elif i == cur:
            out[s] = "active"
        else:
            out[s] = "todo"
    return out
