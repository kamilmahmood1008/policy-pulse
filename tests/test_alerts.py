"""Alert engine + simulated clock tests. Run: .venv/bin/python tests/test_alerts.py"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from v2_helpers import ROOT, temp_results  # noqa: E402

import agent  # noqa: E402
import config  # noqa: E402
import flashpoint_client as fp  # noqa: E402
from steps import alerts as al  # noqa: E402
from steps import learn  # noqa: E402


def _spend_log() -> str:
    p = ROOT / "cache" / "spend_log.jsonl"
    return p.read_text() if p.exists() else ""


def test_story_day1_quiet_day2_austin_critical():
    with temp_results():
        agent.reset_demo()
        assert agent.current_as_of() == config.DEMO_START
        agent.portfolio_risk()
        t = agent.run_triage()
        assert {a["outcome"] for a in t["allocations"]} == {"keep_monitoring"}
        day1 = agent.list_alerts()
        assert [a["type"] for a in day1] == ["deadline_near"] and "Bar Harbor" in day1[0]["headline"]
        out = agent.advance_time(1)
        assert out["as_of"] == "2026-12-02"
        tc = [a for a in out["alerts"] if a["type"] == "tier_change"]
        assert len(tc) == 1 and tc[0]["item_id"] == "austin-str-cap" and tc[0]["priority"] == "urgent"
        assert tc[0]["status"] == "auto_investigate" and tc[0]["action"] == "investigate"
        assert len(tc[0]["bullets"]) == 3 and tc[0]["do_now"] and tc[0]["simulated"]
        assert not [a for a in out["alerts"] if a["item_id"] == "austin-str-cap" and a["type"] == "deadline_near"]
        assert any(f["item_id"] == "austin-str-cap" for f in out["fired"])
        by = {a["item_id"]: a for a in out["triage"]["allocations"]}
        assert by["austin-str-cap"]["outcome"] == "research_now"


def test_dedup_and_cooldown():
    with temp_results():
        agent.reset_demo()
        agent.advance_time(1)
        n = len(learn.load_alerts())
        # re-evaluating the same day adds nothing (dedup keys)
        risk = agent.portfolio_risk()
        again = al.evaluate(risk, agent.list_feed(), learn.load_triage(), agent.current_as_of(),
                            learn.load_alerts(), True)
        assert again == [] and len(learn.load_alerts()) == n
        # a second deadline alert for the same market on the same simulated day is held back by the cooldown
        existing = [{"item_id": "bar-harbor-moratorium", "type": "deadline_near", "sim_date": "2026-12-02",
                     "dedup_key": "bar-harbor-moratorium:deadline:7"}]
        r = [x for x in risk if x["item_id"] == "bar-harbor-moratorium"]
        assert al.evaluate(r, agent.list_feed(), learn.load_triage(), "2026-12-02", existing, True) == []
        # ... but fires on a later day when the bucket tightens
        out = al.evaluate(r, agent.list_feed(), learn.load_triage(), "2026-12-03", existing, True)
        assert [a["dedup_key"] for a in out] == ["bar-harbor-moratorium:deadline:3"]


def test_real_mode_needs_approval_and_spends_nothing():
    before = _spend_log()
    old = os.environ.get("MOCK_MODE")
    with temp_results():
        try:
            os.environ["MOCK_MODE"] = "0"
            assert not fp.is_mock_mode()
            agent.reset_demo()
            out = agent.advance_time(1)
            tc = [a for a in out["alerts"] if a["type"] == "tier_change"]
            if tc and tc[0]["action"] != "open":   # funded in real mode (depends on the real remaining budget)
                assert tc[0]["status"] == "approval_needed" and tc[0]["cost_usdc"] > 0
            # approval re-checks the ceiling at approval time
            saved = config.TOTAL_SPEND_CEILING
            try:
                config.TOTAL_SPEND_CEILING = fp.total_spend()        # nothing left
                fake = {"id": "al-x", "item_id": "austin-str-cap", "type": "tier_change", "cost_usdc": 5.05,
                        "status": "approval_needed", "dedup_key": "x"}
                learn.save_alerts(learn.load_alerts() + [fake])
                res = agent.approve_alert("al-x")
                assert res["ok"] is False and "left" in res["reason"]
            finally:
                config.TOTAL_SPEND_CEILING = saved
        finally:
            if old is None:
                os.environ.pop("MOCK_MODE", None)
            else:
                os.environ["MOCK_MODE"] = old
    assert _spend_log() == before, "alerts/advance_time must never spend"


def test_research_ready_from_saved_run():
    run = json.loads((ROOT / "fixtures" / "sample_city_run.json").read_text())
    a = al.research_ready(run, "2026-12-02")
    assert a["type"] == "research_ready" and len(a["bullets"]) == 3 and "synthetic" in a["headline"]
    assert al.research_ready({**run, "error": {"step": "x"}}, "2026-12-02") is None


def test_mock_mode_replays_real_run_for_free():
    before = _spend_log()
    run = json.loads((ROOT / "fixtures" / "sample_city_run.json").read_text())
    run.update({"mock_mode": False, "spend_usdc": 5.1})
    run.pop("error", None)
    import config
    old_replay, config.REPLAY_REAL = config.REPLAY_REAL, True   # replay is opt-in (REPLAY_REAL=1)
    try:
        _replay_case(run)
    finally:
        config.REPLAY_REAL = old_replay
    assert _spend_log() == before


def _replay_case(run):
    with temp_results() as tmp:
        (tmp / "real").mkdir()
        (tmp / "real" / "austin-str-cap.json").write_text(json.dumps(run))
        agent.reset_demo()
        agent.advance_time(1)
        seen = []
        out = agent.run_city("austin-str-cap", seen.append)
        assert out["replay_of_real_run"]["spend_usdc"] == 5.1 and out["spend_usdc"] == 0.0
        assert any("Replaying the real Flashpoint run" in e.get("message", "") for e in seen)
        assert learn.load_city_run("austin-str-cap")["replay_of_real_run"]
        assert any(a["type"] == "research_ready" for a in learn.load_alerts())


if __name__ == "__main__":
    for n, fn in list(globals().items()):
        if n.startswith("test_"):
            fn()
            print("ok", n)
    print("all alert tests passed")
