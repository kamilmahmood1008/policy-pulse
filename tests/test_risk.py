"""Risk index tests. Run: .venv/bin/python tests/test_risk.py"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from v2_helpers import ROOT  # noqa: E402

import config  # noqa: E402
from steps import risk  # noqa: E402
from steps.watch import run_watch  # noqa: E402

PROFILE = json.loads((ROOT / "company_profile.json").read_text())


def _scores(as_of):
    w = run_watch(lambda e: None, as_of=as_of)
    return {r["item_id"]: r for r in risk.score_portfolio(w["items"], as_of)}, w


def test_ranking_and_tiers_on_demo_days():
    d1, _ = _scores("2026-12-01")
    d2, _ = _scores("2026-12-02")
    assert d1["austin-str-cap"]["tier"] == "Watch" and d2["austin-str-cap"]["tier"] == "Critical"
    assert d2["austin-str-cap"]["score"] > d2["denver-str-licensing"]["score"] > d2["asheville-str-study"]["score"]
    assert d2["bar-harbor-moratorium"]["label"] == "high urgency, low stakes"
    assert d1["austin-str-cap"]["why_not_next"] and "High" in d1["austin-str-cap"]["why_not_next"]
    assert len(d2) == 8 and sum(not r["investigable"] for r in d2.values()) == 4
    for r in d2.values():
        assert abs(sum(r["components"].values()) - r["score"]) <= 1.0     # stacked bar sums to the score
        assert r["simulated"] is True and r["lat"] is not None


def test_monotone_in_each_factor():
    _, w = _scores("2026-12-02")
    base = next(i for i in w["items"] if i["id"] == "denver-str-licensing")
    s0 = risk.score_item(base, PROFILE, "2026-12-02")["score"]
    for change in (lambda i: i["proposal"].update(stage="on_agenda"),
                   lambda i: i["proposal"].update(type="ban"),
                   lambda i: i.update(days_to_vote=5),
                   lambda i: i["signals"]["social"].update(volume_multiple=4.0),
                   lambda i: i["signals"]["news"].update(count=15)):
        it = copy.deepcopy(base)
        change(it)
        assert risk.score_item(it, PROFILE, "2026-12-02")["score"] > s0


def test_tier_boundaries_and_factors():
    assert [risk.tier_for(x) for x in (0, 29, 30, 54, 55, 74, 75, 100)] == \
        ["Low", "Low", "Watch", "Watch", "High", "High", "Critical", "Critical"]
    assert risk.timing_factor(None) == 0.10 and risk.timing_factor(3) == 1.0 and risk.timing_factor(-1) == 0.0
    assert risk.exposure_factor(None) == 0.05 and risk.exposure_factor(1e9) == 1.0
    assert 0 < risk.exposure_factor(647500) < risk.exposure_factor(44_400_000)


def test_delta_vs_previous_day():
    w = run_watch(lambda e: None, as_of="2026-12-02")
    prev = {"austin-str-cap": {"score": 53, "tier": "Watch"}}
    r = {x["item_id"]: x for x in risk.score_portfolio(w["items"], "2026-12-02", prev_scores=prev)}
    assert r["austin-str-cap"]["delta"] == r["austin-str-cap"]["score"] - 53
    assert r["austin-str-cap"]["prev_tier"] == "Watch" and r["denver-str-licensing"]["delta"] is None


def test_sources_roundtrip():
    from steps import sources
    _, w = _scores("2026-12-02")
    item = next(i for i in w["items"] if i["id"] == "austin-str-cap")
    sig = sources.collect(item, "2026-12-02")
    assert {s["kind"] for s in sig} == {"agenda", "news", "social"} and all(s["simulated"] for s in sig)
    folded = sources.to_item_signals(sig)
    assert folded["social"]["volume_multiple"] == 3.0 and folded["news"]["count"] == 14
    try:
        sources.get_source("legistar")
        raise AssertionError("planned adapter must not pretend to exist")
    except NotImplementedError:
        pass


if __name__ == "__main__":
    for n, fn in list(globals().items()):
        if n.startswith("test_"):
            fn()
            print("ok", n)
    print("all risk tests passed")
