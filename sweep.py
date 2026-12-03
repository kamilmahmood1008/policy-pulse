"""Live mode sweep: fetch real public sources for the 8 markets and store what is new.

  .venv/bin/python sweep.py --once [--markets austin,denver] [--no-llm] [--since 2026-11-01]
  .venv/bin/python sweep.py --loop --every 4h        # foreground loop for a terminal tab
  .venv/bin/python sweep.py --snapshot               # freeze the current live state for an offline demo
  .venv/bin/python sweep.py --status

Live data stays under data/live/ and results/live/; Scenario mode files are never touched.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

import certifi
import httpx

import config
from steps import aggregate, classify, learn, sources, store, sweeplock
from steps.sources import legistar, news_rss

PAUSE_BETWEEN_MARKETS_S = 2   # be polite to the free feeds
MIN_LOOP_EVERY_S = 5 * 60
PROFILE_PATH = Path(__file__).resolve().parent / "company_profile.json"
USER_AGENT = "policy-pulse-research/0.1 (hackathon prototype)"
ADAPTERS = {"news_rss": news_rss.fetch_live, "legistar": legistar.fetch_live}


def today_et() -> str:
    return datetime.now(ZoneInfo("America/New_York")).date().isoformat()


def make_client() -> httpx.Client:
    return httpx.Client(timeout=20, follow_redirects=True, verify=certifi.where(),
                        headers={"User-Agent": USER_AGENT})


def adapters_for(cfg: dict) -> list[str]:
    return [n for n in ADAPTERS if n != "legistar" or cfg.get("legistar")]


def fetch_market(conn, key: str, cfg: dict, since: str, client, sweep_ts: str, emit: Callable) -> int:
    """Run every adapter for one market; returns the number of new documents."""
    parts, total = [], 0
    for name in adapters_for(cfg):
        try:
            docs = ADAPTERS[name](key, cfg, since, client)
        except Exception as e:  # noqa: BLE001 - belt and braces: adapters should not raise
            store.log_error(key, name, f"{type(e).__name__}: {e}")
            docs = []
        new = store.upsert_docs(conn, docs, sweep_ts)
        total += new
        dropped = sum(not d.get("prefilter_pass", True) for d in docs)
        extra = f", {dropped} filtered out" if dropped else ""
        parts.append(f"{name.removesuffix('_rss')} {len(docs)} ({new} new{extra})")
    failed = [e["source"] for e in store.errors() if e["market"] == key]
    emit(f"{cfg['city']}: " + ", ".join(parts) + (f"  [errors: {', '.join(failed)}]" if failed else ""))
    return total


def run_sweep(markets: list[str] | None = None, use_llm: bool | None = None, emit: Callable = print,
              since: str | None = None, db_path=None) -> dict:
    """One sweep, holding the lock. Raises sweeplock.SweepBusy if another sweep is running."""
    with sweeplock.held(lock_path(db_path)):
        return _sweep(markets, use_llm, emit, since, db_path)


def lock_path(db_path=None) -> Path:
    return Path(db_path or store.DB_PATH).parent / "sweep.lock"


def _sweep(markets, use_llm, emit: Callable, since, db_path) -> dict:
    """Fetch -> store -> classify -> aggregate -> score and alert. Writes results/live/latest.json."""
    import agent

    use_llm = config.classify_llm() if use_llm is None else use_llm
    live = sources.live_registry()
    keys = markets or list(live["markets"])
    unknown = [k for k in keys if k not in live["markets"]]
    if unknown:
        raise KeyError(f"unknown market(s) {unknown}; known: {list(live['markets'])}")
    days = int(live["lookback_days"])
    since = since or (date.fromisoformat(today_et()) - timedelta(days=days)).isoformat()
    conn = store.connect(db_path)
    sweep_id = store.start_sweep(conn, keys)
    ts, new = store.now_iso(), 0
    with make_client() as client:
        for n, key in enumerate(keys):
            if n:
                time.sleep(PAUSE_BETWEEN_MARKETS_S)
            cfg = {**live["markets"][key], "keywords": live["keywords"], "lookback_days": days,
                   "legistar_lookback_days": live.get("legistar_lookback_days", 365), "today": today_et()}
            new += fetch_market(conn, key, cfg, since, client, ts, emit)
    labels = classify.classify_pending(conn, use_llm, emit)
    as_of = today_et()
    items = aggregate.build_live_items(conn, as_of, live, json.loads(PROFILE_PATH.read_text()))
    before = {a["id"] for a in learn.load_live_alerts()}
    risk = agent.live_portfolio_risk(items, as_of)
    alerts_new = [a for a in learn.load_live_alerts() if a["id"] not in before]
    store.finish_sweep(conn, sweep_id, new_docs=new, classified=labels["llm"] + labels["keyword"],
                       llm_cost_usd=labels["cost_usd"])
    info = {**store.last_sweep(conn), "as_of": as_of, "labels": labels, **aggregate.totals(conn, items, as_of, days)}
    conn.close()
    latest = {"sweep": info, "items": items, "risk": risk, "alerts_new": alerts_new}
    learn.save_live_latest(latest)
    emit(f"Scored {len(risk)} markets, {len(alerts_new)} new alerts. Haiku cost ${labels['cost_usd']:.4f}.")
    latest["investigated"] = agent.auto_investigate_live(latest, emit)
    return latest


def snapshot(db_path=None) -> Path:
    """Freeze the current live state (latest.json, alerts, document store) for an offline demo."""
    latest = learn.live_dir() / "latest.json"
    if not latest.exists():
        raise SystemExit("Nothing to snapshot yet. Run: python sweep.py --once")
    out = learn.live_dir() / f"snapshot-{datetime.now():%Y%m%d-%H%M%S}"
    out.mkdir(parents=True, exist_ok=True)
    for name in ("latest.json", "alerts.json"):
        src = learn.live_dir() / name
        if src.exists():
            shutil.copy2(src, out / name)
    src_db = store.connect(db_path)
    dst = sqlite3.connect(out / "signals.sqlite")
    src_db.backup(dst)
    dst.close()
    src_db.close()
    return out


def parse_every(text: str) -> int:
    """"4h", "5m" or "300s" -> seconds. At least 5 minutes, to stay polite to the free feeds."""
    unit = {"h": 3600, "m": 60, "s": 1}.get(text[-1:].lower())
    if unit is None or not text[:-1].isdigit():
        raise argparse.ArgumentTypeError(f"use a number followed by h, m or s (e.g. 4h), not {text!r}")
    seconds = int(text[:-1]) * unit
    if seconds < MIN_LOOP_EVERY_S:
        raise argparse.ArgumentTypeError("the shortest interval is 5m")
    return seconds


def loop(every_s: int, count: int | None = None, emit: Callable = print, sleep: Callable = time.sleep,
         **sweep_args) -> None:
    """Sweep, wait, repeat. A busy lock or a failed sweep is reported and the loop carries on."""
    done = 0
    while True:
        emit(f"[{datetime.now():%b %d %H:%M}] sweep starting")
        try:
            run_sweep(emit=emit, **sweep_args)
        except sweeplock.SweepBusy as e:
            emit(f"Skipped: {e}.")
        except Exception as e:  # noqa: BLE001 - an overnight loop must survive one bad sweep
            emit(f"Sweep failed: {type(e).__name__}: {str(e)[:200]}")
        done += 1
        if count and done >= count:
            return
        emit(f"Next sweep at {datetime.now() + timedelta(seconds=every_s):%H:%M}. Ctrl+C to stop.")
        sleep(every_s)


def print_status(db_path=None) -> None:
    conn = store.connect(db_path)
    last = store.last_sweep(conn)
    if not last:
        print("No sweep yet. Run: python sweep.py --once")
    else:
        print(f"Last sweep {last['sweep_id']} finished {last['finished']}: {last['new_docs']} new documents, "
              f"{len(last['errors'])} errors, {last['classified'] or 0} classified, "
              f"Haiku ${last['llm_cost_usd'] or 0:.4f}")
        for e in last["errors"]:
            print(f"  error {e['market']}/{e['source']}: {e['msg']}")
    for c in store.counts(conn):
        print(f"  {c['market']:12} {c['source']:9} {c['total']:4} stored, {c['dropped'] or 0:3} prefiltered out")
    conn.close()


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description="Policy Pulse live sweep")
    ap.add_argument("--once", action="store_true", help="run one sweep")
    ap.add_argument("--loop", action="store_true", help="sweep repeatedly until stopped")
    ap.add_argument("--every", type=parse_every, default="4h", help="loop interval, e.g. 4h or 5m (default 4h)")
    ap.add_argument("--count", type=int, help="stop the loop after this many sweeps")
    ap.add_argument("--snapshot", action="store_true", help="freeze the current live state for offline demo")
    ap.add_argument("--status", action="store_true", help="show the last sweep and stored counts")
    ap.add_argument("--markets", help="comma-separated market keys")
    ap.add_argument("--no-llm", action="store_true", help="keyword classification only")
    ap.add_argument("--since", help="ISO date; default is today minus the lookback window")
    a = ap.parse_args(argv)
    args = {"markets": a.markets.split(",") if a.markets else None,
            "use_llm": False if a.no_llm else None, "since": a.since}
    if a.loop:
        try:
            loop(a.every, a.count, **args)
        except KeyboardInterrupt:
            print("\nLoop stopped.")
    elif a.once:
        try:
            run_sweep(**args)
        except sweeplock.SweepBusy as e:
            raise SystemExit(f"Not swept: {e}.")
    if a.snapshot:
        print(f"Snapshot saved. To demo from it: LIVE_SNAPSHOT={snapshot()}")
    if a.status or not (a.once or a.loop or a.snapshot):
        print_status()


if __name__ == "__main__":
    main()
