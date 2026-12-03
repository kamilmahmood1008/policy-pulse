"""Research step 5: pure-code stats over respondent records (stdlib only) + objection clustering."""
from __future__ import annotations

import json
import re
from math import sqrt
from statistics import mean, variance

import config
import llm
from contracts import Candidate, CandidateResult, Emit, RespondentRecord, RoundResult, make_event

MIN_SEG_N = 3            # minimum respondents per side for a segment lift
MIN_NOISE_FLOOR = 0.05


def _norm_age(v: str) -> str | None:
    v = str(v)
    if v in ("18-34", "35-54", "55+"):
        return v
    m = re.search(r"\d+", v)
    if not m:
        return None
    n = int(m.group())
    return "18-34" if n < 35 else "35-54" if n < 55 else "55+"


def _norm_income(v: str) -> str | None:
    v = str(v).replace(",", "").replace("$", "")
    if v in ("<75k", "75-150k", "150k+"):
        return v
    m = re.search(r"\d+", v)
    if not m:
        return None
    n = int(m.group())
    n = n // 1000 if n >= 1000 else n
    return "<75k" if n < 75 else "75-150k" if n < 150 else "150k+"


def segments_of(rec: RespondentRecord) -> list[str]:
    """Segment keys ("dimension=value") a respondent belongs to, normalising band spellings."""
    sk = {**rec.get("persona", {}), **rec.get("segment_keys", {})}
    out = []
    tenure = sk.get("tenure")
    if tenure in ("renter", "owner"):
        out.append(f"tenure={tenure}")
    age = _norm_age(sk.get("age") or sk.get("age_band") or "")
    if age:
        out.append(f"age={age}")
    inc = _norm_income(sk.get("income") or sk.get("income_band") or "")
    if inc:
        out.append(f"income={inc}")
    return out


def _delta(rec: RespondentRecord, cid: str) -> float | None:
    """Change toward the MESSAGE's position. Mock records rate agreement with the message (sign +1).
    Real Flashpoint records rate support for the PROPOSAL, which the company's messages argue against,
    so their parser sets lift_sign = -1: less support for the cap counts as positive lift."""
    if cid in rec.get("post", {}) and rec.get("baseline") is not None:
        return rec.get("lift_sign", 1) * (rec["post"][cid] - rec["baseline"])
    return None


def _mean_delta(recs: list[RespondentRecord], cid: str) -> tuple[float | None, int]:
    ds = [d for r in recs if (d := _delta(r, cid)) is not None]
    return (mean(ds), len(ds)) if ds else (None, 0)


def lift(recs: list[RespondentRecord], cid: str, control: str = "c00") -> float | None:
    """mean(post-baseline | shown cid) - mean(post-baseline | shown control)."""
    a, _ = _mean_delta(recs, cid)
    b, _ = _mean_delta(recs, control)
    if a is None or b is None:
        return None
    return a - b


def _deltas(recs: list[RespondentRecord], cid: str) -> list[float]:
    return [d for r in recs if (d := _delta(r, cid)) is not None]


def _gap_se(recs: list[RespondentRecord], a: str, b: str) -> float:
    """Standard error of (mean delta of a) - (mean delta of b), independent-groups approximation.
    Both are control-relative lifts, so the control term cancels in the difference."""
    se2 = 0.0
    for cid in (a, b):
        d = _deltas(recs, cid)
        if len(d) >= 2:
            se2 += variance(d) / len(d)
    return sqrt(se2)


def compute_round(records: list[RespondentRecord], candidates: list[Candidate], round_n: int,
                  noise_floor: float | None = None) -> RoundResult:
    """Per-candidate lift (overall and by segment), backfire, credibility, and noise-floor flags.
    `noise_floor` overrides the computed one (use round 1's in later rounds that lack a paraphrase pair)."""
    ids = [c["id"] for c in candidates]
    seg_keys = sorted({k for r in records for k in segments_of(r)})
    by_seg = {k: [r for r in records if k in segments_of(r)] for k in seg_keys}
    results: dict[str, CandidateResult] = {}
    for cid in ids:
        shown = [r for r in records if cid in r.get("post", {})]
        lo = lift(records, cid)
        seg_lift = {}
        for k, recs in by_seg.items():
            la, na = _mean_delta(recs, cid)
            lb, nb = _mean_delta(recs, "c00")
            if la is not None and lb is not None and na >= MIN_SEG_N and nb >= MIN_SEG_N:
                seg_lift[k] = round(la - lb, 3)
        creds = [r["credibility"][cid] for r in shown if cid in r.get("credibility", {})]
        back = [1 for r in shown if (_delta(r, cid) or 0) < 0]
        results[cid] = {
            "candidate_id": cid, "n": len(shown),
            "lift_overall": round(lo, 3) if lo is not None else 0.0,
            "lift_by_segment": seg_lift,
            "backfire_share": round(len(back) / len(shown), 3) if shown else 0.0,
            "credibility": round(mean(creds), 2) if creds else None,   # None: not asked (short survey)
            "above_noise_floor": False,
        }
    computed = MIN_NOISE_FLOOR   # max(pair gap, 0.05, 2 x SE of the paraphrase-vs-parent gap)
    floor_se = 0.0
    for c in candidates:
        a = c.get("anchor") or ""
        if a.startswith("paraphrase_of:"):
            parent = a.split(":", 1)[1]
            if c["id"] in results and parent in results and results[c["id"]]["n"] and results[parent]["n"]:
                floor_se = _gap_se(records, c["id"], parent)
                computed = max(abs(results[c["id"]]["lift_overall"] - results[parent]["lift_overall"]),
                               MIN_NOISE_FLOOR, 2 * floor_se)
    floor = max(noise_floor, MIN_NOISE_FLOOR) if noise_floor is not None else computed
    for cid, r in results.items():
        r["above_noise_floor"] = cid != "c00" and abs(r["lift_overall"]) > floor
    ctrl_raw, _ = _mean_delta(records, "c00")
    bases = [r["baseline"] for r in records if r.get("baseline") is not None]
    base_seg = {k: round(mean([r["baseline"] for r in recs if r.get("baseline") is not None]), 3)
                for k, recs in by_seg.items() if any(r.get("baseline") is not None for r in recs)}
    anchors = {"baseline_support": {"overall": round(mean(bases), 3) if bases else 0.0, "by_segment": base_seg},
               "control_lift": 0.0,   # lift is relative to the control, so 0 by definition
               "control_raw_change": round(ctrl_raw, 3) if ctrl_raw is not None else None,
               "negative_control_lift": results.get("n00", {}).get("lift_overall"),
               "noise_floor": round(floor, 3),
               "noise_floor_se": round(floor_se, 3),
               "indicative": len(records) < 60}   # light runs (n<60) are indicative only
    return {"n": len(records), "candidate_ids": ids, "results": results, "anchors": anchors,
            "objections": [], "spend_usdc": 0.0, "survey_id": None, "synthetic": True}


def worst_segment(res: CandidateResult) -> tuple[str | None, float]:
    seg = res.get("lift_by_segment") or {}
    if not seg:
        return None, res.get("lift_overall", 0.0)
    k = min(seg, key=seg.get)
    return k, seg[k]


# --------------------------------------------------------------------------- objections
_THEME_KEYWORDS = {
    "Rent increases / housing affordability": ["rent", "afford", "housing cost", "price"],
    "Noise and neighborhood disruption": ["noise", "party", "parties", "loud", "neighbor", "trash", "parking"],
    "Owners' property rights": ["property rights", "my property", "own my", "homeowner", "my home", "my house"],
    "Enforcement cost and feasibility": ["enforce", "cost", "taxpayer", "staff", "fines"],
    "Fairness to small hosts": ["small host", "fair", "investor", "one unit", "mom and pop"],
    "Worker housing": ["worker", "teacher", "nurse", "workforce", "employee"],
}


def _keyword_cluster(texts: list[tuple[str, str]]) -> list[dict]:
    counts: dict[str, list] = {t: [0, [], set()] for t in _THEME_KEYWORDS}
    for cid, txt in texts:
        low = txt.lower()
        for theme, kws in _THEME_KEYWORDS.items():
            if any(k in low for k in kws):
                counts[theme][0] += 1
                if len(counts[theme][1]) < 3:
                    counts[theme][1].append(txt)
                counts[theme][2].add(cid)
    total = sum(v[0] for v in counts.values()) or 1
    out = [{"theme": t, "share": round(v[0] / total, 3), "share_basis": "coded_objections", "examples": v[1], "candidate_ids": sorted(v[2])}
           for t, v in counts.items() if v[0]]
    return sorted(out, key=lambda x: -x["share"])


def cluster_objections(records: list[RespondentRecord], emit: Emit = lambda e: None,
                       candidate_ids: list[str] | None = None) -> list[dict]:
    """Cluster open-ended answers into themes: [{theme, share, share_basis, examples, candidate_ids}] sorted by share.
    `share` is the share of coded objections (not of respondents)."""
    texts: list[tuple[str, str]] = []
    for r in records:
        for cid, t in r.get("open_ended", {}).items():
            if t and t.strip():
                texts.append((cid, t.strip()))
        if r.get("biggest_concern"):
            texts.append(("concern", r["biggest_concern"].strip()))
    if not texts:
        emit(make_event("research", "warning", "No open-ended answers to cluster"))
        return []
    sample = texts[:: max(1, len(texts) // 150)][:150]
    user = json.dumps({"answers": [{"candidate_id": c, "text": t} for c, t in sample],
                       "total_answers": len(texts)}, indent=1)
    try:
        out = llm.call_json("objections", llm.load_prompt("objections"), user, model=config.MODEL_MAIN, max_tokens=3000)
        themes = [dict(t) for t in out.get("themes", [])]
        valid = set(candidate_ids or [])
        for t in themes:
            if valid:
                t["candidate_ids"] = [c for c in t.get("candidate_ids", []) if c in valid]
        total = sum(t.get("share", 0) for t in themes) or 1.0
        for t in themes:
            t["share"] = round(t.get("share", 0) / total, 3)
        for t in themes:
            t["share_basis"] = "coded_objections"
        themes.sort(key=lambda t: -t["share"])
    except Exception as e:  # noqa: BLE001
        emit(make_event("research", "warning", f"Claude clustering failed ({e}); used keyword clustering instead"))
        themes = _keyword_cluster(texts)
    emit(make_event("research", "progress",
                    "Top objections (share of coded objections, not of respondents): " + "; ".join(f"{t['theme']} ({t['share']:.0%})" for t in themes[:3]),
                    {"objections": themes}))
    return themes
