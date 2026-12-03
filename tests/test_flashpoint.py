"""Run: .venv/bin/python tests/test_flashpoint.py  (MOCK_MODE=1, no network, no spend)."""
import os
import statistics as st
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["MOCK_MODE"] = "1"

import config  # noqa: E402
import flashpoint_client as fp  # noqa: E402
import flashpoint_ops as ops  # noqa: E402
import flashpoint_parse as parse  # noqa: E402
import mock_panel  # noqa: E402

FRAMES = ["economic", "housing", "local_control", "neighborhood", "fairness"]


def cands():
    c = [{"id": "c00", "text": "neutral", "anchor": "control", "dims": {}},
         {"id": "n00", "text": "weak", "anchor": "negative_control", "dims": {}}]
    for i, f in enumerate(FRAMES * 2):
        c.append({"id": f"m{i + 1:02d}", "kind": "message", "text": f"message about {f}",
                  "dims": {"frame": f, "messenger": "city_economist", "evidence": "number", "ask": "study"}})
    c.append({"id": "p01", "text": "paraphrase", "anchor": "paraphrase_of:m02", "dims": {"frame": "housing"}})
    c.append({"id": "a01", "kind": "amendment", "dims": {},
              "text": "Grandfather small host owners with a primary residence"})
    return c


def lift(recs, cid, tenure=None):
    def d(rs):
        return [r["post"][cid] - r["baseline"] for r in rs if cid in r["post"]]
    sel = [r for r in recs if tenure is None or r["segment_keys"]["tenure"] == tenure]
    return st.mean(d(sel)) - st.mean([r["post"]["c00"] - r["baseline"] for r in sel])


def test_determinism_and_shape():
    a = mock_panel.simulate_panel(cands(), 60, seed=7)
    b = mock_panel.simulate_panel(cands(), 60, seed=7)
    assert a == b
    assert a != mock_panel.simulate_panel(cands(), 60, seed=8)
    for r in a:
        assert r["_mock"] is True and r["exposures"][0] == "c00" and len(r["exposures"]) == len(cands())
        assert 1 <= r["baseline"] <= 5 and set(r["segment_keys"]) == {"tenure", "age", "income"}
        assert set(r["post"]) == set(r["exposures"]) == set(r["open_ended"]) == set(r["credibility"])
    assert 0.4 < sum(r["segment_keys"]["tenure"] == "renter" for r in a) / 60 < 0.75


def test_lifts():
    recs = mock_panel.simulate_panel(cands(), 600, seed=7)
    # housing frame shifts the renter-vs-owner gap toward renters, relative to the economic frame
    # (same messenger/evidence/ask on both, so the messenger boost for owners cancels out)
    gap = lambda cid: lift(recs, cid, "renter") - lift(recs, cid, "owner")  # noqa: E731
    assert gap("m02") - gap("m01") > 0.2
    assert lift(recs, "m03", "owner") > lift(recs, "m03", "renter")        # local_control: owners
    assert lift(recs, "n00") < -0.2                                        # negative control backfires
    # a01 sits late in the fixed order, so it carries the mock position drift (up to ~0.2)
    assert lift(recs, "a01", "owner") > lift(recs, "a01", "renter") and lift(recs, "a01", "renter") > -0.25
    assert abs(lift(recs, "p01") - lift(recs, "m02")) < 0.5                # paraphrase ~ parent


def test_mock_shows_everything_in_fixed_order():
    c = cands()
    recs = mock_panel.simulate_panel(c, 30, seed=5, messages_per_respondent=2)  # arg ignored
    order = recs[0]["exposures"]
    assert order[0] == "c00" and sorted(order) == sorted(x["id"] for x in c)
    assert all(r["exposures"] == order for r in recs)            # same order for everyone
    assert mock_panel.simulate_panel(c, 30, seed=5, messages_per_respondent=9) == recs
    # drift is labeled and small: a late slot loses at most a few tenths
    assert mock_panel.POSITION_DRIFT * len(order) < 0.3


def test_parse_round_trip():
    c = cands()
    recs = mock_panel.simulate_panel(c, 50, seed=3)
    raw = mock_panel.records_to_raw(recs)
    for wrapped in (raw, fp._wrap_mcp(raw, "panel")):
        back = parse.parse_panel_run(wrapped, c)
        assert len(back) == 50
        for orig, new in zip(recs, back):
            assert {k: v for k, v in orig.items() if k != "_mock"} == new
    assert parse.parse_panel_run({"nothing": 1}) == []
    assert parse.parse_panel_run({"respondents": [{"data": {"baseline": "x"}}]}) == []
    odd = {"respondents": [{"status": "completed", "persona": {"age": 41, "tenure": "Renting"},
                            "data": {"baseline": {"answer": "4"}, "post_m01": "5", "d_income": "$90,000"}},
                           {"status": "failed", "data": {"baseline": "3"}}]}
    (r,) = parse.parse_panel_run(odd)
    assert r["segment_keys"] == {"tenure": "renter", "age": "35-54", "income": "75-150k"}
    assert r["baseline"] == 4 and r["post"] == {"m01": 5}


def test_ops_mock():
    d = ops.get_demographics("78701")
    assert d["demographics"]["age"]["totalPopulation"] == 10659 and not d.get("_mock")
    assert ops.get_demographics("00001")["_mock"] is True
    events = []
    res = ops.run_survey_round(brief="b", candidates=cands(), n=40, context="c", objective="o",
                               emit=events.append)
    assert res["mock"] and res["synthetic"] and res["spend_usdc"] == 0.0 and len(res["records"]) == 40
    assert res["survey_id"] and res["panel_id"]
    try:
        ops._run_survey_round_real("b", cands(), 10, "c", "o", lambda e: None, allow=False)
        raise AssertionError("expected PaidCallNotAllowed")
    except fp.PaidCallNotAllowed:
        pass


def test_spend_ceiling():
    saved = (fp.total_spend, fp.is_mock_mode, fp._post_mcp)
    fp.total_spend = lambda: config.TOTAL_SPEND_CEILING - 0.20   # $0.60 call would cross the ceiling
    fp.is_mock_mode = lambda: False
    fp._post_mcp = lambda *a, **k: (_ for _ in ()).throw(AssertionError("network must not be reached"))
    try:
        fp.call_tool("panel", {"action": "create_and_run", "location": "uncached-ceiling"}, allow_paid=True)
        raise AssertionError("expected SpendCeilingExceeded")
    except fp.SpendCeilingExceeded:
        pass
    finally:
        fp.total_spend, fp.is_mock_mode, fp._post_mcp = saved
    try:
        fp.expected_cost("panel", {"action": "run"})
        raise AssertionError("panel run must be unsupported")
    except fp.FlashpointError:
        pass


class _Obj:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def test_verify_signed_payload():
    v1 = _Obj(network="base", payload={"authorization": {"value": "500000", "to": "0xPAY"}})
    info = fp.verify_signed_payload(v1, 0.50)
    assert info["amount_usdc"] == 0.5 and info["pay_to"] == "0xPAY"
    v2 = _Obj(accepted=_Obj(network="eip155:8453", asset="0xUSDC", pay_to="0xP2"),
              payload={"authorization": {"value": "50000", "to": "0xP2"}})
    assert fp.verify_signed_payload(v2, 0.05)["network"] == "eip155:8453"
    for bad, cap in ((v1, 0.25),
                     (_Obj(network="base-sepolia", payload={"authorization": {"value": "1", "to": "x"}}), 1.0),
                     (_Obj(network="base", payload={}), 1.0), (None, 1.0)):
        try:
            fp.verify_signed_payload(bad, cap)
            raise AssertionError("expected refusal")
        except fp.FlashpointError:
            pass


def _paid_call(result, raise_http=False):
    """Run call_tool's paid path with fakes, in a temp cache dir. Returns (log entries, cached?)."""
    import httpx
    saved = (fp.CACHE_DIR, fp.SPEND_LOG, fp.is_mock_mode, fp._post_mcp, fp.build_payment_headers, fp._parse_rpc_response)
    with tempfile.TemporaryDirectory() as t:
        fp.CACHE_DIR, fp.SPEND_LOG = Path(t), Path(t) / "spend_log.jsonl"
        fp.is_mock_mode = lambda: False
        seen = []

        def post(http, tool, args, extra=None):
            if extra is None:
                return httpx.Response(402, content=b"{}")
            seen.append(fp.total_spend())          # spend must already be counted while the paid call runs
            return httpx.Response(500 if raise_http else 200, content=b"{}")
        fp._post_mcp = post
        fp.build_payment_headers = lambda r, mc: ({"X-PAYMENT": "x"}, {"amount_usdc": mc, "network": "base", "pay_to": "0xP"})
        fp._parse_rpc_response = lambda r: result
        try:
            try:
                fp.call_tool("demographics", {"location": "99999"}, allow_paid=True)
                err = None
            except fp.FlashpointError as e:
                err = e
            return fp.spend_entries(), fp._read_cache("demographics", {"location": "99999"}), err, seen, fp.total_spend()
        finally:
            fp.CACHE_DIR, fp.SPEND_LOG, fp.is_mock_mode, fp._post_mcp, fp.build_payment_headers, fp._parse_rpc_response = saved


def test_spend_log_pending_confirmed_failed():
    ok = {"content": [{"type": "text", "text": "{\"status\": \"completed\", \"result\": {}}"}], "isError": False}
    entries, cached, err, seen, total = _paid_call(ok)
    assert err is None and cached is not None and seen == [0.05]       # pending counted before the retry returns
    assert [e["status"] for e in entries] == ["confirmed"] and entries[0]["pay_to"] == "0xP" and total == 0.05
    bad = {"content": [{"type": "text", "text": "boom"}], "isError": True}
    entries, cached, err, seen, total = _paid_call(bad)
    assert err is not None and cached is None                           # never cached
    assert [e["status"] for e in entries] == ["failed"] and total == 0.0
    failed = {"content": [{"type": "text", "text": "{\"status\": \"failed\", \"error\": \"x\"}"}], "isError": False}
    entries, cached, err, _, total = _paid_call(failed)
    assert err is not None and cached is None and total == 0.0
    entries, cached, err, _, total = _paid_call(ok, raise_http=True)    # HTTP error after paying: unknown -> still counted
    assert err is not None and cached is None and [e["status"] for e in entries] == ["pending"] and total == 0.05


def test_deck():
    with tempfile.TemporaryDirectory() as t:
        out = os.path.join(t, "deck.pptx")
        res = ops.make_deck(title="Austin brief", data_context="# Findings\n- a\n- b\n# Risks\n- c",
                            instructions="keep it short", out_path=out, max_slides=5)
        assert res["spend_usdc"] == 0.0
        if res["status"] == "mock":
            assert Path(res["path"]).stat().st_size > 1000
        else:
            assert res["status"] == "skipped" and res["path"] is None
            assert Path(res["fallback_path"]).read_text().count("## ") >= 2


if __name__ == "__main__":
    before = fp.total_spend()
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    assert fp.total_spend() == before
    print("all flashpoint tests passed")
