"""v2 UI story test (AppTest, real agent in mock mode, throwaway results dir).
Run: .venv/bin/python tests/test_ui_v2.py"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from v2_helpers import ROOT, temp_results  # noqa: E402

os.environ["PP_NO_AGENT"] = "0"
from streamlit.testing.v1 import AppTest  # noqa: E402

import config  # noqa: E402


def texts(at) -> str:
    parts = [m.value for m in at.markdown] + [c.value for c in at.caption] + [w.value for w in at.warning]
    parts += [i.value for i in at.info]
    return "\n".join(str(p) for p in parts)


def scenario_app() -> AppTest:
    import ui_live
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=240)
    at.session_state["mode"] = ui_live.SCENARIO
    at.run()
    return at


def btn(at, key):
    return [b for b in at.button if b.key == key][0]


def spend_log() -> str:
    p = ROOT / "cache" / "spend_log.jsonl"
    return p.read_text() if p.exists() else ""


def test_full_story():
    before = spend_log()
    with temp_results():
        import agent
        agent.reset_demo()
        at = scenario_app()
        assert not at.exception, at.exception
        t = texts(at)
        assert "Portfolio risk" in t and "Markets by risk" in t and "Tue Dec 1, 2026" in t
        assert "simulated" not in t.lower() and "Maya" not in t and "demo" not in t.lower()   # no demo framing
        assert "Bar Harbor" in t and "The answer" not in t           # day 1: nothing investigated yet
        t0 = time.time()
        btn(at, "advance_main_btn").click().run()                       # Dec 2: Austin flips to Critical
        assert not at.exception, at.exception
        if not [x for x in at.markdown if "Lead message" in x.value]:  # auto-run finished in a rerun
            at.run()
        t = texts(at)
        assert "Critical · ▲" in t, "risk jump to Critical not shown"
        assert "Recommendation" in t and "Lead message" in t, "auto-investigation did not render an answer"
        assert "Who to win over" in t and "not voter-file targeting" in t
        assert "Action plan" in t and "lobbyist registration" in t.lower()
        assert "Revenue at stake" in t
        print(f"   story ran in {time.time() - t0:.1f}s")
    assert spend_log() == before


def keys(at) -> set:
    return {b.key for b in at.button}


def test_demo_flow_market_page():
    """Prepare demo -> portfolio with ranked market cards -> open Austin -> summary, actions, trace -> back."""
    before = spend_log()
    with temp_results():
        import agent
        agent.reset_demo()
        at = scenario_app()
        btn(at, "prep_btn").click().run()
        assert not at.exception, at.exception
        t = texts(at)
        assert any("Austin is Critical" in x.value for x in at.success)
        assert "Markets by risk" in t and "Needs action" in t and "Lead message" not in t   # portfolio, not a market
        assert "card_austin-str-cap" in keys(at) and "card_new-orleans-str-cap" not in keys(at)  # watchlist: no Open
        btn(at, "card_austin-str-cap").click().run()
        assert not at.exception, at.exception
        t = texts(at)
        for s in ("What happened", "Critical", "Revenue at stake", "Key dates", "Recommendation", "The plan",
                  "Ask the council to amend", "Lead message", "Who says it", "Longtime local residents",
                  "If the council wants a compromise", "Action plan before the Dec 8 vote", "Who to win over",
                  "How the agent got here", "What the panel said"):
            assert s in t, s
        steps = " ".join(e.label for e in at.expander)
        for s in ("Watched the market", "Red-teamed for truthfulness", "refused for misstating the policy",
                  "Surveyed the panel", "synthetic respondents", "Refined the best messages",
                  "Drafted and tested compromise amendments", "Kept the cost in check"):
            assert s in steps, s
        assert "Markets by risk" not in t and "Why trust it" not in t and "What the agent saw" not in t
        btn(at, "back_btn").click().run()
        assert not at.exception and "Markets by risk" in texts(at)
    assert spend_log() == before


def test_live_mode_and_back():
    import json
    import agent
    import ui_live
    from test_live_integration import fixture_sweep
    before = spend_log()
    os.environ.pop("LIVE_SNAPSHOT", None)
    with fixture_sweep() as (tmp, run):
        agent.reset_demo()
        at = scenario_app()
        assert "Markets by risk" in texts(at)
        assert at.radio(key="mode").options == [ui_live.LIVE, ui_live.SCENARIO]   # Live on the left
        at.radio(key="mode").set_value(ui_live.LIVE).run()       # before any sweep: a hint, not an error
        assert not at.exception, at.exception
        assert "No sweep yet" in texts(at) and "advance_main_btn" not in keys(at)
        run()
        latest = tmp / "live" / "latest.json"
        data = json.loads(latest.read_text())
        data["sweep"]["finished"] = "2026-01-01T00:00:00+00:00"   # old enough for the button
        latest.write_text(json.dumps(data))
        at.run()
        assert not at.exception, at.exception
        t = texts(at)
        assert "Live monitoring" in t and "Last check" in t and "triage index, not a probability" in t
        assert "Live mode: real public sources" not in t and "Real public sources" not in t
        assert "](https://" in t and "Social: not monitored" in t and ui_live.NO_RESEARCH in t
        assert "keyword-classified" in t and "Simulated date" not in t and "simulated signals" not in t
        assert not {"advance_main_btn", "advance_day_btn", "reset_btn"} & keys(at)
        assert all(b.disabled for b in at.button if str(b.key).startswith("liveinv_"))
        assert any(str(b.key).startswith("mkt_") for b in at.button)         # alert -> Open market
        assert not any(str(b.key).startswith(("inv_", "appr_")) for b in at.button)
        calls, old = [], agent.run_live_sweep
        agent.run_live_sweep = lambda emit=print, use_llm=None: calls.append(use_llm) or emit("Austin: ok")
        try:
            btn(at, "sweep_btn").click().run()   # manual sweep: sidebar only
        finally:
            agent.run_live_sweep = old
        assert not at.exception and calls == [False]
        at.radio(key="mode").set_value(ui_live.SCENARIO).run()
        assert not at.exception, at.exception
        t = texts(at)
        assert "Portfolio risk" in t and "Markets by risk" in t and "advance_main_btn" in keys(at)
    assert spend_log() == before


def test_live_snapshot_and_helpers():
    from datetime import datetime, timezone
    import agent
    import sweep
    import ui_live
    from test_live_integration import fixture_sweep
    now = datetime(2026, 12, 3, 4, 0, tzinfo=timezone.utc)
    assert ui_live.relative_time("2026-12-03T03:45:00+00:00", now) == "15 min ago"
    assert ui_live.wait_minutes({"finished": "2026-12-03T03:45:00+00:00"}, now) == 15
    assert ui_live.wait_minutes({"finished": "2026-12-03T03:00:00+00:00"}, now) == 0
    line = ui_live.evidence_line({"title": "A [b](javascript:x) $5 <i>", "url": "javascript:alert(1)",
                                  "publisher": "P", "published": "2026-12-01", "source": "news_rss"})
    assert "](javascript" not in line.replace("\\]", "") and "\\$5" in line and "\\<i\\>" in line
    with fixture_sweep() as (tmp, run):
        run()
        db = tmp / "x.sqlite"
        folder = sweep.snapshot(db)
        assert (folder / "latest.json").exists() and (folder / "signals.sqlite").exists()
        (tmp / "live" / "latest.json").unlink()
        assert agent.live_state(False) is None and agent.live_state(True)["risk"] and agent.live_alerts(True)


def test_v2_off_keeps_classic_page():
    old = config.V2_UI
    try:
        config.V2_UI = False
        with temp_results():
            import agent
            agent.reset_demo()
            at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120)
            at.run()
            assert not at.exception, at.exception
            t = texts(at)
            assert "Portfolio risk" not in t and "Portfolio · cities Claude is watching" in t
    finally:
        config.V2_UI = old


if __name__ == "__main__":
    for n, fn in list(globals().items()):
        if n.startswith("test_"):
            fn()
            print("ok", n)
    print("all v2 UI tests passed")
