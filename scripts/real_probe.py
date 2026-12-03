"""ONE real Austin survey+panel round to learn Flashpoint's real response shape.

Approved by the user (2026-12-02): within the $4.00 cap, one round, ~$1.10. Uses the saved mock-run
candidates (canned Claude text) and brief; only the Flashpoint calls are real. Prints structure only.
Run: .venv/bin/python scripts/real_probe.py
"""
import json
import os
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["MOCK_MODE"] = "0"
os.environ["ALLOW_PAID"] = "1"

import config  # noqa: E402
import flashpoint_client as fp  # noqa: E402
import flashpoint_ops as ops  # noqa: E402
from contracts import make_event  # noqa: E402

N = 40
OUT = ROOT / "results" / "real_probe_summary.json"


def shape(x, depth=0):
    if depth > 3:
        return "..."
    if isinstance(x, dict):
        return {k: shape(v, depth + 1) for k, v in list(x.items())[:12]}
    if isinstance(x, list):
        return [shape(x[0], depth + 1), f"(+{len(x) - 1} more)"] if x else []
    return type(x).__name__


def main() -> None:
    spent0 = fp.total_spend()
    if spent0 + 1.15 > config.TOTAL_SPEND_CEILING:
        raise SystemExit(f"refusing: spend {spent0} + 1.15 would exceed ceiling")
    run = json.loads((ROOT / "results" / "austin-str-cap.json").read_text())
    research = run["research"]
    ids = set(research["rounds"][0]["candidate_ids"])
    cands = [c for c in research["candidates"] if c["id"] in ids]
    from steps import segments as seg_mod
    item = run["watch_item"]
    demo = ops.get_demographics(config.CITY_ZIP[item["city"]])  # cached, free
    segs = seg_mod.define_segments(demo, lambda e: None)
    context, objective = seg_mod.build_panel_context(item, segs, demo)
    summary = {"candidates": len(cands), "n": N, "spent_before": spent0}
    try:
        res = ops.run_survey_round(brief=research["survey_brief"], candidates=cands, n=N,
                                   context=context, objective=objective,
                                   emit=lambda e: print("EVENT", e.get("kind"), e.get("message")),
                                   messages_per_respondent=config.MESSAGES_PER_RESPONDENT)
        summary.update(ok=True, survey_id=res["survey_id"], panel_id=res["panel_id"],
                       records=len(res["records"]), spend_usdc=res["spend_usdc"])
        if res["records"]:
            summary["first_record_shape"] = shape(res["records"][0])
    except Exception as e:  # noqa: BLE001
        summary.update(ok=False, error=f"{type(e).__name__}: {str(e)[:400]}")
        traceback.print_exc()
    summary["spent_after"] = fp.total_spend()
    cache = sorted((ROOT / "cache").glob("panel_*.json")) + sorted((ROOT / "cache").glob("tool_survey_*.json"))
    summary["cache_files"] = [p.name for p in cache]
    OUT.write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
