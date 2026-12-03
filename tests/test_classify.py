"""Live classifier tests; the LLM is always monkeypatched. Run: .venv/bin/python tests/test_classify.py"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from v2_helpers import ROOT  # noqa: E402,F401

import config  # noqa: E402
import llm  # noqa: E402
from steps import classify, sources, store  # noqa: E402

LIVE = sources.live_registry()
AUSTIN = LIVE["markets"]["austin"]


def _doc(i, title, **kw):
    return {"doc_id": f"d{i:02d}", "market": "austin", "source": "news_rss", "kind": "news", "published": "2026-12-01",
            "title": title, "text": title, "url": "https://x.test", "publisher": "KUT", "meta": {}, **kw}


def _conn(docs):
    c = store.connect(Path(tempfile.mkdtemp()) / "t.sqlite")
    store.upsert_docs(c, docs, "s1")
    return c


def _kw(title, **kw):
    return classify.keyword_classify(_doc(0, title, **kw), AUSTIN, LIVE["keywords"])


def test_keyword_fallback_types():
    for title, ptype in (("Austin moves to ban short-term rentals", "ban"),
                         ("Austin weighs 90-night cap on Airbnb", "cap"),
                         ("Austin short-term rental moratorium proposed", "moratorium"),
                         ("Austin tightens short-term rental licensing", "licensing"),
                         ("Austin task force on short-term rentals", "study"),
                         ("Austin raises HOT on vacation rental stays", "tax"),
                         ("Austin discusses short-term rentals", "other")):
        c = _kw(title)
        assert c["relevant"] and c["policy_type"] == ptype, (title, c)
        assert c["stage"] == "floated" and c["method"] == "keyword" and c["confidence"] == 0.4
    assert _kw("Austin moves to ban short-term rentals")["stance"] == "restrictive"
    assert not _kw("Urban capital of hot Austin")["relevant"]
    hinted = _kw("short-term rental ordinance", source="legistar", kind="agenda",
                 meta={"stage_hint": "on_agenda", "vote_date_hint": "2026-12-10"})
    assert hinted["relevant"] and hinted["stage"] == "on_agenda" and hinted["vote_date"] == "2026-12-10"


def test_llm_results_map_back_by_index_and_use_haiku():
    docs = [_doc(i, f"Austin short-term rental story {i}") for i in range(23)]
    c = _conn(docs)
    calls = []

    def fake(name, system, user, **kw):
        rows = json.loads(user)["documents"]
        calls.append((kw["model"], len(rows)))
        out = [{"i": r["i"], "relevant": True, "market_match": True, "policy_type": "licensing", "stage": "floated",
                "vote_date": "soon", "stance": "restrictive", "summary": r["title"], "confidence": 7}
               for r in rows]
        return {"results": list(reversed(out))[:-1]}          # reordered, and one result missing
    old, llm.call_json_real = llm.call_json_real, fake
    try:
        res = classify.classify_pending(c, True, lambda m: None)
    finally:
        llm.call_json_real = old
    assert calls == [(config.MODEL_CHEAP, 20), (config.MODEL_CHEAP, 3)] and config.MODEL_CHEAP == "claude-haiku-5-5"
    assert res["llm"] == 21 and res["keyword"] == 2
    rows = store.docs_for(c, "austin", "")
    for d in rows:
        cl = d["classification"]
        if cl["method"] == "llm":
            assert cl["summary"] == d["title"] and cl["vote_date"] is None and cl["confidence"] == 1.0
    assert len(store.unclassified(c, include_keyword=True)) == 2 and store.unclassified(c) == []


def test_llm_failure_falls_back_and_can_be_upgraded():
    c = _conn([_doc(i, "Austin short-term rental permit") for i in range(65)])
    n = []

    def boom(*a, **k):
        n.append(1)
        raise llm.LLMError("no network")
    old, llm.call_json_real = llm.call_json_real, boom
    try:
        res = classify.classify_pending(c, True, lambda m: None)
    finally:
        llm.call_json_real = old
    assert res == {"llm": 0, "keyword": 65, "cost_usd": 0.0} and len(n) == classify.MAX_FAILURES
    assert any(e["source"] == "classify" for e in store.errors())
    assert classify.preview(c)["docs"] == 65 and classify.preview(c)["batches"] == 4
    store._ERRORS.clear()


def test_llm_off_never_calls_and_flag_defaults():
    import os
    c = _conn([_doc(1, "Austin short-term rental permit")])

    def never(*a, **k):
        raise AssertionError("LLM must not be called")
    old, llm.call_json_real = llm.call_json_real, never
    try:
        assert classify.classify_pending(c, False, lambda m: None)["keyword"] == 1
    finally:
        llm.call_json_real = old
    saved = {k: os.environ.pop(k, None) for k in ("CLASSIFY_LLM", "LLM_MOCK")}
    try:
        assert config.classify_llm() is False
        os.environ["LLM_MOCK"] = "0"
        assert config.classify_llm() is True
        os.environ.update(LLM_MOCK="1", CLASSIFY_LLM="1")
        assert config.classify_llm() is True
    finally:
        for k, v in saved.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v


def test_irrelevant_or_other_city_is_normalized():
    n = classify.normalize({"relevant": True, "market_match": False, "policy_type": "ban"}, _doc(1, "t"))
    assert n["relevant"] is False and n["policy_type"] == "none" and n["stage"] == "none"
    assert classify.normalize({"summary": "no verdict"}, _doc(1, "t")) is None


if __name__ == "__main__":
    for n, fn in list(globals().items()):
        if n.startswith("test_"):
            fn()
            print("ok", n)
    print("all classify tests passed")
