"""Batched answer fetch (offline): >50 respondents are fetched in batches, merged and de-duplicated."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import flashpoint_client as fp  # noqa: E402
import flashpoint_ops as ops  # noqa: E402

CANDS = [{"id": "c00"}, {"id": "m01"}]


def _rows(ids):
    return [{"respondent_id": f"r{i:03d}", "answers": {"baseline": "3", "post_c00": "3", "post_m01": "4",
                                                      "concern": "rent", "d_tenure": "1", "d_age": "2",
                                                      "d_income": "1"}} for i in ids]


def _fake(batches):
    calls = []

    def call_tool(tool, args, allow_paid=None, on_event=None):
        calls.append(args["brief"])
        rows = batches[len(calls) - 1]
        return {"result": {"final_text": "```json\n" + json.dumps(rows) + "\n```"}}
    return call_tool, calls


def test_batches_and_dedup():
    orig = fp.call_tool, fp.total_spend
    # second batch overlaps the first by one respondent (r050)
    fake, calls = _fake([_rows(range(1, 51)), _rows(range(50, 101))])
    fp.call_tool, fp.total_spend = fake, (lambda: 0.0)
    try:
        warns = []
        recs = ops._fetch_answers("s", "p", "r", 100, CANDS, lambda e: None, lambda s: None, warns.append)
    finally:
        fp.call_tool, fp.total_spend = orig
    assert len(calls) == 2, calls
    assert "respondents number 1 to 50" in calls[0] and "respondents number 51 to 100" in calls[1]
    assert "Do NOT include open_<id>" in calls[0]
    assert len(recs) == 100 and len({r["respondent_id"] for r in recs}) == 100
    assert recs[0]["post"] == {"c00": 3, "m01": 4} and recs[0]["biggest_concern"] == "rent"


def test_small_round_single_call_unchanged():
    orig = fp.call_tool, fp.total_spend
    fake, calls = _fake([_rows(range(1, 41))])
    fp.call_tool, fp.total_spend = fake, (lambda: 0.0)
    try:
        recs = ops._fetch_answers("s", "p", "r", 40, CANDS, lambda e: None, lambda s: None, lambda w: None)
    finally:
        fp.call_tool, fp.total_spend = orig
    assert len(calls) == 1 and calls[0] == ops.fetch_brief("s", "p", "r", 40)   # probe cache key preserved
    assert len(recs) == 40


def test_real_records_lift_toward_company_position():
    """Real answers rate support for the CAP; a message that lowers support is a positive lift."""
    from steps import stats
    rows = [{"respondent_id": f"r{i}", "answers": {"baseline": "4", "post_c00": "4", "post_m01": "2",
                                                  "d_tenure": "1", "d_age": "1", "d_income": "1"}} for i in range(6)]
    import flashpoint_parse
    recs = flashpoint_parse.parse_fetched_responses({"final_text": json.dumps(rows)}, CANDS)
    assert all(r["lift_sign"] == -1 for r in recs)
    assert stats.lift(recs, "m01") == 2.0          # support for the cap fell 4 -> 2: toward the message
    mock = [{"baseline": 3, "post": {"c00": 3, "m01": 4}}]   # mock convention unchanged (no lift_sign)
    assert stats.lift(mock, "m01") == 1.0


if __name__ == "__main__":
    test_real_records_lift_toward_company_position()
    test_batches_and_dedup()
    test_small_round_single_call_unchanged()
    print("test_fetch_batches: all passed")
