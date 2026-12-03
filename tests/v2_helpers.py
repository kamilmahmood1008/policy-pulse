"""Shared helpers for v2 tests: run the agent against a throwaway results/ directory."""
from __future__ import annotations

import os
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("MOCK_MODE", "1")
os.environ.setdefault("LLM_MOCK", "1")
os.environ.setdefault("PP_OFFLINE", "1")
os.environ.setdefault("PP_SEED_LIVE", "0")
os.environ.setdefault("PP_START_DAY2", "0")  # tests start on Dec 1; the hosted demo opens on Dec 2  # tests start Live mode empty; the hosted demo seeds from demo/live_seed   # outreach contact research must not touch the network in tests


@contextmanager
def temp_results():
    from steps import learn
    import agent
    tmp = Path(tempfile.mkdtemp())
    old = (learn.RESULTS, learn.TRIAGE_FILE, learn.STATE_FILE)
    learn.RESULTS, learn.TRIAGE_FILE, learn.STATE_FILE = tmp, tmp / "triage.json", tmp / "state.json"
    agent._WATCH_CACHE.clear()
    try:
        yield tmp
    finally:
        learn.RESULTS, learn.TRIAGE_FILE, learn.STATE_FILE = old
        agent._WATCH_CACHE.clear()
