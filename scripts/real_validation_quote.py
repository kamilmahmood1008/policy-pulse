"""One-off, user-approved (2026-12-03): build the real-people survey on Flashpoint and get ONE Prolific quote.

Spends at most ~$1.00 (tool_survey $0.50 + panel recruit $0.50). Never launches, never pays for a cohort.
Run with: MOCK_MODE=0 ALLOW_PAID=1 .venv/bin/python scripts/real_validation_quote.py
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import flashpoint_client as fp  # noqa: E402
from steps import validate  # noqa: E402

LIMIT = 1.00

if fp.is_mock_mode() or os.getenv("ALLOW_PAID") != "1":
    sys.exit("Set MOCK_MODE=0 ALLOW_PAID=1 to make the real quote calls.")

run = json.loads((ROOT / "results" / "austin-str-cap.json").read_text())
start = fp.total_spend()
print(f"spend before: ${start:.2f}", flush=True)

v = validate.prepare(run, emit=lambda e: print("  ", e["message"], flush=True))
assert v["mode"] == "real" and v["status"] == "draft", v["status"]
v = validate.get_quote(run["item_id"], emit=lambda e: print("  ", e["message"], flush=True), allow_paid=True)

spent = round(fp.total_spend() - start, 2)
print(f"status: {v['status']}  spent this script: ${spent:.2f}", flush=True)
if v.get("error"):
    print("error:", v["error"])
print("survey_id:", v["survey"].get("survey_id"))
print(json.dumps(v.get("quote"), indent=2))
assert spent <= LIMIT + 1e-9, f"spent ${spent:.2f}, above the ${LIMIT:.2f} limit"
