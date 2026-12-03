"""Real-people validation: survey for real respondents, quote, approval card, launch. Mock mode only: no network,
no spend. The real path is exercised with a stubbed flashpoint_client.call_tool."""
from __future__ import annotations

import json
import sys

from v2_helpers import ROOT, temp_results  # noqa: E402  (sets MOCK_MODE=1, LLM_MOCK=1)

sys.path.insert(0, str(ROOT))
from streamlit.testing.v1 import AppTest  # noqa: E402

import config  # noqa: E402
import flashpoint_client as fp  # noqa: E402
import flashpoint_ops  # noqa: E402
import flashpoint_parse  # noqa: E402
from steps import validate  # noqa: E402

RUN = json.loads((ROOT / "fixtures" / "sample_city_run.json").read_text())
if not (RUN.get("analysis") or {}).get("finalists"):
    RUN = json.loads((ROOT / "results" / "austin-str-cap.json").read_text())


def spend_log() -> str:
    p = ROOT / "cache" / "spend_log.jsonl"
    return p.read_text() if p.exists() else ""


def test_prepare_quotes_in_mock_mode():
    before = spend_log()
    with temp_results():
        v = validate.prepare(RUN)
        assert v["status"] == "quoted" and v["mode"] == "mock"
        ids = [f["id"] for f in v["finalists"]]
        labels = [q["label"] for q in v["survey"]["questions"]]
        assert 1 <= len(ids) <= 3
        for lab in ["baseline", "best_msg", "worst_msg", "attn", "concern", "d_tenure", "debrief"] + [f"post_{i}" for i in ids]:
            assert lab in labels, lab
        brief = v["survey"]["brief"]
        assert "do not publish" in brief and "Randomize the order" in brief
        assert v["quote"]["total_cost"] == round(1.85 * config.VALIDATION_DEFAULT_SIZE, 2)
        assert validate.launch_total(v) == round(v["quote"]["total_cost"] + config.VALIDATION_LAUNCH_FEE, 2)
        assert validate.can_launch(v) == (True, "")
        assert "not quotes from real people" in v["survey"]["questions"][-1]["text"]   # debrief
    assert spend_log() == before


def test_resize_requotes_and_keeps_survey():
    with temp_results():
        v1 = validate.prepare(RUN)
        v2 = validate.prepare(RUN, size=20)
        assert v2["cohort"]["size"] == 20 and v2["quote"]["total_cost"] == 37.0
        assert v2["survey"]["survey_id"] == v1["survey"]["survey_id"]   # a paid survey is not rebuilt


def test_budget_blocks_launch():
    old = config.MOCK_VALIDATION_BUDGET
    config.MOCK_VALIDATION_BUDGET = 10.0
    try:
        with temp_results():
            v = validate.prepare(RUN)
            ok, why = validate.can_launch(v)
            assert not ok and "only $10.00 is available" in why
            try:
                validate.approve_and_launch(RUN["item_id"], "tester")
                raise AssertionError("launch should be refused")
            except ValueError:
                pass
            assert validate.load(RUN["item_id"])["status"] == "quoted"
    finally:
        config.MOCK_VALIDATION_BUDGET = old


def test_approve_launches_mock_without_spend_and_is_sticky():
    before = spend_log()
    with temp_results():
        validate.prepare(RUN)
        v = validate.approve_and_launch(RUN["item_id"], "tester")
        assert v["status"] == "launched" and v["launch"]["mock"] and v["launch"]["paid_usdc"] == 0.0
        assert v["approval"]["approved_by"] == "tester"
        assert "nothing was sent" in v["history"][-1]["note"]
        assert validate.prepare(RUN, size=20)["status"] == "launched"   # never overwrites a launch
    assert spend_log() == before


def test_clear_mock_keeps_real_records():
    with temp_results() as tmp:
        validate.prepare(RUN)
        (tmp / "validation_other.json").write_text(json.dumps({"item_id": "other", "mode": "real"}))
        assert validate.clear_mock() == 1
        assert not validate.path_for(RUN["item_id"]).exists() and (tmp / "validation_other.json").exists()


def test_real_quote_is_never_replaced_in_mock_mode():
    with temp_results() as tmp:
        real = {"item_id": RUN["item_id"], "mode": "real", "status": "quoted", "cohort": {"size": 40},
                "quote": {"total_cost": 93.32, "cost_per_complete": 1.9}, "survey": {"survey_id": "real-uuid"}}
        validate.path_for(RUN["item_id"]).write_text(json.dumps(real))
        assert validate.prepare(RUN, size=20)["quote"]["total_cost"] == 93.32
        assert validate.is_locked(real) and not validate.can_launch(real)[0]
        assert validate.clear_mock() == 0 and validate.path_for(RUN["item_id"]).exists()


def test_parse_quote_shapes():
    wrap = lambda inner: fp._wrap_mcp(inner, "panel")  # noqa: E731
    q = flashpoint_parse.parse_recruit_quote(wrap({"feasible": True, "cost_per_complete": "2.10", "total_cost": "84.00",
                                                   "estimated_days": 2, "conversation_id": "c1", "warnings": "thin pool"}))
    assert (q["cost_per_complete"], q["total_cost"], q["estimated_days"], q["conversation_id"]) == (2.1, 84.0, 2.0, "c1")
    assert q["warnings"] == ["thin pool"] and q["parsed"] == "fields"
    q = flashpoint_parse.parse_recruit_quote(wrap({"final_text": 'Quote:\n```json\n{"cost_per_complete": 1.5, '
                                                                '"total_cost": 60, "feasible": true}\n```'}))
    assert (q["cost_per_complete"], q["total_cost"], q["feasible"], q["parsed"]) == (1.5, 60.0, True, "json_in_text")
    q = flashpoint_parse.parse_recruit_quote(wrap({"final_text": "Prolific can do it at $1.90 per complete, "
                                                                "total cost $76.00, in about 2 days."}))
    assert (q["cost_per_complete"], q["total_cost"], q["estimated_days"], q["parsed"]) == (1.9, 76.0, 2.0, "text")
    i = flashpoint_parse.parse_payment_intent(wrap({"final_text": "x402_payment_required, intent_id: pi_abc123XYZ"}))
    assert i["intent_id"] == "pi_abc123XYZ"


def _real_stub(replies: dict, calls: list):
    def call_tool(tool, args, **kw):
        calls.append((tool, args, kw))
        return fp._wrap_mcp(replies[tool if tool != "panel" else "recruit"], tool)
    return call_tool


def test_real_launch_refuses_overpriced_intent_and_caps_payment():
    calls: list = []
    saved = (fp.call_tool, fp.is_mock_mode)
    fp.is_mock_mode = lambda: False
    try:
        fp.call_tool = _real_stub({"recruit": {"intent_id": "pi_1", "amount_usdc": 99.0}}, calls)
        try:
            flashpoint_ops.recruit_launch(survey_id="s1", conversation_id="c1", size=40, approved_total=74.0,
                                          allow_paid=True)
            raise AssertionError("an intent above the approved total must not be paid")
        except fp.FlashpointError as e:
            assert "above the approved" in str(e)
        assert [c[0] for c in calls] == ["panel"]               # payment_confirmation never called
        calls.clear()
        fp.call_tool = _real_stub({"recruit": {"intent_id": "pi_2", "amount_usdc": 74.0},
                                   "payment_confirmation": {"status": "paid"}}, calls)
        res = flashpoint_ops.recruit_launch(survey_id="s1", conversation_id="c1", size=40, approved_total=74.0,
                                            allow_paid=True)
        assert res["intent_id"] == "pi_2" and res["status"] == "paid"
        pay = [c for c in calls if c[0] == "payment_confirmation"][0]
        assert pay[1] == {"intent_id": "pi_2"} and pay[2]["max_cost"] == 74.0
        try:
            flashpoint_ops.recruit_launch(survey_id="s1", conversation_id="c1", size=40, approved_total=74.0,
                                          allow_paid=False)
            raise AssertionError("real launch needs allow_paid")
        except fp.PaidCallNotAllowed:
            pass
    finally:
        fp.call_tool, fp.is_mock_mode = saved


def test_approval_card_in_recommendations():
    before = spend_log()
    with temp_results():
        import agent
        import ui_live
        agent.reset_demo()
        at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=240)
        at.session_state["mode"] = ui_live.SCENARIO
        at.run()
        [b for b in at.button if b.key == "prep_btn"][0].click().run()
        [b for b in at.button if b.key == "card_austin-str-cap"][0].click().run()
        assert not at.exception, at.exception
        t = "\n".join(m.value for m in at.markdown)
        assert "Check with real people" in t and "Awaiting your approval" in t and "What real people will read" in t
        approve = [b for b in at.button if b.key == "pp_v_approve_austin-str-cap"][0]
        assert approve.label.startswith("Approve & send to 40 people") and not approve.disabled
        approve.click().run()
        assert not at.exception, at.exception
        t = "\n".join(m.value for m in at.markdown)
        assert "Approved · simulated send" in t and "0 of 40 responses" in t
        assert not [b for b in at.button if b.key == "pp_v_approve_austin-str-cap"]
    assert spend_log() == before


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
