"""Real-platform shape tests, all FREE: the brief design and the parser/ops against the REAL cached
probe responses (cache/*.json). Run: .venv/bin/python tests/test_survey_real_shape.py"""
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["MOCK_MODE"] = "1"
os.environ["LLM_MOCK"] = "1"

import config  # noqa: E402
import flashpoint_client as fp  # noqa: E402
import flashpoint_ops as ops  # noqa: E402
import flashpoint_parse as parse  # noqa: E402
from steps import survey  # noqa: E402

BUILD = ROOT / "cache" / "tool_survey_48f1c94a7121a770.json"
PANEL = ROOT / "cache" / "panel_7979c1cc1592e7e1.json"
FETCH = ROOT / "cache" / "tool_survey_09ad843949b6b0e8.json"
ITEM = {"city": "Austin, TX", "proposal": {"title": "90-night cap", "summary": "Caps non-owner-occupied rentals."}}


def cands(k=6):
    c = [{"id": "c00", "text": "Neutral description.", "anchor": "control", "dims": {}},
         {"id": "n00", "text": "Weak irrelevant text.", "anchor": "negative_control", "dims": {}}]
    c += [{"id": f"m{i:02d}", "text": f"Message number {i} about housing.", "dims": {}} for i in range(1, k)]
    return c


def test_brief_is_linear_and_complete():
    c = cands()
    b = survey.build_brief(ITEM, c, [], 4)
    assert b == survey.build_brief(ITEM, c, [], 99)                      # arg ignored, deterministic
    body = "\n".join(l for l in b.splitlines() if not l.startswith("HARD CONSTRAINTS"))
    for word in ("rotat", "ROT", "random", "shuffle", "condition", "variable", "quota"):
        assert word.lower() not in body.lower(), word
    assert "no randomization" in b and "no display logic" in b and "no variables" in b and "no quotas" in b
    assert "disqualify" in b                                           # only inside the negative rule
    for cand in c:
        assert f"- {cand['id']}" in b and cand["text"] in b
        for lab in ("post_", "open_"):
            assert f"{lab}{cand['id']}" in b
        # credibility questions are off by default (survey length vs Flashpoint's 600 s build limit)
        assert (f"cred_{cand['id']}" in b) == config.SURVEY_ASK_CREDIBILITY
    for lab in ("[baseline]", "[concern]", "[d_tenure]", "[d_age]", "[d_income]"):
        assert lab in b
    assert "1 = renter, 2 = owner" in b
    assert "1 = 18-34, 2 = 35-54, 3 = 55+" in b
    assert "1 = <75k, 2 = 75-150k, 3 = 150k+" in b
    order = survey.fixed_order(c)
    assert order[0] == "c00" and sorted(order) == sorted(x["id"] for x in c)
    listed = re.findall(r"^- ([a-z]\d\d)", b, flags=re.M)
    assert listed == order                                               # messages listed in display order
    assert survey.fixed_order(c) == order and survey.fixed_order(c, seed=8) != order


def test_parse_real_fetch():
    result = json.loads(FETCH.read_text())["result"]
    warns = []
    recs = parse.parse_fetched_responses(result, warnings=warns)
    assert len(recs) == 40
    assert any("NOT verified" in w for w in warns)
    for r in recs:
        assert r["exposures"] == ["c00"] and list(r["post"]) == ["c00"]
        assert isinstance(r["post"]["c00"], int) and 1 <= r["baseline"] <= 5
        assert set(r["segment_keys"]) == {"tenure", "age", "income"}
        assert r["segment_keys"]["tenure"] in ("renter", "owner")
        assert r["segment_keys"]["age"] in ("18-34", "35-54", "55+")
        assert r["segment_keys"]["income"] in ("<75k", "75-150k", "150k+")
        assert r["open_ended"]["c00"] and r["biggest_concern"]
    first = recs[0]                                                     # raw: baseline 2, tenure 1, age 1, income 1
    assert first["baseline"] == 2 and first["segment_keys"] == {"tenure": "renter", "age": "18-34", "income": "<75k"}
    inner = fp.unwrap(result)                                           # also works on the inner dict / bare text
    assert len(parse.parse_fetched_responses(inner)) == 40
    assert len(parse.parse_fetched_responses(inner["final_text"])) == 40
    # candidates filter keeps c00 as known
    assert len(parse.parse_fetched_responses(result, cands())) == 40


def test_parse_truncated_and_odd():
    text = ('Here you go:\n```json\n[\n {"respondent_id": "a", "answers": {"baseline": "3", "post_m01": "4", '
            '"d_tenure": "2", "d_age": "3", "d_income": "9"}},\n {"respondent_id": "b", "answers": {"baseline": "2", "post_m0')
    w = []
    recs = parse.parse_fetched_responses({"final_text": text}, warnings=w)
    assert [r["respondent_id"] for r in recs] == ["a"]                  # partial respondent dropped
    assert recs[0]["segment_keys"] == {"tenure": "owner", "age": "55+"} and recs[0]["post"] == {"m01": 4}
    assert any("truncated" in x for x in w) and any("could not be mapped" in x for x in w)
    assert parse.parse_fetched_responses("no json here") == []
    assert parse.parse_fetched_responses(None) == []
    ok = '[{"respondent_id": "x", "answers": {"baseline": "4"}}] trailing prose'
    assert len(parse.parse_fetched_responses(ok)) == 1


def _replay(calls, tool, args, **kw):
    calls.append(tool)
    if tool == "panel":
        return json.loads(PANEL.read_text())["result"]
    if "survey_id" in args:
        return json.loads(FETCH.read_text())["result"]
    return json.loads(BUILD.read_text())["result"]


def _real_round(candidates, spend=0.0):
    calls, events = [], []
    saved = (fp.call_tool, fp.total_spend, fp._read_cache)
    fp.call_tool = lambda tool, args, **kw: _replay(calls, tool, args, **kw)
    fp.total_spend = lambda: spend
    fp._read_cache = lambda *a: None
    try:
        res = ops._run_survey_round_real("brief", candidates, 40, "ctx", "obj", events.append, True)
    finally:
        fp.call_tool, fp.total_spend, fp._read_cache = saved
    return res, calls, events


def test_real_round_replay_control_only_stops():
    c = cands(3)
    try:
        _real_round(c)
        raise AssertionError("expected EmptyRoundError")
    except ops.EmptyRoundError as e:
        assert "control" in str(e)
    # same real data is fine when only the control was sent
    res, calls, events = _real_round([c[0]])
    assert calls == ["tool_survey", "panel", "tool_survey"]
    assert len(res["records"]) == 40 and res["mock"] is False
    assert res["panel_id"] == "01a23580-9749-7a0f-96d4-4c7735064d4f" and res["run_id"]
    assert any(e["kind"] == "warning" and "NOT verified" in e["message"] for e in events)
    assert {e["data"]["tool"] for e in events if e["kind"] == "spend"} == {"tool_survey", "panel"}


def test_real_round_ceiling_precheck():
    saved = (fp.call_tool, fp.total_spend, fp._read_cache)
    called = []
    fp.call_tool = lambda *a, **k: called.append(1)
    fp.total_spend = lambda: config.TOTAL_SPEND_CEILING - config.ROUND_COST + 0.01
    fp._read_cache = lambda *a: None
    try:
        ops._run_survey_round_real("brief", cands(), 10, "c", "o", lambda e: None, True)
        raise AssertionError("expected SpendCeilingExceeded")
    except fp.SpendCeilingExceeded:
        assert not called
    finally:
        fp.call_tool, fp.total_spend, fp._read_cache = saved


def test_fetch_brief_is_cache_compatible_with_probe():
    d = json.loads(FETCH.read_text())
    assert ops.fetch_brief(d["args"]["survey_id"], "01a23580-9749-7a0f-96d4-4c7735064d4f",
                           "01a23580-9754-7762-ab1b-2f4fb3ceb276", 40) == d["args"]["brief"]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all real-shape tests passed")
