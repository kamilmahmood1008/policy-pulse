"""UI tests via streamlit AppTest. Run: .venv/bin/python tests/test_ui.py

Read-only against the agent: run_city is never called unless PP_REAL_AGENT_TEST=1.
"""
import json
import re
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("MOCK_MODE", "1")
os.environ.setdefault("LLM_MOCK", "1")
sys.path.insert(0, str(ROOT))
from streamlit.testing.v1 import AppTest  # noqa: E402

import ui_components as ui  # noqa: E402

AUSTIN = json.loads((ROOT / "results" / "austin-str-cap.json").read_text()) if (ROOT / "results" / "austin-str-cap.json").exists() else None
FIXTURE = json.loads((ROOT / "fixtures" / "sample_city_run.json").read_text())


class env:
    """Temporarily set/unset environment variables."""
    def __init__(self, **kw):
        self.kw, self.old = kw, {}

    def __enter__(self):
        for k, v in self.kw.items():
            self.old[k] = os.environ.get(k)
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def __exit__(self, *a):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def fresh(no_agent: bool = True, runs=None) -> AppTest:
    os.environ["PP_NO_AGENT"] = "1" if no_agent else "0"  # stays set so later clicks rerun the same way
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
    if runs is not None:
        at.session_state["runs"] = runs
    at.run()
    return at


def texts(at) -> str:
    parts = [m.value for m in at.markdown] + [c.value for c in at.caption] + [h.value for h in at.header]
    parts += [i.value for i in at.info] + [w.value for w in at.warning] + [s.value for s in at.success]
    parts += [e.value for e in at.error] + [s.value for s in at.subheader] + [c.value for c in at.code]
    return "\n".join(str(p) for p in parts)


def labels(at) -> list:
    return [e.label for e in at.expander]


def btn(at, label):
    return [b for b in at.button if b.label == label][0]


# ------------------------------- pure view -------------------------------- #
def test_answer_view_real_output():
    if AUSTIN is None:
        return
    v = ui.answer_view(AUSTIN)
    assert v["available"]
    rec = v["recommended"]
    assert rec["id"] == "r01" and rec["lift_label"] == "+0.7 pts" and rec["text"]
    am = v["amendment"]
    assert am and am["id"].startswith("a") and am["text"]
    assert am["status"] == "not_clearly_better" and "vs the message alone" in am["tradeoff"]
    assert "Owners" in am["deltas"] and "Renters" in am["deltas"]
    assert "n/a" not in json.dumps(v)
    rows = v["chart_rows"]
    ids = [r["id"] for r in rows]
    assert "c00" in ids and "m05" not in ids and "m13" not in ids  # refused never charted
    assert sum(1 for r in rows if r["kind"] == "message") <= 6
    assert sum(1 for r in rows if r["kind"] == "amendment") <= 2
    assert all(r["label"] and not r["label"].startswith(("m0", "r0", "a0")) for r in rows)
    below = [r for r in rows if r["kind"] == "message" and not r["above_noise"]]
    assert all(r["group"] == "Below noise floor" for r in below)


def test_segment_switch_changes_chart_data():
    run = AUSTIN or FIXTURE
    v = ui.answer_view(run)
    segs = v["segments"]
    assert segs[0] == "all" and "tenure=renter" in segs and "tenure=owner" in segs
    allr = {r["id"]: r["lift"] for r in ui.chart_rows(run, "all")}
    own = {r["id"]: r["lift"] for r in ui.chart_rows(run, "tenure=owner")}
    ren = {r["id"]: r["lift"] for r in ui.chart_rows(run, "tenure=renter")}
    assert own != allr and own != ren
    assert set(v["chart_rows_by_segment"]) == set(segs)
    assert ui.seg_label("tenure=renter") == "Renters" and ui.seg_label("age=18-34") == "Age 18-34"


def test_answer_view_fixture_and_edge_cases():
    v = ui.answer_view(FIXTURE)
    assert v["available"] and v["recommended"]["text"] and v["amendment"]
    assert v["amendment"]["status"] in ("better", "not_clearly_better")
    assert ui.answer_view({})["available"] is False and ui.answer_view(None)["chart_rows"] == []
    assert ui.pts(0.7) == "+0.7 pts" and ui.pts(-0.29) == "-0.3 pts" and ui.pts(None) == ""
    assert ui.short_label("one two three four five six seven eight nine ten").endswith("...")


def test_answer_view_retest_skipped():
    run = json.loads(json.dumps(FIXTURE))
    imp = run["improve"]
    imp["comparison"], imp["retest"] = [], None
    imp["amendments"][0]["expected_tradeoff"] = "Likely helps owners, may cost renters."
    imp["recommendation"] = {"text": "Amendments drafted but NOT tested (budget).", "tradeoff": "Untested.",
                             "recommended_message_id": "r01", "recommended_amendment_id": None}
    v = ui.answer_view(run)
    am = v["amendment"]
    assert am and am["status"] == "not_tested" and am["status_label"] == "NOT TESTED"
    assert "Claude's expectation" in am["tradeoff"] and am["text"]
    assert not [r for r in v["chart_rows"] if r["kind"] == "amendment"]


# --------------------------------- page ----------------------------------- #
def check_page(at):
    assert not at.exception, at.exception
    t = texts(at)
    assert len(at.tabs) == 0
    assert "Policy" in t
    if "What happened" in t:   # v2 market page (no "Why trust it" section by design)
        assert "Lead message" in t and "If the council wants a compromise" in t and "What the panel said" in t
        assert "Why trust it" not in t
    else:                      # classic page (no agent / V2 off)
        assert "Alert" in t and "The answer" in t and "Lead with this" in t
        assert "If the council demands a compromise" in t and "What moves support" in t
        assert "Why trust it" in t
        assert "refused for misstating the policy" in t and "noise floor are not reported" in t
        assert "real-people validation plan ready" in t
    for lab in ("Which ingredients work", "Support by segment", "What people object to", "All tested messages",
                "Triage scores and budget", "Alert draft and deck", "Agent log"):
        assert lab in labels(at), lab
    assert "n/a" not in t.lower().replace("n/an", "")
    assert "share of objections" in t
    assert not re.search(r"(?i)\bdemo\b", t) or "Sample data" in t   # no demo framing (no-agent fallback: Sample data)
    assert "LIVE PAID MODE" not in t


def test_loads_fixture_mode():
    at = fresh(no_agent=True)
    check_page(at)
    assert any("Sample data" in m.value for m in at.markdown)


def test_loads_real_agent_outputs_read_only():
    os.environ["PP_NO_AGENT"] = "0"
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
    at.session_state["show_prev"] = {"austin-str-cap"}   # v2 hides runs saved before the last demo reset
    at.session_state["city"], at.session_state["view"] = "austin-str-cap", "market"   # v2: open Austin's page
    at.session_state["mode"] = "Scenario"
    at.run()
    check_page(at)
    assert not at.error


def test_degrades_without_agent():
    at = fresh()
    btn(at, "Simulate time passing").click().run()
    assert not at.exception, at.exception
    assert any("not available" in w.value for w in at.warning)
    at = fresh()
    btn(at, "Run research").click().run()
    assert not at.exception, at.exception
    assert any("Agent not available" in w.value for w in at.warning)
    at = fresh()
    btn(at, "Run triage again").click().run()
    assert not at.exception, at.exception


def test_approve_writes_marker():
    marker = ROOT / "results" / "validation_approved_austin-str-cap.json"
    existed = marker.exists()
    at = fresh()
    b = [b for b in at.button if b.label.startswith("Approve")]
    assert b
    b[0].click().run()
    assert not at.exception, at.exception
    assert marker.exists()
    if not existed:
        marker.unlink()


def test_mock_mode_no_paid_banner():
    at = fresh()
    t = texts(at)
    assert "LIVE PAID MODE" not in t and "I confirm spending" not in t
    assert not btn(at, "Run research").disabled


def test_paid_mode_banner_and_confirm_gating():
    with env(MOCK_MODE="0"):
        at = fresh()
        assert not at.exception, at.exception
        t = texts(at)
        assert "LIVE PAID MODE" in t
        assert "Estimated cost up to $5.05" in t and "$1.60" in t and "real budget remaining" in t
        assert "real" in t and "Virtual wallet" not in t
        assert btn(at, "Run research").disabled  # not confirmed; never click Run
        cb = at.checkbox(key="confirm_paid")
        assert cb.value is False
        cb.check().run()
        assert not at.exception, at.exception
        assert not btn(at, "Run research").disabled


def test_retest_skipped_view():
    run = json.loads(json.dumps(FIXTURE))
    imp = run["improve"]
    imp["comparison"], imp["retest"] = [], None
    imp["recommendation"] = {"text": "Amendments drafted but NOT tested (budget).", "tradeoff": "Untested.",
                             "recommended_message_id": "r01", "recommended_amendment_id": None}
    at = fresh(runs={run["item_id"]: run})
    assert not at.exception, at.exception
    t = texts(at)
    assert "NOT TESTED" in t and "If the council demands a compromise" in t
    assert "refused for misstating" in t


def test_partial_run_shows_calm_warning():
    run = json.loads(json.dumps(FIXTURE))
    run["error"] = {"step": "improve", "type": "RuntimeError", "message": "boom"}
    at = fresh(runs={run["item_id"]: run})
    assert not at.exception, at.exception
    assert any("stopped at the improve step" in w.value for w in at.warning)


def test_reset_button():
    at = fresh()
    assert "Reset demo" in {b.label for b in at.button}
    btn(at, "Reset demo").click().run()
    assert not at.exception, at.exception


def test_monitoring_city_view():
    at = fresh()
    pick = [b for b in at.button if b.key == "pick_denver-str-licensing"][0]
    pick.click().run()
    assert not at.exception, at.exception
    t = texts(at)
    assert "See why" in labels(at) and "Run anyway" in labels(at)
    assert "Nothing to decide yet" in t and "Run research" not in {b.label for b in at.button}
    assert "The answer" not in t
    assert len(at.tabs) == 0


def test_fixture_contract_fields():
    assert all(o.get("share_basis") == "coded_objections" for o in FIXTURE["analysis"]["top_objections"])
    assert FIXTURE["spend_planned_usdc"] == 5.05 and FIXTURE["spend_usdc"] == 0.0
    tri = json.loads((ROOT / "fixtures" / "sample_triage.json").read_text())
    by = {a["item_id"]: a for a in tri["allocations"]}
    assert by["austin-str-cap"]["approved_usdc"] == 5.05
    assert by["denver-str-licensing"]["outcome"] == "keep_monitoring"


def test_real_agent_clickthrough():
    """Only with PP_REAL_AGENT_TEST=1: mock-mode click-through with the real agent (writes results/)."""
    with env(PP_NO_AGENT=None, MOCK_MODE="1", LLM_MOCK="1"):
        at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=180)
        at.run()
        assert not at.exception, at.exception
        btn(at, "Run research").click().run()
        assert not at.exception, at.exception


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and (name != "test_real_agent_clickthrough" or os.getenv("PP_REAL_AGENT_TEST")):
            fn()
            print("ok", name)
