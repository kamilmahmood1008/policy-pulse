"""Live aggregation tests (tmp sqlite). Run: .venv/bin/python tests/test_aggregate.py"""
from __future__ import annotations

import json
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from v2_helpers import ROOT  # noqa: E402

from steps import aggregate, risk, sources, store  # noqa: E402

LIVE = sources.live_registry()
PROFILE = json.loads((ROOT / "company_profile.json").read_text())
TODAY = "2026-12-02"


def _day(ago):
    return (date.fromisoformat(TODAY) - timedelta(days=ago)).isoformat()


def _doc(i, ago, ptype="licensing", stage="floated", source="news_rss", meta=None, relevant=True, conf=0.5,
         vote=None, publisher=None):
    cls = {"relevant": relevant, "market_match": True, "policy_type": ptype, "stage": stage, "vote_date": vote,
           "stance": "restrictive", "summary": f"summary {i}", "confidence": conf, "method": "llm"}
    return {"doc_id": i, "market": "austin", "source": source, "kind": "news" if source == "news_rss" else "agenda",
            "published": _day(ago), "title": f"title {i}", "text": "", "url": f"https://x.test/{i}",
            "publisher": publisher or f"pub {i}", "meta": meta or {}, "cls": cls}


def _items(docs):
    c = store.connect(Path(tempfile.mkdtemp()) / "t.sqlite")
    store.upsert_docs(c, docs, f"{TODAY}T12:00:00+00:00")
    for d in docs:
        store.set_classification(c, d["doc_id"], d["cls"])
    return {i["id"]: i for i in aggregate.build_live_items(c, TODAY, LIVE, PROFILE)}


def test_all_markets_returned_and_empty_scores_low():
    items = _items([])
    assert len(items) == 8
    it = items["live-austin"]
    assert it["proposal"]["type"] == it["proposal"]["stage"] == "none" and it["lead"] is None
    assert it["watchlist_only"] and it["signals"]["social"]["volume_multiple"] == 1.0
    r = risk.score_item(it, PROFILE, TODAY)
    assert r["tier"] == "Low" and r["simulated"] is False and r["investigable"] is False
    assert sources.collect(it, TODAY) == []


def test_council_agenda_item_wins_lead():
    council = _doc("L", 0, "cap", "floated", "legistar", conf=0.3,
                   meta={"stage_hint": "on_agenda", "vote_date_hint": _day(-6), "event_date": _day(-6),
                         "body": "City Council", "modified": TODAY})
    it = _items([council, _doc("n", 1, "ban", "floated"), _doc("x", 0, "ban", "passed", relevant=False)])["live-austin"]
    assert it["proposal"] == {"title": "summary L", "type": "cap", "stage": "on_agenda", "vote_date": _day(-6),
                              "process": it["proposal"]["process"]}
    assert it["proposal"]["process"]["body"] == "City Council" and it["lead"]["url"].endswith("/L")
    assert [e["title"] for e in it["evidence"]] == ["title L", "title n"]
    assert it["signals"]["agenda"]["summary"] == "summary L"
    assert risk.score_item(it, PROFILE, TODAY)["days_to_vote"] == 6


def test_momentum_trend():
    docs = [_doc(f"w{i}", i % 7) for i in range(6)] + [_doc(f"o{i}", 8 + i * 4) for i in range(6)]
    news = _items(docs)["live-austin"]["signals"]["news"]
    assert news["count"] == 6 and news["baseline_week"] == 1.5 and news["trend"] == 4.0
    assert "baseline building (1 day of" in news["baseline_note"]


def test_llm_stage_needs_confidence_or_two_publishers_and_past_votes_drop():
    one = _items([_doc("a", 1, "ban", "on_agenda", vote=_day(-5))])["live-austin"]["proposal"]
    assert one["stage"] == "floated" and one["vote_date"] is None
    two = _items([_doc("a", 1, "ban", "on_agenda", vote=_day(-5)),
                  _doc("b", 2, "ban", "on_agenda", vote=_day(-5))])["live-austin"]["proposal"]
    assert two["stage"] == "on_agenda" and two["vote_date"] == _day(-5)
    sure = _items([_doc("a", 1, "ban", "on_agenda", conf=0.9, vote=_day(3))])["live-austin"]["proposal"]
    assert sure["stage"] == "on_agenda" and sure["vote_date"] is None            # vote date already past
    gone = _doc("L", 20, "cap", source="legistar", meta={"stage_hint": "on_agenda", "vote_date_hint": _day(5),
                                                         "event_date": _day(5), "modified": _day(5)})
    p = _items([gone])["live-austin"]["proposal"]
    assert p["stage"] == "drafted" and p["vote_date"] is None


def test_legistar_recency_uses_modified_and_old_matters_are_history():
    active = _doc("A", 200, "licensing", "drafted", "legistar", meta={"modified": _day(3)}, conf=0.9)
    old = _doc("H", 400, "ban", "passed", "legistar", meta={"modified": _day(300)}, conf=0.9)
    it = _items([active, old])["live-austin"]
    assert it["proposal"]["type"] == "licensing" and it["lead"]["url"].endswith("/A")
    assert [(e["title"], e["history"]) for e in it["evidence"]] == [("title A", False), ("title H", True)]
    only_old = _items([old])["live-austin"]
    assert only_old["proposal"]["type"] == "none" and only_old["evidence"][0]["history"] is True


if __name__ == "__main__":
    for n, fn in list(globals().items()):
        if n.startswith("test_"):
            fn()
            print("ok", n)
    print("all aggregate tests passed")
