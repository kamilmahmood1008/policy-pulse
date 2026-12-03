"""Constituency + entry point tests. Run: .venv/bin/python tests/test_entrypoints.py"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from v2_helpers import ROOT  # noqa: E402

from steps import analyze, entrypoints  # noqa: E402
from steps.watch import run_watch  # noqa: E402

RUN = json.loads((ROOT / "fixtures" / "sample_city_run.json").read_text())


def _austin(as_of="2026-12-02"):
    return next(i for i in run_watch(lambda e: None, as_of=as_of)["items"] if i["id"] == "austin-str-cap")


def test_constituencies():
    cons = analyze.constituencies(RUN["research"], RUN["analysis"])
    assert cons and all(c["synthetic"] and c["best_message"] and c["top_concern"] for c in cons)
    assert {c["segment"].split("=")[0] for c in cons} >= {"tenure", "age"}
    assert all(c["movability"] in ("most movable", "movable", "somewhat", "hard to move") for c in cons)
    assert sum(c["movability"] == "most movable" for c in cons) <= 2
    assert "not voter-file targeting" in analyze.CONSTITUENCY_NOTE


def test_entry_points_rank_and_guardrails():
    cons = analyze.constituencies(RUN["research"], RUN["analysis"])
    eps = entrypoints.plan(_austin(), RUN, cons, "2026-12-02")
    assert eps and [e["rank"] for e in eps] == list(range(1, len(eps) + 1))
    days = [e["days_left"] for e in eps if e["days_left"] is not None]
    assert days == sorted(days) and all(d >= 0 for d in days)
    assert all(e["disclosure"] for e in eps) and entrypoints.check(eps) == []
    kinds = {e["kind"] for e in eps}
    assert {"public_comment", "testimony", "office_meeting"} <= kinds


def test_missed_deadlines_dropped():
    cons = analyze.constituencies(RUN["research"], RUN["analysis"])
    eps = entrypoints.plan(_austin("2026-12-06"), RUN, cons, "2026-12-06")
    assert "testimony" not in {e["kind"] for e in eps}     # hearing was Dec 4


def test_check_catches_violations():
    bad = [{"id": "x", "title": "Astroturf campaign", "audience": "Councilmember Smith", "ask": "", "why": "",
            "disclosure": ""}]
    probs = entrypoints.check(bad)
    assert any("astroturf" in p for p in probs) and any("disclosure" in p for p in probs)
    assert any("names an individual" in p for p in probs)


if __name__ == "__main__":
    for n, fn in list(globals().items()):
        if n.startswith("test_"):
            fn()
            print("ok", n)
    print("all entry point tests passed")
