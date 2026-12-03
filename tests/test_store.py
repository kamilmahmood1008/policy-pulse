"""Live-mode store tests (tmp sqlite, no network). Run: .venv/bin/python tests/test_store.py"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from v2_helpers import ROOT  # noqa: E402,F401

import config  # noqa: E402
from steps import sources, store  # noqa: E402


def _conn():
    return store.connect(Path(tempfile.mkdtemp()) / "t.sqlite")


def _doc(i="a", status="In Committee", **kw):
    return {"doc_id": i, "market": "austin", "source": "legistar", "kind": "agenda", "native_id": "1",
            "published": "2026-12-01", "title": "STR ordinance", "url": "https://example.test/x",
            "text": "t" * 3000, "publisher": None, "meta": {"matter_status": status}, **kw}


def test_upsert_dedups_and_first_seen_stable():
    c = _conn()
    assert store.upsert_docs(c, [_doc("a"), _doc("b"), _doc("a")], "2026-12-01T00:00:00") == 2
    assert store.upsert_docs(c, [_doc("a")], "2026-12-02T00:00:00") == 0
    rows = store.docs_for(c, "austin", "2026-11-01")
    assert len(rows) == 2 and {r["first_seen"] for r in rows} == {"2026-12-01T00:00:00"}
    assert len(rows[0]["text"]) == 2000 and rows[0]["meta"]["matter_status"] == "In Committee"
    assert store.docs_for(c, "austin", "2026-12-02") == [] and store.docs_for(c, "denver", "2026-11-01") == []


def test_status_change_resets_classification():
    c = _conn()
    store.upsert_docs(c, [_doc("a")], "s1")
    assert [d["doc_id"] for d in store.unclassified(c)] == ["a"]
    store.set_classification(c, "a", {"relevant": True, "method": "keyword"})
    store.upsert_docs(c, [_doc("a")], "s2")                       # unchanged: stays classified
    assert store.unclassified(c) == []
    assert store.docs_for(c, "austin", "2026-11-01")[0]["classification"]["relevant"] is True
    store.upsert_docs(c, [_doc("a", status="Adopted")], "s3")     # changed: reclassify
    [d] = store.unclassified(c)
    assert d["meta"]["matter_status"] == "Adopted" and d["classification"] is None


def test_meta_refreshes_without_reclassifying():
    c = _conn()
    store.upsert_docs(c, [_doc("a", published="2026-10-01", meta={"matter_status": "X", "modified": "2026-11-01"})], "s1")
    store.set_classification(c, "a", {"method": "llm"})
    store.upsert_docs(c, [_doc("a", published="2026-10-01", meta={"matter_status": "X", "modified": "2026-12-02"})], "s2")
    [d] = store.docs_for(c, "austin", "2026-12-01")          # published earlier stays; modified moved it in
    assert d["meta"]["modified"] == "2026-12-02" and d["classification"] == {"method": "llm"}


def test_prefilter_dropped_docs_are_counted_not_classified():
    c = _conn()
    store.upsert_docs(c, [_doc("a"), _doc("b", prefilter_pass=False)], "s1")
    assert [d["doc_id"] for d in store.unclassified(c)] == ["a"]
    assert [d["doc_id"] for d in store.docs_for(c, "austin", "2026-11-01")] == ["a"]
    assert store.counts(c) == [{"market": "austin", "source": "legistar", "total": 2, "dropped": 1}]


def test_sweeps_and_errors():
    c = _conn()
    assert store.last_sweep(c) is None
    sid = store.start_sweep(c, ["austin"])
    assert store.last_sweep(c) is None                            # unfinished sweeps don't count
    store.log_error("austin", "news_rss", "boom")
    store.finish_sweep(c, sid, new_docs=3, classified=2, llm_cost_usd=0.01)
    s = store.last_sweep(c)
    assert s["sweep_id"] == sid and s["new_docs"] == 3 and s["markets"] == ["austin"]
    assert s["errors"] == [{"market": "austin", "source": "news_rss", "msg": "boom"}]
    store.start_sweep(c, ["denver"])
    assert store.errors() == []


def test_live_registry_matches_demo_markets():
    import json
    live = sources.live_registry()
    cities = {m["city"] for m in live["markets"].values()}
    assert len(cities) == 8
    assert cities == set(json.loads((ROOT / "mock_markets.json").read_text())["coords"])
    assert cities == set(json.loads((ROOT / "company_profile.json").read_text())["cities"])
    assert sources.registry()["default"] == ["mock"] and sources.registry()["markets"] == {}
    for k in ("tax", "enforcement", "other", "none"):
        assert k in config.SEVERITY
    for k in ("passed", "failed", "none"):
        assert k in config.STAGE


if __name__ == "__main__":
    for n, fn in list(globals().items()):
        if n.startswith("test_"):
            fn()
            print("ok", n)
    print("all store tests passed")
