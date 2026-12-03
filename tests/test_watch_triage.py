"""Run: .venv/bin/python tests/test_watch_triage.py"""
import copy
import os
import sys
from pathlib import Path

os.environ["LLM_MOCK"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config  # noqa: E402
from steps import triage as T  # noqa: E402
from steps.watch import check_triggers, evaluate_trigger, run_watch  # noqa: E402

BUDGET = config.MOCK_VIRTUAL_BUDGET


def run(apply_later=False):
    ev = []
    w = run_watch(ev.append, apply_later_events=apply_later)
    return w, ev


def by_city(tr):
    return {a["city"]: a for a in tr["allocations"]}


def check_invariants(tr, budget, items):
    ids = {i["id"] for i in items}
    assert {a["item_id"] for a in tr["allocations"]} == ids
    total = 0
    for a in tr["allocations"]:
        assert a["outcome"] in T.OUTCOMES
        assert 0 <= a["approved_usdc"] <= config.PER_CITY_CAP
        total += a["approved_usdc"]
        for d in T.DIMS:
            assert 1 <= a["scores"][d]["score"] <= 5 and a["scores"][d]["evidence"]
        assert a["decision_at_stake"] and a["justification"] and a["feasibility"]
        if a["outcome"] == "keep_monitoring":
            assert a["approved_usdc"] == 0
            assert a["recheck_trigger"]["text"] and T._valid_condition(a["recheck_trigger"]["condition"])
        else:
            assert a["approved_usdc"] > 0
    assert total <= budget + 1e-9
    assert tr["budget"]["allocated"] == round(total, 2)


def test_watch():
    w, ev = run()
    assert w["as_of"] == "2026-12-02" and len(w["items"]) == 4
    d = {i["id"]: i["days_to_vote"] for i in w["items"]}
    assert d == {"austin-str-cap": 6, "denver-str-licensing": 35, "bar-harbor-moratorium": 3,
                 "asheville-str-study": None}, d
    assert all(i["digest"] for i in w["items"]) and w["triggers_fired"] == []
    assert sum(e["kind"] == "decision" for e in ev) == 4


def test_triage_mock():
    w, _ = run()
    ev = []
    tr = T.run_triage(w, BUDGET, ev.append)
    check_invariants(tr, BUDGET, w["items"])
    c = by_city(tr)
    assert c["Austin, TX"]["outcome"] == "research_now" and c["Austin, TX"]["approved_usdc"] == 5.05
    d = c["Denver, CO"]
    assert d["outcome"] == "keep_monitoring" and d["approved_usdc"] == 0
    assert d["recheck_trigger"]["condition"] == {"type": "vote_within_days", "value": 14}
    assert "budget" in d["justification"].lower() and "budget" in d["recheck_trigger"]["text"].lower()
    assert tr["budget"] == {"available": 6.0, "allocated": 5.05, "remaining": 0.95}, tr["budget"]
    assert "$5.05" in tr["summary"] and "$0.95" in tr["summary"]
    assert c["Bar Harbor, ME"]["outcome"] == "keep_monitoring"
    assert c["Asheville, NC"]["outcome"] == "keep_monitoring"
    assert c["Asheville, NC"]["recheck_trigger"]["condition"]["type"] == "draft_text_published"
    assert tr["allocations"][0]["city"] == "Austin, TX"
    j = c["Austin, TX"]["justification"]
    assert "2,400" in j and "6 days" in j and "14" in j and "3x" in j
    assert sum(e["kind"] == "decision" for e in ev) == 4
    assert all(e["message"].startswith("Claude decided") for e in ev if e["kind"] == "decision")


def test_budget_fit():
    w, _ = run()
    for budget in (6.0, 5.05, 4.0, 3.0, 2.35, 1.6, 1.5, 0.5, 0.0):
        tr = T.run_triage(w, budget, lambda e: None)
        check_invariants(tr, budget, w["items"])
    # the new cap includes the deck: research_now needs ROUND_COST*3 + DECK_COST
    assert by_city(T.run_triage(w, 5.05, lambda e: None))["Austin, TX"]["outcome"] == "research_now"
    assert by_city(T.run_triage(w, 5.04, lambda e: None))["Austin, TX"]["outcome"] == "light_research"
    tr = T.run_triage(w, 2.35, lambda e: None)
    assert by_city(tr)["Austin, TX"]["outcome"] == "light_research"
    assert by_city(tr)["Denver, CO"]["outcome"] == "keep_monitoring"
    tr = T.run_triage(w, 1.5, lambda e: None)
    assert by_city(tr)["Austin, TX"]["outcome"] == "keep_monitoring"
    # an under-asked research_now still reserves round + deck
    import llm
    raw = copy.deepcopy(llm._fixture("triage", None))
    raw["allocations"][0]["approved_usdc"] = 0.5
    orig = llm.call_json
    llm.call_json = lambda *a, **k: raw
    try:
        tr = T.run_triage(w, 6.0, lambda e: None)
    finally:
        llm.call_json = orig
    assert by_city(tr)["Austin, TX"]["approved_usdc"] >= config.ROUND_COST + config.DECK_COST


def test_real_mode_budget_honest_downgrade():
    """Real wallet: ceiling 4.00 minus 1.65 already spent = 2.35, which cannot fund the 5.05 Austin plan."""
    import agent
    import flashpoint_client as fp
    o_mock, o_spend, o_ceiling = fp.is_mock_mode, fp.total_spend, config.TOTAL_SPEND_CEILING
    fp.is_mock_mode, fp.total_spend = (lambda: False), (lambda: 1.65)
    config.TOTAL_SPEND_CEILING = 4.00   # the downgrade scenario (ceiling raised to $15 on 2026-12-02)
    try:
        assert agent.remaining_budget() == 2.35
        assert "real wallet" in agent.budget_label()
        w, _ = run()
        ev = []
        tr = T.run_triage(w, agent.remaining_budget(), ev.append, wallet=agent.budget_label())
    finally:
        fp.is_mock_mode, fp.total_spend = o_mock, o_spend
        config.TOTAL_SPEND_CEILING = o_ceiling
    check_invariants(tr, 2.35, w["items"])
    c = by_city(tr)
    assert c["Austin, TX"]["outcome"] == "light_research" and c["Austin, TX"]["approved_usdc"] == config.LIGHT_RESEARCH_BUDGET
    assert c["Denver, CO"]["outcome"] == "keep_monitoring"
    assert tr["budget"] == {"available": 2.35, "allocated": 1.6, "remaining": 0.75}, tr["budget"]
    assert "budget is the constraint" in tr["summary"].lower() and "$5.05" not in tr["summary"]
    assert "budget fit" in c["Austin, TX"]["justification"].lower()
    assert any("real wallet" in e["message"] for e in ev) and not any("virtual" in e["message"] for e in ev)
    # mock mode: virtual wallet, labelled as such
    assert agent.remaining_budget() == config.MOCK_VIRTUAL_BUDGET and "test wallet" in agent.budget_label()


def test_caps_enforced(monkeypatch_raw=None):
    w, _ = run()
    import llm
    raw = copy.deepcopy(llm._fixture("triage", None))
    raw["allocations"][0]["approved_usdc"] = 99
    raw["allocations"][0]["scores"]["impact"]["score"] = 9
    raw["allocations"][2]["recheck_trigger"] = {"text": "x", "condition": {"type": "bogus"}}
    orig = llm.call_json
    llm.call_json = lambda *a, **k: raw
    try:
        tr = T.run_triage(w, BUDGET, lambda e: None)
    finally:
        llm.call_json = orig
    check_invariants(tr, BUDGET, w["items"])
    assert by_city(tr)["Austin, TX"]["approved_usdc"] == config.PER_CITY_CAP


def test_fallback():
    w, _ = run()
    import llm
    orig = llm.call_json
    llm.call_json = lambda *a, **k: {"garbage": True}
    ev = []
    try:
        tr = T.run_triage(w, BUDGET, ev.append)
    finally:
        llm.call_json = orig
    check_invariants(tr, BUDGET, w["items"])
    c = by_city(tr)
    assert c["Austin, TX"]["outcome"] == "research_now"
    assert c["Denver, CO"]["outcome"] == "keep_monitoring" and c["Denver, CO"]["recheck_trigger"]
    assert c["Bar Harbor, ME"]["outcome"] == "keep_monitoring"
    assert c["Asheville, NC"]["outcome"] == "keep_monitoring"
    assert any(e["kind"] == "warning" for e in ev)


def test_evaluate_trigger():
    w, _ = run()
    it = {i["id"]: i for i in w["items"]}
    assert evaluate_trigger({"type": "vote_within_days", "value": 7}, it["austin-str-cap"])
    assert not evaluate_trigger({"type": "vote_within_days", "value": 7}, it["denver-str-licensing"])
    assert not evaluate_trigger({"type": "vote_within_days", "value": 7}, it["asheville-str-study"])
    assert evaluate_trigger({"type": "vote_date_set"}, it["denver-str-licensing"])
    assert not evaluate_trigger({"type": "vote_date_set"}, it["asheville-str-study"])
    assert not evaluate_trigger({"type": "draft_text_published"}, it["asheville-str-study"])
    assert evaluate_trigger({"type": "social_volume_multiple", "value": 3}, it["austin-str-cap"])
    assert not evaluate_trigger({"type": "social_volume_multiple", "value": 3}, it["bar-harbor-moratorium"])
    assert evaluate_trigger({"type": "news_count", "value": 10}, it["austin-str-cap"])
    assert not evaluate_trigger({"type": "nonsense"}, it["austin-str-cap"])


def test_triggers_fire_after_later_events():
    w, _ = run()
    tr = T.run_triage(w, BUDGET, lambda e: None)
    assert check_triggers(tr["allocations"], w["items"]) == []
    w2, _ = run(apply_later=True)
    assert {f["item_id"] for f in w2["triggers_fired"]} == {"asheville-str-study", "bar-harbor-moratorium"}
    fired = check_triggers(tr["allocations"], w2["items"])
    assert {f["item_id"] for f in fired} == {"asheville-str-study", "bar-harbor-moratorium"}, fired
    a = next(i for i in w2["items"] if i["id"] == "asheville-str-study")
    assert a["days_to_vote"] == 49 and a["proposal"]["vote_date"] == "2027-01-20"


def _tmp_learn():
    """Point steps.learn at a temp results dir; returns (tmp, restore_fn)."""
    import tempfile
    from steps import learn
    tmp = Path(tempfile.mkdtemp())
    old = (learn.RESULTS, learn.TRIAGE_FILE, learn.STATE_FILE)
    learn.RESULTS, learn.TRIAGE_FILE, learn.STATE_FILE = tmp, tmp / "triage.json", tmp / "state.json"

    def restore():
        learn.RESULTS, learn.TRIAGE_FILE, learn.STATE_FILE = old
    return tmp, restore


def test_apply_later_events_fires_on_first_call():
    import agent
    from steps import learn
    tmp, restore = _tmp_learn()
    try:
        agent._WATCH_CACHE.clear()
        agent.run_triage(lambda e: None)
        assert learn.load_state()["later_applied"] is False
        out = agent.apply_later_events(lambda e: None)          # FIRST call must already see the later events
        # v2: the demo starts on Dec 1 (Austin not yet on an agenda), so Austin's vote_date_set trigger fires too
        assert {f["item_id"] for f in out["fired"]} == {"asheville-str-study", "bar-harbor-moratorium",
                                                        "austin-str-cap"}, out["fired"]
        assert learn.load_state()["later_applied"] is True
        ash = next(i for i in agent.list_feed() if i["id"] == "asheville-str-study")
        assert ash["days_to_vote"] == 49
        # reset_demo: state + saved triage + watch cache cleared; next feed is the original one
        agent.reset_demo()
        assert not (tmp / "state.json").exists() and not (tmp / "triage.json").exists() and not agent._WATCH_CACHE
        ash = next(i for i in agent.list_feed() if i["id"] == "asheville-str-study")
        assert ash["days_to_vote"] is None
        assert learn.load_triage() is None
    finally:
        restore()
        agent._WATCH_CACHE.clear()


def test_run_city_partial_save_on_step_failure():
    import agent
    from steps import analyze, learn, research
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from fixtures_research_result import build_research_result
    tmp, restore = _tmp_learn()
    calls = {"research": 0}
    orig_r, orig_a = research.run_research, analyze.run_analysis

    def fake_research(item, alloc, emit):
        calls["research"] += 1
        r = build_research_result()
        r["spend_usdc"] = 0.0
        return r

    def boom(*a, **k):
        raise RuntimeError("analysis exploded")
    research.run_research, analyze.run_analysis = fake_research, boom
    try:
        agent._WATCH_CACHE.clear()
        learn.save_state({"as_of": "2026-12-02"})   # v2: the demo starts Dec 1; Austin is funded from Dec 2
        tri = agent.run_triage(lambda e: None)
        run = agent.run_city("austin-str-cap", lambda e: None, triage=tri)
        assert run["error"]["step"] == "analyze" and "exploded" in run["error"]["message"]
        assert run["research"] is not None and run["analysis"] is None and run["brief"] is None
        assert run["spend_planned_usdc"] == 3.2 and calls["research"] == 1   # research ran once, never retried
        saved = learn.load_city_run("austin-str-cap")
        assert saved["error"]["step"] == "analyze" and saved["research"]["item_id"] == "austin-str-cap"
        assert any(e["kind"] == "warning" and "analyze step failed" in e["message"] for e in saved["events"])
    finally:
        research.run_research, analyze.run_analysis = orig_r, orig_a
        restore()
        agent._WATCH_CACHE.clear()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
