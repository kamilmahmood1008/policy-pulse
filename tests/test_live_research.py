"""Live -> research bridge: a market found by the live sweep runs the same agent loop as a Scenario market.
Mock mode only (no network, no spend)."""
from __future__ import annotations

import json
import sys

from v2_helpers import ROOT, temp_results  # noqa: E402  (sets MOCK_MODE=1, LLM_MOCK=1, PP_OFFLINE=1)

sys.path.insert(0, str(ROOT))
from streamlit.testing.v1 import AppTest  # noqa: E402

import agent  # noqa: E402
import config  # noqa: E402
import flashpoint_client as fp  # noqa: E402
from steps import learn  # noqa: E402
from steps.risk import score_portfolio  # noqa: E402


def _risk(iid: str, score: int, tier: str) -> dict:
    return {"item_id": iid, "score": score, "tier": tier,
            "factors": {"severity": 0.6, "exposure": 0.5, "timing": 0.3, "momentum": 0.2},
            "drivers": ["cap proposal; about 1,300 listings exposed (+13)", "only floated, no text (+4)"]}


ACTIVE = {"id": "live-san-diego", "city": "San Diego, CA", "live": True,
          "proposal": {"title": "City Hall to vote on a vacation rental license cap", "type": "cap", "stage": "floated",
                       "vote_date": None, "summary": "Council will vote on lowering the whole-home license cap.",
                       "process": {"body": "San Diego City Council"}},
          "signals": {"news": {"count": 1, "summary": "1 story"}, "social": {"volume_multiple": 1.0}},
          "lead": {"title": "Council to vote on rental cap", "url": "https://example.org/a", "publisher": "Local",
                   "published": "2026-12-02", "summary": "Council will vote on lowering the cap."},
          "evidence": []}
CONTRACT_ONLY = {"id": "live-denver", "city": "Denver, CO", "live": True,
                 "proposal": {"title": "x", "type": "enforcement", "stage": "passed"}, "signals": {},
                 "evidence": [{"title": "A resolution approving a Third Amendatory Agreement with a software vendor",
                               "summary": "Adds $97,000 to a contract for listing monitoring software.",
                               "url": "https://denver.legistar.com/x", "published": "2026-11-02"}]}
QUIET_RULE = {"id": "live-austin", "city": "Austin, TX", "live": True,
              "proposal": {"title": "No active STR proposal found", "type": "none", "stage": "none"}, "signals": {},
              "evidence": [{"title": "Authorize a contract for short-term rental licensing services",
                            "summary": "Contract.", "url": "https://a/1", "published": "2025-11-03"},
                           {"title": "Approve an ordinance repealing and replacing City Code Chapter 4-23 to regulate "
                                     "short-term rental owners", "summary": "New STR rules with penalties.",
                            "url": "https://a/2", "published": "2025-08-18"}]}


def _state() -> dict:
    return {"sweep": {"finished": "2026-12-03T12:00:00+00:00"}, "items": [ACTIVE, CONTRACT_ONLY, QUIET_RULE],
            "risk": [_risk("live-san-diego", 61, "High"), _risk("live-denver", 22, "Low"),
                     _risk("live-austin", 4, "Low")]}


def spend_log() -> str:
    p = ROOT / "cache" / "spend_log.jsonl"
    return p.read_text() if p.exists() else ""


def test_subject_prefers_rules_and_skips_vendor_contracts():
    assert agent.live_subject(ACTIVE)["active"] is True
    assert agent.live_subject(CONTRACT_ONLY) is None
    s = agent.live_subject(QUIET_RULE)
    assert not s["active"] and "Chapter 4-23" in s["title"] and s["url"] == "https://a/2"


def test_allocation_follows_risk_rule_unless_a_person_asks():
    fi = agent.live_feed_item(QUIET_RULE)
    assert fi["proposal"]["stage"] == "discussion" and fi["live_source"]["url"] == "https://a/2"
    low = _risk("live-austin", 4, "Low")
    assert agent.live_allocation(fi, low, requested=False)["outcome"] == "keep_monitoring"
    a = agent.live_allocation(fi, low, requested=True)
    assert a["outcome"] == "light_research" and a["approved_usdc"] == config.LIGHT_RESEARCH_BUDGET
    assert "Requested by the policy lead" in a["justification"]


def test_investigate_live_runs_full_loop_into_live_folder():
    before = spend_log()
    with temp_results() as tmp:
        events: list = []
        run = agent.investigate_live("live-austin", events.append, state=_state())
        assert not run.get("error") and run["live"] and run["analysis"] and run["brief"]
        assert run["live_source"]["url"] == "https://a/2" and run["spend_usdc"] == 0.0
        assert (tmp / "live" / "runs" / "live-austin.json").exists()
        assert not (tmp / "live-austin.json").exists()                 # never mixed into Scenario results
        assert learn.load_city_run("live-austin")["item_id"] == "live-austin"
        agent.reset_demo()
        assert learn.load_city_run("live-austin") is None               # simulated live research starts over
        assert {e["step"] for e in events} >= {"watch", "triage", "research", "analyze", "brief", "learn"}
        try:
            agent.investigate_live("live-denver", state=_state())
            raise AssertionError("a vendor contract is not researchable")
        except ValueError:
            pass
    assert spend_log() == before


def test_auto_investigate_only_high_active_and_only_in_mock():
    with temp_results():
        assert agent.auto_investigate_live(_state(), emit=lambda m: None) == ["live-san-diego"]
        assert agent.auto_investigate_live(_state(), emit=lambda m: None) == []    # already researched
    with temp_results():
        saved = fp.is_mock_mode
        fp.is_mock_mode = lambda: False
        try:
            assert agent.auto_investigate_live(_state(), emit=lambda m: None) == []   # real spend waits for a person
        finally:
            fp.is_mock_mode = saved


def test_live_page_investigate_button_renders_research():
    import ui_live
    before = spend_log()
    with temp_results() as tmp:
        (tmp / "live").mkdir()
        items = [dict(i) for i in _state()["items"]]
        risk = [agent._live_wording(r) for r in score_portfolio(items, "2026-12-03", include_watchlist=False)]
        (tmp / "live" / "latest.json").write_text(json.dumps({**_state(), "items": items, "risk": risk}))
        (tmp / "live" / "alerts.json").write_text("[]")
        at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=240)
        at.session_state["mode"] = ui_live.LIVE
        at.run()
        assert not at.exception, at.exception
        btns = {b.key: b for b in at.button if str(b.key).startswith("liveinv_")}
        assert btns["liveinv_live-denver"].disabled and not btns["liveinv_live-austin"].disabled
        btns["liveinv_live-austin"].click().run()
        assert not at.exception, at.exception
        t = "\n".join(m.value for m in at.markdown)
        assert "Agent research · Austin, TX" in t and "Found by the live sweep" in t and "Lead message" in t
        assert [b for b in at.button if b.key == "liveopen_live-austin"]
    assert spend_log() == before


def test_fresh_checkout_seeds_live_from_committed_sweep():
    import os
    from steps import store
    with temp_results() as tmp:
        old_db, store.DB_PATH = store.DB_PATH, tmp / "data" / "signals.sqlite"
        os.environ["PP_SEED_LIVE"] = "1"
        try:
            st = agent.live_state()
            assert st and len(st["risk"]) == 8 and (tmp / "live" / "latest.json").exists()
            assert store.DB_PATH.exists()                                   # outreach + green dot need the store
            assert (tmp / "outreach_nashville.json").exists()
            assert not agent.seed_live_if_empty()                           # only once; sweeps take over
        finally:
            os.environ["PP_SEED_LIVE"] = "0"
            store.DB_PATH = old_db


def test_fresh_demo_opens_on_dec2_and_reset_returns_to_dec1():
    import os
    with temp_results():
        os.environ["PP_START_DAY2"] = "1"
        try:
            assert agent.ensure_demo_started()
            assert agent.current_as_of() == "2026-12-02"
            austin = next(r for r in agent.portfolio_risk() if r["item_id"] == "austin-str-cap")
            assert austin["tier"] == "Critical" and agent.load_city_run("austin-str-cap")["analysis"]
            assert not agent.ensure_demo_started()                          # once only
            agent.reset_demo()
            assert not agent.ensure_demo_started() and agent.current_as_of() == "2026-12-01"
        finally:
            os.environ["PP_START_DAY2"] = "0"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
