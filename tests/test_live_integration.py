"""End-to-end live sweep on recorded fixtures, keyword labels, no network; Scenario files untouched.
Run: .venv/bin/python tests/test_live_integration.py"""
from __future__ import annotations

import json
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from v2_helpers import ROOT, temp_results  # noqa: E402

import agent  # noqa: E402
import sweep  # noqa: E402
from steps import learn  # noqa: E402
from steps.sources import legistar, news_rss  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "live"
TODAY = "2026-12-02"
SCENARIO = [ROOT / "mock_feed.json", ROOT / "results" / "state.json", ROOT / "results" / "alerts.json"]


def _news(key, cfg, since, client):
    name = {"austin": "gnews_austin.xml", "bar-harbor": "gnews_barharbor.xml"}.get(key)
    if not name:
        return []
    docs = news_rss.parse_rss((FIX / name).read_text(), key)
    return [{**d, "prefilter_pass": news_rss.prefilter(d, cfg)} for d in docs if d["published"] >= since]


def _council(key, cfg, since, client):
    if key != "austin":
        return []
    rows = json.loads((FIX / "legistar_austintexas_matters.json").read_text())
    docs = legistar.parse_matters(rows, key, "austintexas")
    event = {"EventDate": "2026-12-10T00:00:00", "EventBodyName": "City Council", "EventInSiteURL": "https://x.test/m"}
    item = {"EventItemId": 9, "EventItemTitle": "Ordinance to cap short-term rentals at 90 nights"}
    return docs + legistar.parse_event_items([item], event, key, "austintexas", cfg["keywords"], TODAY)


@contextmanager
def fixture_sweep():
    old = (dict(sweep.ADAPTERS), sweep.today_et, sweep.PAUSE_BETWEEN_MARKETS_S)
    sweep.ADAPTERS.update(news_rss=_news, legistar=_council)
    sweep.today_et, sweep.PAUSE_BETWEEN_MARKETS_S = (lambda: TODAY), 0
    try:
        with temp_results() as tmp:
            db = Path(tempfile.mkdtemp()) / "live.sqlite"
            yield tmp, lambda: sweep.run_sweep(use_llm=False, emit=lambda m: None, db_path=db)
    finally:
        sweep.ADAPTERS.update(old[0])
        sweep.today_et, sweep.PAUSE_BETWEEN_MARKETS_S = old[1], old[2]


def test_end_to_end_and_scenario_untouched():
    before = {p: p.read_bytes() if p.exists() else None for p in SCENARIO}
    with fixture_sweep() as (tmp, run):
        first = run()
        latest = json.loads((tmp / "live" / "latest.json").read_text())
        assert len(latest["risk"]) == 8 == len(latest["items"])
        assert {r["item_id"] for r in latest["risk"]} == {i["id"] for i in latest["items"]}
        assert all(i["id"].startswith("live-") for i in latest["items"])       # no scenario markets mixed in
        urls = [e["url"] for i in latest["items"] for e in i["evidence"]]
        assert urls and all(u.startswith("http") for u in urls)
        austin = next(r for r in latest["risk"] if r["item_id"] == "live-austin")
        assert austin["tier"] in ("High", "Critical") and austin["days_to_vote"] == 8 and not austin["simulated"]
        assert "social" not in " ".join(austin["drivers"])
        alerts = learn.load_live_alerts()
        assert alerts and first["alerts_new"] == alerts
        for a in alerts:
            assert a["status"] == "info" and a["action"] == "open" and a["do_now"] == agent.LIVE_LABEL
            assert len(a["bullets"]) == 3 and all("“" in b for b in a["bullets"])
            assert a["cost_usdc"] is None and a["simulated"] is False
        second = run()
        assert second["sweep"]["new_docs"] == 0 and second["alerts_new"] == []
        assert second["sweep"]["n_docs"] == first["sweep"]["n_docs"] > 0
        assert agent.live_state()["sweep"]["sweep_id"] == second["sweep"]["sweep_id"]
        assert not (tmp / "state.json").exists() and not (tmp / "alerts.json").exists()
    assert {p: p.read_bytes() if p.exists() else None for p in SCENARIO} == before


def test_live_state_missing_and_snapshot_env():
    import os
    with temp_results() as tmp:
        assert agent.live_state() is None
        (tmp / "latest.json").write_text('{"risk": []}')
        os.environ["LIVE_SNAPSHOT"] = str(tmp)
        try:
            assert agent.live_state() == {"risk": []}
        finally:
            del os.environ["LIVE_SNAPSHOT"]


if __name__ == "__main__":
    for n, fn in list(globals().items()):
        if n.startswith("test_"):
            fn()
            print("ok", n)
    print("all live integration tests passed")
