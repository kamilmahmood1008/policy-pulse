"""Proactive outreach: opportunity picking, role-only contact research, principle checks, approval -> local outbox,
send refused without address/flag. No network: Legistar is served from recorded, name-scrubbed fixtures."""
from __future__ import annotations

import json
import os
import sys

from v2_helpers import ROOT, temp_results  # noqa: E402  (MOCK_MODE=1, LLM_MOCK=1)

sys.path.insert(0, str(ROOT))
import httpx  # noqa: E402

from steps import outreach  # noqa: E402
from steps.sources import legistar  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "live"
SPONSORS = json.loads((FIX / "legistar_nashville_sponsors_20149.json").read_text())
OFFICES = json.loads((FIX / "legistar_nashville_officerecords_206.json").read_text())


def doc(doc_id, stance="permissive", stage="passed", mtype="Bill", agenda="2026-03-17", source="legistar", mid="20149"):
    return {"doc_id": doc_id, "source": source, "published": "2026-01-22", "title": f"title {doc_id}",
            "native_id": mid, "url": f"https://nashville.legistar.com/LegislationDetail.aspx?ID={mid}&GUID=x",
            "classification": {"relevant": True, "stance": stance, "stage": stage, "summary": f"summary {doc_id}"},
            "meta": {"matter_type": mtype, "agenda_date": agenda, "body": "Metropolitan Council"}}


def mock_client() -> httpx.Client:
    def handler(req: httpx.Request) -> httpx.Response:
        path = req.url.path
        if path.endswith("/matters/20149/sponsors"):
            return httpx.Response(200, json=SPONSORS)
        if path.endswith("/persons/206/officerecords"):
            return httpx.Response(200, json=OFFICES)
        if path.endswith("/matters/20149"):
            return httpx.Response(200, json={"MatterFile": "BL2026-1268", "MatterPassedDate": "2026-03-17T00:00:00"})
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(handler))


OPP = {"market": "nashville", "city": "Nashville, TN", "legistar": "nashville", "risk_score": 20, "risk_tier": "Low",
       **outreach.pick_opportunity([doc("a")])}


def test_pick_prefers_passed_permissive_bills():
    docs = [doc("restrictive", stance="restrictive"), doc("pending", stage="on_agenda"),
            doc("news", source="news_rss"), doc("res", mtype="Resolution", agenda="2026-04-21"),
            doc("bill", mtype="Bill", agenda="2026-03-17")]
    assert outreach.pick_opportunity(docs)["doc_id"] == "bill"          # a bill beats a newer single-site resolution
    assert outreach.pick_opportunity(docs[:3]) is None


def test_contact_is_a_role_without_names():
    assert legistar.parse_sponsors(SPONSORS) == [206]
    office = legistar.parse_office(OFFICES, "2026-12-03")
    assert office["body"] == "Metropolitan Council" and office["term_end"] == "2027-08-31"
    c = outreach.research_contact(dict(OPP), "2026-12-03", client=mock_client())
    assert c["found_by"] == "legistar_sponsor" and c["role"].startswith("Metro Council member, lead sponsor")
    assert "REDACTED" not in json.dumps(c) and "@" not in json.dumps(c)
    fb = outreach.research_contact({**OPP, "legistar": None}, "2026-12-03")
    assert fb["found_by"] == "fallback"


def test_draft_passes_checks_and_checks_catch_problems():
    with temp_results():
        o = outreach.prepare(dict(OPP), as_of="2026-12-03", client=mock_client())
        assert o["status"] == "draft" and outreach.all_ok(o), o["checks"]
        assert o["opportunity"]["file"] == "BL2026-1268" and o["recipient"] is None
        bad = dict(o["draft"], body="Dear Council Member, thanks! Enjoy a free stay on us. Will you vote yes? Can we meet?")
        failed = {c["rule"] for c in outreach.check(bad, o["opportunity"]) if not c["ok"]}
        assert {"Says who we are", "One soft ask", "No gifts, pressure or campaign talk"} <= failed


def test_approve_queues_locally_and_send_is_refused():
    with temp_results() as tmp:
        o = outreach.prepare(dict(OPP), as_of="2026-12-03", client=mock_client())
        o2 = outreach.update("nashville", body=o["draft"]["body"] + " Remember this vote.")
        try:
            outreach.approve("nashville", "tester")
            raise AssertionError("a failing draft must not be approved")
        except ValueError:
            pass
        outreach.update("nashville", body=o["draft"]["body"])
        q = outreach.approve("nashville", "tester")
        assert q["status"] == "queued" and q["approval"]["approved_by"] == "tester"
        eml = (tmp / "outbox").glob("nashville_*.eml")
        text = next(eml).read_text()
        assert "Subject: Thank you for BL2026-1268" in text and "add-official-address@example.invalid" in text
        os.environ.pop("OUTREACH_SEND", None)
        try:
            outreach.send("nashville")
            raise AssertionError("sending must be refused without OUTREACH_SEND and an address")
        except RuntimeError as e:
            assert "OUTREACH_SEND" in str(e)
        assert outreach.load("nashville")["status"] == "queued"
        assert outreach.clear_mock() == 1 and not list((tmp / "outbox").glob("*.eml"))
        assert o2 is not None


def test_good_news_marks_the_map():
    import ui_v2
    from steps import outreach as om
    risk = [{"item_id": "live-nashville", "city": "Nashville, TN", "score": 20, "tier": "Low", "lat": 36.16,
             "lon": -86.78, "drivers": ["x (+1)"], "simulated": False},
            {"item_id": "live-denver", "city": "Denver, CO", "score": 62, "tier": "High", "lat": 39.74,
             "lon": -104.99, "drivers": ["y (+1)"], "simulated": False}]
    saved = om.opportunities
    om.opportunities = lambda risk, as_of=None, conn=None, low_risk_only=True: (
        [] if low_risk_only else [{"market": "denver", "file": "BL1", "passed": "2026-03-17",
                                   "summary": "Allows rentals."}])
    try:
        good = om.good_news(risk)          # any tier counts on the map, not only low-risk markets
    finally:
        om.opportunities = saved
    assert good == {"live-denver": "BL1 passed Mar 17, 2026: Allows rentals."}
    df = ui_v2.map_frame(risk, {}, good)
    assert df.set_index("item_id" if "item_id" in df else "full_city").loc["Denver, CO", "good"]
    assert not df.set_index("full_city").loc["Nashville, TN", "good"]
    spec = ui_v2.heat_map(df).to_dict()
    assert ui_v2.GOOD_GREEN in str(spec) and "Good news" in str(spec)
    assert "Good news" in ui_v2.heat_legend(good=True) and "Good news" not in ui_v2.heat_legend()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
