"""Live adapter tests on recorded fixtures; never touches the network.
Run: .venv/bin/python tests/test_live_sources.py"""
from __future__ import annotations

import json
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from v2_helpers import ROOT  # noqa: E402

import httpx  # noqa: E402

from steps import sources, store  # noqa: E402
from steps.sources import legistar, news_rss  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "live"
LIVE = sources.live_registry()
AUSTIN = {**LIVE["markets"]["austin"], "keywords": LIVE["keywords"], "lookback_days": 30}


def _client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def _boom(request):
    raise httpx.ConnectError("network down", request=request)


def test_parse_rss_count_dates_and_titles():
    xml = (FIX / "gnews_austin.xml").read_text()
    docs = news_rss.parse_rss(xml, "austin")
    assert len(docs) == xml.count("<item>") > 5
    for d in docs:
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", d["published"]) and d["url"].startswith("http")
        assert d["kind"] == "news" and d["market"] == "austin" and len(d["doc_id"]) == 16
        assert d["publisher"] and not d["title"].endswith(f" - {d['publisher']}")
    assert len({d["doc_id"] for d in docs}) == len(docs)
    assert news_rss.parse_rss((FIX / "gnews_barharbor.xml").read_text(), "bar-harbor")


def test_parse_rss_converts_to_utc_date():
    xml = ("<rss><channel><item><title>A - Pub</title><link>https://x.test/1</link>"
           "<pubDate>Tue, 01 Dec 2026 23:30:00 -0500</pubDate><source>Pub</source>"
           "<description>&lt;a href='u'&gt;A&lt;/a&gt; &lt;font&gt;Pub&lt;/font&gt;</description>"
           "</item></channel></rss>")
    [d] = news_rss.parse_rss(xml, "austin")
    assert d["published"] == "2026-12-02" and d["title"] == "A" and d["text"] == "A"


def test_prefilter_drops_other_cities():
    def doc(title, text=""):
        return {"title": title, "text": text}
    assert not news_rss.prefilter(doc("City of Westfield to set up permitting process for short-term rental owners"), AUSTIN)
    assert not news_rss.prefilter(doc("East Hampton Town Eyes New Code to Rein in Short-Term Rental Market"), AUSTIN)
    assert not news_rss.prefilter(doc("Austin Peay adds short-term rental course"), AUSTIN)
    assert not news_rss.prefilter(doc("Austintown weighs short-term rentals"), AUSTIN)
    assert news_rss.prefilter(doc("Austin City Council approves new short-term rental rules"), AUSTIN)
    docs = news_rss.parse_rss((FIX / "gnews_austin.xml").read_text(), "austin")
    westfield = next(d for d in docs if "Westfield" in d["title"])
    assert not news_rss.prefilter(westfield, AUSTIN)


def test_local_publisher_passes_without_city_in_title():
    nola = {**LIVE["markets"]["new-orleans"]}
    doc = {"title": "French Quarter short-term rental fraud scheme draws charges", "text": "", "publisher": "NOLA.com"}
    assert news_rss.prefilter(doc, nola)
    assert not news_rss.prefilter({**doc, "publisher": "Some Other Paper"}, nola)
    assert not news_rss.prefilter(doc, AUSTIN)                     # local only to its own market
    portland = LIVE["markets"]["portland"]
    assert news_rss.prefilter({"title": "Portland weighs short-term rental fee", "publisher": "X"}, portland)
    for title in ("Portland, Maine tightens short-term rentals", "Trail Blazers star lists Portland Airbnb"):
        assert not news_rss.prefilter({"title": title, "publisher": "KGW"}, portland)   # excluded terms win


def test_fetch_live_news_filters_by_date_and_marks_prefilter():
    xml = (FIX / "gnews_austin.xml").read_text()
    seen = {}

    def ok(request):
        seen.update(request.url.params)
        return httpx.Response(200, text=xml)
    with _client(ok) as c:
        all_docs = news_rss.fetch_live("austin", AUSTIN, "2000-01-01", c)
        recent = news_rss.fetch_live("austin", AUSTIN, "2026-11-20", c)
    assert len(all_docs) == xml.count("<item>") and 0 < len(recent) < len(all_docs)
    assert all(d["published"] >= "2026-11-20" for d in recent)
    assert any(d["prefilter_pass"] for d in all_docs) and any(not d["prefilter_pass"] for d in all_docs)
    assert '("Austin")' in seen["q"] and "when:30d" in seen["q"]


def test_dead_source_returns_empty_and_logs():
    store._ERRORS.clear()
    with _client(_boom) as c:
        assert news_rss.fetch_live("austin", AUSTIN, "2026-11-01", c) == []
    with _client(lambda r: httpx.Response(200, text="<not xml")) as c:
        assert news_rss.fetch_live("austin", AUSTIN, "2026-11-01", c) == []
    assert [e["source"] for e in store.errors()] == ["news_rss", "news_rss"]
    store._ERRORS.clear()


def _json(name):
    return json.loads((FIX / name).read_text())


KEYWORDS = LIVE["keywords"]


def _event(body, day="2026-12-10"):
    return {"EventId": 1, "EventDate": f"{day}T00:00:00", "EventBodyName": body,
            "EventInSiteURL": "https://austintexas.legistar.com/MeetingDetail.aspx?ID=1"}


ITEM = {"EventItemId": 77, "EventItemTitle": "Consider an ordinance limiting short-term rentals",
        "EventItemAgendaNumber": "12", "EventItemMatterId": 5, "EventItemMatterStatus": "Agenda Ready"}


def test_matter_to_rawdoc():
    rows = _json("legistar_austintexas_matters.json")
    docs = legistar.parse_matters(rows, "austin", "austintexas")
    assert len(docs) == len(rows) > 0
    m, d = rows[0], docs[0]
    assert d["url"] == (f"https://austintexas.legistar.com/LegislationDetail.aspx?ID={m['MatterId']}"
                        f"&GUID={m['MatterGuid']}")
    assert d["kind"] == "agenda" and d["native_id"] == str(m["MatterId"])
    assert d["published"] == m["MatterIntroDate"][:10] and d["meta"]["modified"] == m["MatterLastModifiedUtc"][:10]
    assert "vote_date_hint" not in d["meta"]


def test_matter_status_hints():
    base = {"MatterId": 1, "MatterTitle": "short-term rental", "MatterIntroDate": "2026-11-01T00:00:00"}
    for status, hint in (("Adopted", "passed"), ("Passed", "passed"), ("Withdrawn", "failed"), ("Agenda Ready", None)):
        [d] = legistar.parse_matters([{**base, "MatterStatusName": status}], "austin", "austintexas")
        assert d["meta"].get("stage_hint") == hint


def test_future_council_item_is_on_agenda_and_committee_is_hearing():
    [d] = legistar.parse_event_items([ITEM], _event("City Council"), "austin", "austintexas", KEYWORDS, "2026-12-02")
    assert d["meta"]["stage_hint"] == "on_agenda" and d["meta"]["vote_date_hint"] == "2026-12-10"
    assert d["published"] == "2026-12-02" and d["url"].endswith("ID=1")
    for body in ("Public Health Committee", "City Council Audit Committee"):
        [d] = legistar.parse_event_items([ITEM], _event(body), "austin", "austintexas", KEYWORDS, "2026-12-02")
        assert d["meta"]["stage_hint"] == "hearing_scheduled" and "vote_date_hint" not in d["meta"]


def test_real_austin_dec3_agenda_has_no_false_positives():
    council = next(e for e in _json("legistar_austintexas_events.json") if e["EventBodyName"] == "City Council")
    items = _json(f"legistar_austintexas_eventitems_{council['EventId']}.json")
    assert len(items) > 50
    assert legistar.parse_event_items(items, council, "austin", "austintexas", KEYWORDS, "2026-12-02") == []
    assert legistar.parse_event_items([{"EventItemId": 1, "EventItemTitle": "Repave Oak str. and 5th Str."}],
                                      council, "austin", "austintexas", KEYWORDS, "2026-12-02") == []


def _legistar_handler(reject_or=False, calls=None):
    def handler(request):
        path, flt = request.url.path, request.url.params.get("$filter", "")
        if calls is not None:
            calls.append(flt)
        if path.endswith("/matters"):
            if reject_or and " or " in flt:
                return httpx.Response(400, text="unsupported")
            return httpx.Response(200, json=_json("legistar_austintexas_matters.json"))
        if path.endswith("/events"):
            return httpx.Response(200, json=[_event("City Council")])
        return httpx.Response(200, json=[ITEM])
    return handler


def test_fetch_live_legistar_and_phrase_fallback():
    cfg = {**AUSTIN, "today": "2026-12-02", "legistar_lookback_days": 365}
    n = len(_json("legistar_austintexas_matters.json"))
    for reject in (False, True):
        calls: list = []
        with _client(_legistar_handler(reject, calls)) as c:
            docs = legistar.fetch_live("austin", cfg, "2026-11-02", c)
        assert len(docs) == n + 1                       # fallback merges by MatterId
        assert "datetime'2025-12-02'" in calls[0]       # matters use the longer lookback
    assert legistar.fetch_live("bar-harbor", {**LIVE["markets"]["bar-harbor"]}, "2026-11-02", None) == []


def test_dead_legistar_returns_empty():
    store._ERRORS.clear()
    with _client(_boom) as c:
        assert legistar.fetch_live("austin", {**AUSTIN, "today": "2026-12-02"}, "2026-11-02", c) == []
    assert {e["source"] for e in store.errors()} == {"legistar"} and len(store.errors()) == 2
    store._ERRORS.clear()


def test_history_matters_stay_outside_the_scoring_window():
    c = store.connect(Path(tempfile.mkdtemp()) / "t.sqlite")
    store.upsert_docs(c, legistar.parse_matters(_json("legistar_austintexas_matters.json"), "austin", "austintexas"), "s")
    assert store.docs_for(c, "austin", "2026-11-02") == [] and store.docs_for(c, "austin", "")


def test_news_retries_once_on_429():
    xml, n = (FIX / "gnews_austin.xml").read_text(), []
    old, news_rss.RETRY_WAIT_S = news_rss.RETRY_WAIT_S, 0
    try:
        def handler(r):
            n.append(1)
            return httpx.Response(429) if len(n) == 1 else httpx.Response(200, text=xml)
        with _client(handler) as c:
            assert news_rss.fetch_live("austin", AUSTIN, "2000-01-01", c) and len(n) == 2
    finally:
        news_rss.RETRY_WAIT_S = old


if __name__ == "__main__":
    for n, fn in list(globals().items()):
        if n.startswith("test_"):
            fn()
            print("ok", n)
    print("all live source tests passed")
