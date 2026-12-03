"""Fetch the respondent-level answers of the ONE paid probe round (single $0.50 tool_survey call).

Approved cap: $4.00 total. Spend before this call: $1.15; after: $1.65. One attempt only; the raw
response is cached by flashpoint_client. Prints structure only.
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["MOCK_MODE"] = "0"

import config  # noqa: E402
import flashpoint_client as fp  # noqa: E402

summary = json.loads((ROOT / "results" / "real_probe_summary.json").read_text())
SURVEY_ID = summary["survey_id"]
# panel/run ids come from the cached panel response
panel = json.loads(next((ROOT / "cache").glob("panel_*.json")).read_text())
inner = json.loads(panel["result"]["content"][0]["text"])
rr = inner["run_result"]["result"]
PANEL_ID, RUN_ID = rr["panel_id"], rr["analytics_scope"]["run_id"]

BRIEF = (
    f"Do not change the survey. For survey_id {SURVEY_ID}, scoped to panel_id={PANEL_ID} and run_id={RUN_ID}, "
    "retrieve the respondent-level responses for ALL 40 respondents (one row per respondent, one column per "
    "question label, using the exact labels: baseline, post_<id>, cred_<id>, open_<id>, concern, d_tenure, "
    "d_age, d_income, and rot if present). Do NOT summarize or aggregate. In your final answer, output the raw "
    "rows as a single JSON array of objects (one object per respondent: {\"respondent_id\": ..., \"answers\": "
    "{label: value}}), complete and untruncated. If the full table cannot fit, output as many whole respondents "
    "as fit and say how many."
)
args = {"brief": BRIEF, "survey_id": SURVEY_ID}

if fp.total_spend() + 0.50 > config.TOTAL_SPEND_CEILING:
    raise SystemExit("refusing: would exceed ceiling")
res = fp.call_tool("tool_survey", args, allow_paid=True, on_event=print)
inner = fp.unwrap(res)
r = inner.get("result", inner) if isinstance(inner, dict) else {}
txt = r.get("final_text", "") if isinstance(r, dict) else str(inner)[:500]
print("final_text length:", len(txt))
print("spend now:", fp.total_spend())
(ROOT / "results" / "real_probe_fetch_summary.json").write_text(json.dumps(
    {"final_text_len": len(txt), "spend_total": fp.total_spend(), "head": txt[:600]}, indent=2))
