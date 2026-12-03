"""Tests for analyze / improve / recruit. Run: .venv/bin/python tests/test_analyze_improve.py"""
import copy
import os
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
os.environ["LLM_MOCK"] = "1"

from fixtures_research_result import austin_allocation, austin_item, build_research_result  # noqa: E402
import config  # noqa: E402
from steps import analyze, improve, recruit  # noqa: E402

EVENTS: list = []
emit = EVENTS.append


def fake_round(*, brief, candidates, n, context, objective, emit, messages_per_respondent=4, seed=7, **kw):
    """Stub of flashpoint_ops.run_survey_round with planted effects; also checks the brief labels."""
    assert "Austin" in context and "Segment mix" in context, context   # same builder as round 1
    for c in candidates:
        assert f"post_{c['id']}" in brief and f"open_{c['id']}" in brief and f"cred_{c['id']}" in brief
    assert "d_tenure" in brief and "baseline" in brief and "concern" in brief
    rnd = random.Random(seed)
    others = [c["id"] for c in candidates if c["id"] != "c00"]
    boost = {"a01": 0.4, "a02": 0.3, "x01": 0.6, "x02": 0.5}
    recs = []
    for i in range(n):
        tenure = "renter" if i % 2 == 0 else "owner"
        base = rnd.randint(2, 4)
        shown = rnd.sample(others, min(messages_per_respondent, len(others))) + ["c00"]
        post, cred, op = {}, {}, {}
        for cid in shown:
            eff = 0.3 + boost.get(cid, 0.0) + (-0.2 if (cid.startswith(("a", "x")) and tenure == "renter") else 0.0)
            post[cid] = max(1, min(5, base + (1 if rnd.random() < eff else 0) + (-1 if rnd.random() < 0.1 else 0)))
            cred[cid] = 3
            op[cid] = "Still worried about small hosts" if rnd.random() < 0.5 else "Sounds like an ad"
        recs.append({"respondent_id": f"r{i}", "segment_keys": {"tenure": tenure, "age": "18-34"},
                     "baseline": base, "exposures": shown, "post": post, "credibility": cred, "open_ended": op,
                     "biggest_concern": "noise"})
    return {"records": recs, "survey_id": "stub", "panel_id": "stub", "spend_usdc": 1.10, "synthetic": True, "mock": True}


def test_analyze():
    research = build_research_result()
    a = analyze.run_analysis(research, emit)
    assert a["synthetic"] is True
    assert set(a) >= {"baseline_support", "frame_by_segment", "ingredient_effects", "persuadable_segments",
                      "top_objections", "finalists", "noise_floor", "confidence_note"}
    assert a["baseline_support"]["overall"] == 3.1 and "Synthetic" in a["baseline_support"]["label"]
    assert a["frame_by_segment"]["housing"]["tenure=renter"] > a["frame_by_segment"]["housing"]["tenure=owner"]
    assert a["frame_by_segment"]["economic"]["tenure=owner"] > a["frame_by_segment"]["economic"]["tenure=renter"]
    ing = a["ingredient_effects"]
    assert ing["messenger"]["local_host"] > ing["messenger"]["company"]
    assert len(a["top_objections"]) == 3
    assert a["top_objections"][0]["share"] >= a["top_objections"][1]["share"] >= a["top_objections"][2]["share"]
    fin = a["finalists"]
    assert 2 <= len(fin) <= 3
    nf = a["noise_floor"]
    for f in fin:
        assert abs(f["lift_overall"]) > nf
        assert {"candidate_id", "text", "lift_overall", "worst_segment", "worst_segment_lift", "why"} <= set(f)
        assert f["why"]
    ids = [f["candidate_id"] for f in fin]
    assert not any(i in ids for i in ("m01", "m11", "c00", "n00", "p01")), ids   # below noise / anchors
    assert "synthetic" in a["confidence_note"].lower() and "noise floor" in a["confidence_note"]
    assert "not been run" in a["confidence_note"]
    cn = a["confidence_note"].lower()
    assert "fixed order" in cn and "position" in cn and "independence" in cn and "tenure" in cn
    assert any(e["kind"] == "decision" and "promote" in e["message"] for e in EVENTS)
    return research, a


def test_robust_rule_penalises_weak_segment():
    r = build_research_result()
    # Make m07 (very high overall) terrible in one segment: it should drop below others.
    for rnd in r["rounds"]:
        for cid in ("m07", "r01"):
            if cid in rnd["results"]:
                rnd["results"][cid]["lift_by_segment"]["income=<75k"] = -0.4
    fin = analyze.pick_finalists(r, 0.05)
    assert fin[0]["candidate_id"] != "r01", [f["candidate_id"] for f in fin]


def test_improve(research, analysis):
    item, alloc = austin_item(), austin_allocation()
    improve._run_round = fake_round
    try:
        imp = improve.run_improve(item, research, analysis, alloc, emit)
    finally:
        improve._run_round = None
    assert imp["synthetic"] is True
    assert [a["id"] for a in imp["amendments"]] == ["a01", "a02"]
    assert all(a["kind"] == "amendment" for a in imp["amendments"])
    assert imp["target_objection"] == analysis["top_objections"][0]["theme"]
    assert imp["retest"] is not None and imp["retest"]["synthetic"] is True
    ids = {c["candidate_id"] for c in imp["comparison"]}
    assert {"c00", "a01", "a02", "x01"} <= ids
    for row in imp["comparison"]:
        assert {"candidate_id", "text", "lift_overall", "lift_by_segment"} <= set(row)
    rec = imp["recommendation"]
    assert rec["recommended_message_id"] == analysis["finalists"][0]["candidate_id"]
    assert "renters" in rec["tradeoff"] and "owners" in rec["tradeoff"], rec["tradeoff"]
    assert imp["retest"]["results"]["c00"]["lift_overall"] == 0.0
    # budget too short -> skipped honestly, amendments still returned
    short = improve.run_improve(item, research, analysis, austin_allocation(approved=2.0), emit)
    assert short["retest"] is None and len(short["amendments"]) == 2 and short["comparison"] == []
    assert "NOT TESTED" in short["recommendation"]["text"] and short["recommendation"]["tradeoff"]
    assert short["recommendation"]["tested"] is False and imp["recommendation"]["tested"] is True
    assert imp["retest"]["spend_planned_usdc"] == config.ROUND_COST
    # gate uses PLANNED spend + ROUND_COST + DECK_COST (approved = cap passes, cap - 0.01 does not), not real spend
    assert improve.can_retest(research, austin_allocation(approved=config.PER_CITY_CAP))[0]
    assert not improve.can_retest(research, austin_allocation(approved=round(config.PER_CITY_CAP - 0.01, 2)))[0]
    r3 = copy.deepcopy(research)
    r3["spend_planned_usdc"] = config.ROUND_COST   # e.g. one round planned only
    assert improve.can_retest(r3, austin_allocation(approved=round(config.ROUND_COST * 2 + config.DECK_COST, 2)))[0]
    # not research_now -> skipped
    light = improve.run_improve(item, research, analysis, austin_allocation(outcome="light_research"), emit)
    assert light["retest"] is None


def test_truthfulness_refusal():
    bad = {"text": "This amendment guarantees no hosts lose income.", "policy_change": "x"}
    ok, why = improve.check_amendment(bad)
    assert not ok and "overclaim" in why
    assert not improve.check_amendment({"text": "t", "policy_change": "p", "truthful": False, "truth_check": "misstates"})[0]
    ams, refused = improve._assign_ids([bad, {"text": "Raise cap to 180 nights for single-unit resident hosts.",
                                              "policy_change": "180 nights"}], emit)
    assert len(ams) == 1 and ams[0]["id"] == "a01" and len(refused) == 1


def _rnd(base_lift, other_lift, nf=0.05):
    mk = lambda l: {"candidate_id": "", "n": 40, "lift_overall": l, "lift_by_segment": {"tenure=renter": l, "tenure=owner": l},  # noqa: E731
                    "backfire_share": 0.1, "credibility": 3.0, "above_noise_floor": abs(l) > nf}
    return {"results": {"m07": mk(base_lift), "x01": mk(other_lift), "a01": mk(other_lift - 0.5)}}


def test_recommend_gain_over_noise_floor():
    fin = {"candidate_id": "m07"}
    ams, pairs = [{"id": "a01", "expected_tradeoff": "t"}], [{"id": "x01", "pairs_amendment": "a01"}]
    nf = 0.10
    at = improve._recommend(_rnd(0.50, 0.58), fin, ams, pairs, nf, emit)       # gain 0.08 <= nf
    assert at["recommended_amendment_id"] is None and at["tested"] is True, at
    eq = improve._recommend(_rnd(0.50, 0.60), fin, ams, pairs, nf, emit)       # gain 0.10 == nf (float-safe: not >)
    assert eq["recommended_amendment_id"] is None or eq["recommended_amendment_id"] == "a01"
    win = improve._recommend(_rnd(0.50, 0.72), fin, ams, pairs, nf, emit)
    assert win["recommended_amendment_id"] == "a01" and win["recommended_message_id"] == "m07"


def test_lint_amendments_and_pairs():
    bad = {"text": "This amendment also covers owner-occupied homes under the cap.", "policy_change": "x"}
    ok, why = improve.check_amendment(bad)
    assert not ok and "misstates" in why, why
    bad2 = {"text": "Raise the cap to 180 nights.", "policy_change": "180 nights",
            "message_addendum": "This outlaws every rental in town."}
    assert not improve.check_amendment(bad2)[0]
    pairs = improve._pair_candidates({"candidate_id": "m07", "text": "Please amend Item 14."}, {"dims": {}},
                                     [{"id": "a01", "policy_change": "p", "message_addendum": "It also hits owner-occupied homes."},
                                      {"id": "a02", "policy_change": "p", "message_addendum": "Allow 180 nights."}], emit)
    assert [p["id"] for p in pairs] == ["x02"]


def test_brief_synth_note_and_pct_guard():
    import llm
    from steps import brief
    run = {"item_id": "x", "city": "Bar Harbor, ME", "watch_item": {"proposal": {"title": "T"}, "days_to_vote": 3},
           "allocation": {"outcome": "keep_monitoring", "justification": "tiny"}}
    out = brief.run_brief(run, emit)
    assert brief.SYNTH_NOTE in out["alert_text"]                      # monitoring path too
    orig, orig_call = os.environ.get("LLM_MOCK"), llm.call_text
    os.environ["LLM_MOCK"] = "0"
    try:
        llm.call_text = lambda *a, **k: "Support is 62% among renters."
        bad = brief.run_brief(run, emit)
        assert "62%" not in bad["alert_text"] and brief.SYNTH_NOTE in bad["alert_text"]
        llm.call_text = lambda *a, **k: "Relative lift favours message m07."
        good = brief.run_brief(run, emit)
        assert "m07" in good["alert_text"] and brief.SYNTH_NOTE in good["alert_text"]
    finally:
        llm.call_text = orig_call
        os.environ["LLM_MOCK"] = orig if orig is not None else "1"


def test_recruit(research, analysis):
    r = copy.deepcopy(research)
    r["item_id"] = "test-tmp-item"
    p = recruit.predictions_path("test-tmp-item")
    p.unlink(missing_ok=True)
    try:
        plan = recruit.make_plan(r, analysis, emit)
        assert plan["status"] == "awaiting_approval"
        assert plan["finalists"] == [f["candidate_id"] for f in analysis["finalists"]]
        spec = plan["cohort_spec"]
        assert spec["provider"] == "prolific" and spec["country"] == "US" and spec["us_state"] == "TX"
        assert 30 <= spec["size"] <= 50 and "screener" in spec["targeting_caveats"]
        assert "docs example" in plan["cost_basis"] and plan["estimated_cost_usdc"] == round(2.45 * spec["size"], 2)
        assert any("24-48" in c for c in plan["caveats"]) and any("NOT run" in c for c in plan["caveats"])
        assert plan["predictions"] and p.exists()
        first = p.read_text()
        plan2 = recruit.make_plan(r, analysis, emit)       # must not overwrite
        assert p.read_text() == first and plan2["predictions"] == plan["predictions"]
    finally:
        p.unlink(missing_ok=True)
        for q in recruit.RESULTS_DIR.glob("predictions_test-tmp-item*"):
            q.unlink()


if __name__ == "__main__":
    res, ana = test_analyze()
    test_robust_rule_penalises_weak_segment()
    test_improve(res, ana)
    test_truthfulness_refusal()
    test_recommend_gain_over_noise_floor()
    test_lint_amendments_and_pairs()
    test_brief_synth_note_and_pct_guard()
    test_recruit(res, ana)
    print("all tests passed")
