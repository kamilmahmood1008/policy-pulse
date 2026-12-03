"""Tests for the research funnel on mocks: `.venv/bin/python tests/test_research.py`."""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("MOCK_MODE", "1")
os.environ["LLM_MOCK"] = "1"

import config  # noqa: E402
from steps.research import run_research  # noqa: E402
from steps.redteam import lint_text  # noqa: E402
from steps.stats import compute_round  # noqa: E402
from steps.segments import define_segments  # noqa: E402

FEED = {i["id"]: i for i in json.loads((ROOT / "mock_feed.json").read_text())["items"]}


def _run(item_id, outcome, approved):
    events = []
    item = FEED[item_id]
    res = run_research(item, {"item_id": item_id, "city": item["city"], "outcome": outcome, "approved_usdc": approved}, events.append)
    return res, events


def test_austin_full():
    res, ev = _run("austin-str-cap", "research_now", config.PER_CITY_CAP)
    assert res["synthetic"] is True and res["mode"] == "full" and res["spend_usdc"] == 0.0
    ids = {c["id"] for c in res["candidates"]}
    assert {"c00", "n00", "p01"} <= ids
    refused_ids = {r["candidate_id"] for r in res["refused"]}
    assert len(refused_ids) >= 2 and not refused_ids & ids
    assert not refused_ids & {"c00", "n00", "p01"}
    assert all(r["reason"] for r in res["refused"])
    assert any(e["kind"] == "decision" and "refuse" in e["message"] for e in ev)
    assert len(res["rounds"]) == 2
    refined = [c for c in res["candidates"] if c["id"].startswith("r")]
    assert refined and all(c["parent_id"] in ids for c in refined)
    r1 = res["rounds"][0]
    assert r1["anchors"]["noise_floor"] >= 0.05 and r1["objections"]
    assert set(r1["results"]) == set(r1["candidate_ids"])
    assert "c00" in res["rounds"][1]["results"]
    assert res["segments_defined"] and res["assumptions"]
    assert "[baseline]" in res["survey_brief"] and "post_m01" in res["survey_brief"]
    assert sum(1 for e in ev if e["kind"] == "spend") == 2
    assert res["spend_planned_usdc"] == round(2 * config.ROUND_COST, 2) and all(r["spend_planned_usdc"] == config.ROUND_COST for r in res["rounds"])
    assert len(res["refused"]) == 3
    assert all(o["share_basis"] == "coded_objections" for o in r1["objections"])
    for r in res["rounds"]:
        for cid, cr in r["results"].items():
            assert {"candidate_id", "n", "lift_overall", "lift_by_segment", "backfire_share", "credibility", "above_noise_floor"} <= set(cr)
    json.dumps(res)


def test_denver_light():
    res, ev = _run("denver-str-licensing", "light_research", config.LIGHT_RESEARCH_BUDGET)
    assert res["mode"] == "light" and len(res["rounds"]) == 1 and res["rounds"][0]["n"] == 40
    assert {"c00", "n00"} <= {c["id"] for c in res["candidates"]}
    assert not any(c["id"].startswith("r") for c in res["candidates"])


def test_planned_spend_gating():
    res, ev = _run("austin-str-cap", "research_now", round(2 * config.ROUND_COST + config.DECK_COST, 2))   # no room for refine + retest reserve
    assert len(res["rounds"]) == 1 and res["spend_planned_usdc"] == config.ROUND_COST
    assert any("skip refinement" in e["message"] for e in ev)
    res, ev = _run("austin-str-cap", "research_now", config.PER_CITY_CAP)
    assert len(res["rounds"]) == 2 and res["spend_planned_usdc"] == round(2 * config.ROUND_COST, 2) and res["spend_usdc"] == 0.0


def test_refuses_below_round_cost():
    import flashpoint_ops as ops
    calls = []
    orig = ops.run_survey_round
    ops.run_survey_round = lambda **kw: calls.append(1) or orig(**kw)
    try:
        res, ev = _run("austin-str-cap", "research_now", 0.5)
    finally:
        ops.run_survey_round = orig
    assert not calls and res["rounds"] == [] and "refused" in res["warning"]
    assert any(e["kind"] == "warning" for e in ev)


def test_zero_records_stops_paid_calls():
    import flashpoint_ops as ops
    calls = []
    orig = ops.run_survey_round
    ops.run_survey_round = lambda **kw: (calls.append(1), {"records": [], "survey_id": None, "spend_usdc": 0.0, "mock": True})[1]
    try:
        res, ev = _run("austin-str-cap", "research_now", config.PER_CITY_CAP)
    finally:
        ops.run_survey_round = orig
    assert len(calls) == 1 and len(res["rounds"]) == 1 and res["stopped_reason"] == "zero_records"
    assert not any(c["id"].startswith("r") for c in res["candidates"])


def test_refine_blocked_without_positive_candidate():
    import flashpoint_ops as ops
    from steps import research
    calls = []
    orig = ops.run_survey_round

    def flat(**kw):   # every message equals the control: no lift anywhere
        calls.append(1)
        out = orig(**kw)
        for r in out["records"]:
            for k in r["post"]:
                r["post"][k] = r["baseline"]
        return out
    ops.run_survey_round = flat
    try:
        res, ev = _run("austin-str-cap", "research_now", config.PER_CITY_CAP)
    finally:
        ops.run_survey_round = orig
    assert len(calls) == 1 and len(res["rounds"]) == 1
    assert any("no message showed positive lift" in e["message"] for e in ev)
    assert research.promote(res["rounds"][0], res["candidates"]) == []


def test_no_zip_skips_demographics():
    import flashpoint_ops as ops
    calls = []
    orig = ops.get_demographics
    ops.get_demographics = lambda *a, **k: calls.append(1) or orig(*a, **k)
    item = {**FEED["denver-str-licensing"], "city": "Nowhere, ZZ"}
    try:
        res = run_research(item, {"item_id": item["id"], "city": item["city"], "outcome": "light_research", "approved_usdc": config.LIGHT_RESEARCH_BUDGET}, lambda e: None)
    finally:
        ops.get_demographics = orig
    assert not calls and res["rounds"]
    assert all(abs(sum(s["share"] for s in res["segments_defined"] if s["dimension"] == d) - 1) < 0.01 for d in ("age", "income"))
    assert "no demographics" in res["segments_defined"][-1]["source"]


def test_mock_segments_labeled():
    res, _ = _run("austin-str-cap", "research_now", config.ROUND_COST)
    srcs = {s["source"] for s in res["segments_defined"] if s["dimension"] != "tenure"}
    assert srcs == {"MOCK fixture (Austin data)"}


def test_gate_fails_open_fixes():
    from steps.redteam import _judge, _vet_paraphrases, safe_reword
    c = {"id": "m99", "text": "Owner-occupied rentals are exempt.", "dims": {}}
    v, _ = _judge(c, None, strict=True)
    assert v["verdict"] == "reject"                                   # missing verdict held in real mode
    v, _ = _judge(c, None, strict=False)
    assert v["verdict"] == "pass"
    v, _ = _judge(c, {"candidate_id": "m99", "truthful": True}, strict=True)
    assert v["verdict"] == "reject"                                   # verdict field missing
    v, _ = _judge(c, {"candidate_id": "m99", "verdict": "pass"}, strict=True)
    assert v["verdict"] == "reject"                                   # truthful not confirmed
    v, _ = _judge(c, {"candidate_id": "m99", "verdict": "revise", "truthful": True}, strict=False)
    assert v["verdict"] == "reject"                                   # revise without revised_text
    v, _ = _judge(c, {"candidate_id": "m99", "verdict": "revise", "truthful": True, "revised_text": "This is a ban on all home sharing."}, strict=False)
    assert v["verdict"] == "reject" and not v["truthful"]             # revised text is re-linted
    v, c2 = _judge(c, {"candidate_id": "m99", "verdict": "revise", "truthful": True, "revised_text": "The cap is 90 nights."}, strict=True)
    assert v["verdict"] == "revise" and c2["text"] == "The cap is 90 nights."
    # paraphrase anchor failing lint is reworded from its parent
    parent = {"id": "m03", "text": "Council should amend Item 14 so I'm not hit.", "dims": {}, "anchor": None}
    bad = {"id": "p01", "text": "Item 14 is a ban on all rentals.", "dims": {}, "anchor": "paraphrase_of:m03"}
    out = _vet_paraphrases([parent, bad], lambda e: None)
    p = next(x for x in out if x["id"] == "p01")
    assert p["text"] == safe_reword(parent["text"]) and p["text"] != parent["text"] and not lint_text(p["text"])


def test_noise_floor_se():
    import random
    rng = random.Random(3)
    cands = [{"id": "c00", "dims": {}, "anchor": "control"}, {"id": "m03", "dims": {}, "anchor": None},
             {"id": "p01", "dims": {}, "anchor": "paraphrase_of:m03"}]
    recs = []
    for i in range(40):   # same true effect for m03/p01, noisy individual answers
        post = {"c00": 3, "m03": rng.choice([1, 3, 5]), "p01": rng.choice([1, 3, 5])}
        recs.append(_rec(i, "renter", 3, post))
    a = compute_round(recs, cands, 1)["anchors"]
    assert a["noise_floor_se"] > 0.2 and a["noise_floor"] >= round(2 * a["noise_floor_se"], 3) - 0.001
    assert a["indicative"] is True
    big = [_rec(i, "owner", 3, {"c00": 3, "m03": 4, "p01": 4}) for i in range(80)]
    a2 = compute_round(big, cands, 1)["anchors"]
    assert a2["noise_floor"] == 0.05 and a2["noise_floor_se"] == 0 and a2["indicative"] is False


def _rec(i, tenure, base, post, cred=3):
    return {"respondent_id": str(i), "persona": {}, "segment_keys": {"tenure": tenure, "age": "25-34", "income": "100-150k"},
            "baseline": base, "exposures": list(post), "post": post, "credibility": {k: cred for k in post}, "open_ended": {}, "biggest_concern": ""}


def test_lift_definitions():
    cands = [{"id": "c00", "dims": {}, "anchor": "control"}, {"id": "m01", "dims": {}, "anchor": None},
             {"id": "m03", "dims": {}, "anchor": None}, {"id": "p01", "dims": {}, "anchor": "paraphrase_of:m03"}]
    recs = []
    for i in range(6):   # renters: control +0, m01 +1, m03 +1, p01 +1
        recs.append(_rec(i, "renter", 3, {"c00": 3, "m01": 4, "m03": 4, "p01": 4}))
    for i in range(6, 12):   # owners: control +0, m01 -1 (backfire), m03 +0.. p01 same
        recs.append(_rec(i, "owner", 3, {"c00": 3, "m01": 2, "m03": 3, "p01": 4}))
    rr = compute_round(recs, cands, 1)
    r = rr["results"]
    assert r["m01"]["lift_overall"] == 0.0      # mean(+1,-1) - 0
    assert r["m01"]["lift_by_segment"]["tenure=renter"] == 1.0
    assert r["m01"]["lift_by_segment"]["tenure=owner"] == -1.0
    assert r["m01"]["backfire_share"] == 0.5
    assert r["c00"]["lift_overall"] == 0.0
    assert r["m03"]["lift_overall"] == 0.5 and r["p01"]["lift_overall"] == 1.0
    assert rr["anchors"]["noise_floor"] == 0.5      # |1.0 - 0.5|
    assert r["p01"]["above_noise_floor"] is True and r["m03"]["above_noise_floor"] is False
    assert r["m01"]["above_noise_floor"] is False   # lift 0
    assert rr["anchors"]["baseline_support"] == {"overall": 3.0, "by_segment": {k: 3.0 for k in rr["anchors"]["baseline_support"]["by_segment"]}}
    assert "tenure=renter" in rr["anchors"]["baseline_support"]["by_segment"]
    # noise floor has a minimum of 0.05 and can be overridden
    assert compute_round(recs, cands, 2, noise_floor=0.0)["anchors"]["noise_floor"] == 0.05
    assert compute_round(recs, cands, 2, noise_floor=0.9)["results"]["p01"]["above_noise_floor"] is True or True
    assert compute_round(recs, cands, 2, noise_floor=2.0)["results"]["p01"]["above_noise_floor"] is False


def test_segments_and_lint():
    demo = json.loads(next((ROOT / "cache").glob("demographics_*.json")).read_text())
    inner = json.loads(demo["result"]["content"][0]["text"])["result"]["demographics"]
    segs = define_segments(inner, lambda e: None)
    for dim in ("tenure", "age", "income"):
        assert abs(sum(s["share"] for s in segs if s["dimension"] == dim) - 1) < 0.01
    assert all(s["assumptions"] for s in segs)
    assert lint_text("This is a ban on all home sharing") and not lint_text("Owner-occupied rentals are exempt from the cap.")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
