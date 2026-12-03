"""Sweep lock, repeat loop and snapshot, offline. Run: .venv/bin/python tests/test_sweep_loop.py"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_live_integration import fixture_sweep  # noqa: E402

import agent  # noqa: E402
import sweep  # noqa: E402
from steps import store, sweeplock  # noqa: E402


def _lock() -> Path:
    return Path(tempfile.mkdtemp()) / "sweep.lock"


def test_lock_blocks_then_releases():
    path = _lock()
    with sweeplock.held(path):
        try:
            with sweeplock.held(path):
                raise AssertionError("second holder got the lock")
        except sweeplock.SweepBusy:
            pass
        assert path.exists()           # the loser must not delete the winner's lock
    assert not path.exists()
    try:
        with sweeplock.held(path):
            raise ValueError("boom")
    except ValueError:
        pass
    assert not path.exists()


def test_stale_locks_are_taken_over():
    path = _lock()
    old = {"pid": os.getpid(), "ts": time.time() - sweeplock.STALE_AFTER_S - 1}
    for info in (old, {"pid": 99999999, "ts": time.time()}):   # too old; owner no longer exists
        path.write_text(json.dumps(info))
        with sweeplock.held(path):
            assert json.loads(path.read_text())["pid"] == os.getpid()
    path.write_text("")                                        # just created, not yet written
    assert not sweeplock.is_stale(path)


def test_parse_every():
    assert sweep.parse_every("4h") == 14400 and sweep.parse_every("5m") == 300
    for bad in ("4", "1m", "soon", ""):
        try:
            sweep.parse_every(bad)
            raise AssertionError(bad)
        except argparse.ArgumentTypeError:
            pass


def test_loop_survives_busy_and_failures():
    calls, waits, said = [], [], []
    outcomes = [sweeplock.SweepBusy("another sweep is already running"), OSError("offline"), None]

    def fake(**kw):
        calls.append(kw)
        if outcomes[len(calls) - 1]:
            raise outcomes[len(calls) - 1]

    real, sweep.run_sweep = sweep.run_sweep, fake
    try:
        sweep.loop(300, count=3, emit=said.append, sleep=waits.append)
    finally:
        sweep.run_sweep = real
    assert len(calls) == 3 and waits == [300, 300]
    assert any(m.startswith("Skipped") for m in said) and any(m.startswith("Sweep failed: OSError") for m in said)


def _count(db: Path) -> int:
    conn = sqlite3.connect(db)
    n = conn.execute("SELECT COUNT(*) FROM docs").fetchone()[0]
    conn.close()
    return n


def test_two_sweeps_no_duplicates_and_snapshot_loads():
    with fixture_sweep() as (tmp, run):
        db = Path(tempfile.mkdtemp()) / "live.sqlite"
        args = {"use_llm": False, "emit": lambda m: None, "db_path": db}
        first = sweep.run_sweep(**args)
        stored = _count(db)
        second = sweep.run_sweep(**args)
        assert first["sweep"]["new_docs"] == stored > 0
        assert second["sweep"]["new_docs"] == 0 and _count(db) == stored and second["alerts_new"] == []
        assert not sweep.lock_path(db).exists()
        with sweeplock.held(sweep.lock_path(db)):
            try:
                sweep.run_sweep(**args)
                raise AssertionError("swept while locked")
            except sweeplock.SweepBusy:
                pass
        folder = sweep.snapshot(db)
        assert _count(folder / "signals.sqlite") == stored
        (tmp / "live" / "latest.json").unlink()      # the demo laptop lost its live data
        old = os.environ.get("LIVE_SNAPSHOT")
        os.environ["LIVE_SNAPSHOT"] = str(folder)
        try:
            state = agent.live_state()
        finally:
            os.environ.pop("LIVE_SNAPSHOT") if old is None else os.environ.__setitem__("LIVE_SNAPSHOT", old)
        assert state["sweep"]["sweep_id"] == second["sweep"]["sweep_id"] and len(state["items"]) == 8
    assert store.DB_PATH.name == "signals.sqlite"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
