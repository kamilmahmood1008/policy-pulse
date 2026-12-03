"""Hand-built ResearchResult for Austin (2 rounds), matching contracts.py. MOCK TEST DATA ONLY.

Planted effects: economic frame helps owners and hurts renters; housing frame the reverse;
local_control / fairness are robust; a local-host messenger beats the company everywhere.
Lift is relative to the neutral control c00 (positive = moves respondents toward the message's position).
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEGS = ["tenure=renter", "tenure=owner", "age=18-34", "age=35-54", "age=55+",
        "income=<75k", "income=75-150k", "income=150k+"]

# id, frame, messenger, evidence, ask, text
_M = [
    ("m01", "economic", "company", "number", "reject",
     "Hosthaven hosts in Austin earned about $44M last year, much of it spent at local restaurants, cleaners and shops. A 90-night cap would cut that income sharply. Tell the council to vote no on Item 14."),
    ("m02", "economic", "local_host", "story", "amend",
     "I rent my second home near Zilker to pay its mortgage. A 90-night cap would end that income. I ask the council to amend Item 14 so small local hosts are not forced out."),
    ("m03", "economic", "city_economist", "comparison", "study",
     "Other Texas cities that studied short-term rental income before acting found it supports thousands of local service jobs. Austin should study the economic effect of Item 14 before voting."),
    ("m04", "housing", "company", "number", "amend",
     "Short-term rentals are about 1 in 60 homes in Austin. Item 14 would not change rents on its own. Hosthaven supports rules that target the problem properties and asks the council to amend Item 14."),
    ("m05", "housing", "longtime_resident", "story", "reject",
     "I have rented in East Austin for 15 years and watched rents climb for many reasons. A rental cap alone will not bring them down. Please vote no on Item 14 and take on zoning and supply instead."),
    ("m06", "housing", "city_economist", "number", "study",
     "Housing researchers estimate that most short-term rental units would not return to the long-term market after a cap. Austin should measure how many before voting on Item 14."),
    ("m07", "local_control", "local_host", "story", "amend",
     "My neighbors know me and my guests. Rules written for absentee investors should not catch the family next door. Please amend Item 14 so enforcement targets bad actors, not local hosts."),
    ("m08", "local_control", "longtime_resident", "none", "study",
     "Austinites should decide how their neighborhoods work. Before a one-size cap, the council should hear from residents on every side of Item 14."),
    ("m09", "local_control", "company", "comparison", "amend",
     "Austin already requires every short-term rental to register. Other cities enforce rules with fees and complaint lines instead of hard caps. Hosthaven asks the council to amend Item 14 to match."),
    ("m10", "neighborhood", "longtime_resident", "story", "amend",
     "Noise and trash complaints are real, and a clear complaint line with fast fines handles them. A blanket 90-night cap also hits quiet hosts. Please amend Item 14."),
    ("m11", "neighborhood", "company", "none", "reject",
     "Hosthaven already bans parties and requires quiet hours. A cap punishes responsible hosts for the behavior of a few. We urge a no vote on Item 14."),
    ("m12", "fairness", "local_host", "number", "amend",
     "Owner-occupied rentals are exempt from Item 14, but hosts who rent a second home to keep up with costs are not. That is not fair. Please amend it to protect small local hosts."),
    ("m13", "fairness", "longtime_resident", "comparison", "study",
     "Other cities phase in limits and grandfather in registered hosts. Austin should consider a fairer transition before voting on Item 14."),
    ("m14", "fairness", "city_economist", "number", "amend",
     "A registration fee that funds enforcement can address complaints without a cap that removes about 2,400 listings' income. The council should amend Item 14 along those lines."),
]
_FR = {"economic": 0.10, "housing": 0.15, "local_control": 0.25, "neighborhood": 0.05, "fairness": 0.20}
_FR_T = {"economic": (-0.15, 0.20), "housing": (0.20, -0.15), "local_control": (0.05, 0.10),
         "neighborhood": (-0.05, 0.0), "fairness": (0.10, 0.05)}
_MS = {"local_host": 0.20, "longtime_resident": 0.15, "city_economist": 0.05, "company": -0.10}
_EV = {"number": 0.05, "story": 0.10, "comparison": 0.0, "none": -0.05}
_AS = {"reject": 0.0, "amend": 0.10, "study": 0.05}
_BASELINE = {"overall": 3.1, "by_segment": {
    "tenure=renter": 3.4, "tenure=owner": 2.5, "age=18-34": 3.3, "age=35-54": 3.0, "age=55+": 2.9,
    "income=<75k": 3.3, "income=75-150k": 3.1, "income=150k+": 2.8}}


def _cand(i: int, row: tuple) -> dict:
    cid, frame, mess, ev, ask, text = row
    return {"id": cid, "kind": "message", "text": text, "parent_id": None, "anchor": None,
            "dims": {"frame": frame, "messenger": mess, "evidence": ev, "ask": ask}}


def _lifts(i: int, row: tuple) -> tuple[float, dict]:
    _, frame, mess, ev, ask, _t = row
    jitter = ((i * 37) % 7 - 3) * 0.01
    base = _FR[frame] + _MS[mess] + _EV[ev] + _AS[ask] + jitter
    rt, ot = _FR_T[frame]
    renter, owner = base + rt, base + ot
    seg = {"tenure=renter": renter, "tenure=owner": owner,
           "age=18-34": base + (0.08 if frame == "housing" else -0.04),
           "age=35-54": base + 0.02,
           "age=55+": base + (0.06 if frame in ("local_control", "neighborhood") else 0.0),
           "income=<75k": base + (-0.10 if frame == "economic" else 0.03),
           "income=75-150k": base,
           "income=150k+": base + (0.05 if frame == "economic" else -0.02)}
    seg = {k: round(v, 2) for k, v in seg.items()}
    return round(0.55 * renter + 0.45 * owner, 2), seg


def _res(cid: str, n: int, overall: float, seg: dict, nf: float, cred: float, backfire: float) -> dict:
    return {"candidate_id": cid, "n": n, "lift_overall": overall, "lift_by_segment": seg,
            "backfire_share": backfire, "credibility": cred, "above_noise_floor": abs(overall) > nf}


def build_research_result() -> dict:
    cands = [_cand(i, r) for i, r in enumerate(_M)]
    anchors_c = [
        {"id": "c00", "kind": "message", "anchor": "control", "parent_id": None, "dims": {},
         "text": "The Austin City Council is considering Item 14, which would limit non-owner-occupied short-term rentals to 90 booked nights per year, with registration and fines."},
        {"id": "n00", "kind": "message", "anchor": "negative_control", "parent_id": None, "dims": {},
         "text": "Short-term rentals are a thing that exists in many cities, and some people have opinions about them."},
        {"id": "p01", "kind": "message", "anchor": "paraphrase_of:m03", "parent_id": "m03", "dims": dict(cands[2]["dims"]),
         "text": "Texas cities that looked at short-term rental income before acting found it sustains thousands of local service jobs. Austin should study the economic effect of Item 14 first."},
    ]
    results: dict = {}
    m3_lift = None
    for i, row in enumerate(_M):
        ov, seg = _lifts(i, row)
        if row[0] == "m03":
            m3_lift = ov
        results[row[0]] = _res(row[0], 28, ov, seg, 0.05, round(3.0 + ov, 1), round(max(0.05, 0.25 - ov / 2), 2))
    nf = max(0.05, round(abs(m3_lift - (m3_lift - 0.03)), 2))
    results["c00"] = _res("c00", 100, 0.0, {s: 0.0 for s in SEGS}, nf, 3.4, 0.20)
    results["n00"] = _res("n00", 27, -0.30, {s: -0.30 for s in SEGS}, nf, 2.1, 0.55)
    p_ov = round(m3_lift - 0.03, 2)
    results["p01"] = _res("p01", 28, p_ov, {s: round(v - 0.03, 2) for s, v in results["m03"]["lift_by_segment"].items()},
                          nf, results["m03"]["credibility"], results["m03"]["backfire_share"])
    for r in results.values():
        r["above_noise_floor"] = abs(r["lift_overall"]) > nf
    obj1 = [
        {"theme": "Cap would end income small local hosts need to pay their mortgage", "share": 0.31,
         "examples": ["I rent a room to pay my mortgage, a cap is my whole margin", "small owners get hit hardest"],
         "candidate_ids": ["m01", "m02", "m11"]},
        {"theme": "Rents and housing costs: skeptical that a company cares about affordability", "share": 0.27,
         "examples": ["You are a company that profits from rentals, why trust this", "this will not lower my rent"],
         "candidate_ids": ["m04", "m05", "m06"]},
        {"theme": "Noise, parties and disruption in residential streets", "share": 0.22,
         "examples": ["my neighbor's rental has parties every weekend", "strangers every night"],
         "candidate_ids": ["m10", "m11", "m07"]},
        {"theme": "Distrust of the messenger (company talking points)", "share": 0.14,
         "examples": ["sounds like an ad", "who is paying for this"], "candidate_ids": ["m01", "m09", "m04"]},
    ]
    r1 = {"n": 100, "candidate_ids": [c["id"] for c in cands + anchors_c], "results": results,
          "anchors": {"control_lift": 0.0, "negative_control_lift": -0.30, "noise_floor": nf,
                      "baseline_support": _BASELINE},
          "objections": obj1, "spend_usdc": 1.10, "survey_id": "mock-survey-r1", "synthetic": True}
    # Round 2: refined variants of the three strongest messages.
    top = sorted(((v["lift_overall"], k) for k, v in results.items() if k.startswith("m")), reverse=True)[:3]
    refined, r2res = [], {"c00": dict(results["c00"], n=60)}
    texts = {0: " This is about keeping local hosts housed, not about company profit.",
             1: " I would accept registration and a fee that pays for enforcement.",
             2: " Neighbors get a complaint line with fast fines."}
    for j, (ov, parent) in enumerate(top):
        pc = next(c for c in cands if c["id"] == parent)
        rid = f"r0{j + 1}"
        refined.append({"id": rid, "kind": "message", "parent_id": parent, "anchor": None,
                        "dims": dict(pc["dims"]), "text": pc["text"] + texts[j]})
        pseg = results[parent]["lift_by_segment"]
        seg = {k: round(v + 0.06 + (0.06 if k.startswith("income=<") or k == "tenure=renter" else 0.0), 2)
               for k, v in pseg.items()}
        r2res[rid] = _res(rid, 30, round(ov + 0.09, 2), seg, nf, results[parent]["credibility"] + 0.2, 0.10)
    for k, v in r2res.items():
        v["above_noise_floor"] = abs(v["lift_overall"]) > nf
    obj2 = [
        {"theme": "Cap would end income small local hosts need to pay their mortgage", "share": 0.26,
         "examples": ["still worried about small hosts", "what about people who depend on this"],
         "candidate_ids": ["r01", "r02", "r03"]},
        {"theme": "Noise, parties and disruption in residential streets", "share": 0.21,
         "examples": ["a complaint line is nice but who answers it"], "candidate_ids": ["r02", "r03"]},
        {"theme": "Rents and housing costs: skeptical that a company cares about affordability", "share": 0.18,
         "examples": ["still not convinced this helps renters"], "candidate_ids": ["r01"]},
    ]
    r2 = {"n": 60, "candidate_ids": ["c00"] + [c["id"] for c in refined], "results": r2res,
          "anchors": {"control_lift": 0.0, "negative_control_lift": None, "noise_floor": nf},
          "objections": obj2, "spend_usdc": 0.25, "survey_id": "mock-survey-r2", "synthetic": True}
    return {
        "item_id": "austin-str-cap", "city": "Austin, TX", "mode": "full",
        "segments_defined": [{"key": "tenure=renter", "dimension": "tenure", "value": "renter", "label": "tenure: renter", "share": 0.6},
                             {"key": "tenure=owner", "dimension": "tenure", "value": "owner", "label": "tenure: owner", "share": 0.4}],
        "candidates": anchors_c + cands + refined,
        "redteam": [{"candidate_id": c["id"], "verdict": "pass", "truthful": True, "reasons": [], "critiques": {}}
                    for c in cands],
        "refused": [{"candidate_id": "x01", "text": "The cap will not remove a single job in Austin.",
                     "reason": "Unsupported claim: misstates what a 90-night cap does to host income."},
                    {"candidate_id": "x02", "text": "Item 14 bans short-term rentals in Austin.",
                     "reason": "Misstates the policy: it caps non-owner-occupied rentals at 90 nights and exempts owner-occupied."}],
        "rounds": [r1, r2],
        "survey_brief": "(mock brief)", "spend_usdc": 1.35, "spend_planned_usdc": 3.2, "synthetic": True,
    }


def austin_item() -> dict:
    feed = json.loads((ROOT / "mock_feed.json").read_text())
    return next(i for i in feed["items"] if i["id"] == "austin-str-cap")


def austin_allocation(approved: float = 5.05, outcome: str = "research_now") -> dict:
    return {"item_id": "austin-str-cap", "city": "Austin, TX", "outcome": outcome, "approved_usdc": approved,
            "justification": "mock"}


if __name__ == "__main__":
    rr = build_research_result()
    for k, v in sorted(rr["rounds"][0]["results"].items(), key=lambda kv: -kv[1]["lift_overall"]):
        print(k, v["lift_overall"], v["lift_by_segment"]["tenure=renter"], v["lift_by_segment"]["tenure=owner"])
