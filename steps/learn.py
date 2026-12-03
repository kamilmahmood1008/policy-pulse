"""Learn: persist per-city results and triage; serve the portfolio view.

Real runs are saved to results/<item_id>.json. Other cities in the portfolio view come from
results/seed_portfolio.json and are ALWAYS labeled seeded (illustrative, not researched).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"
SEED = RESULTS / "seed_portfolio.json"
TRIAGE_FILE = RESULTS / "triage.json"
STATE_FILE = RESULTS / "state.json"


def _alerts_file() -> Path:
    return RESULTS / "alerts.json"   # resolved at call time so tests can point RESULTS at a temp dir


def _read(p: Path):
    return json.loads(p.read_text()) if p.exists() else None


def _write(p: Path, data) -> None:
    RESULTS.mkdir(exist_ok=True)
    p.write_text(json.dumps(data, indent=2, default=str))


def _run_path(item_id: str) -> Path:
    """Scenario runs: results/<item_id>.json. Live-market runs (ids "live-..."): results/live/runs/."""
    if item_id.startswith("live-"):
        return live_dir() / "runs" / f"{item_id}.json"
    return RESULTS / f"{item_id}.json"


def save_city_run(run: dict) -> Path:
    p = _run_path(run["item_id"])
    p.parent.mkdir(parents=True, exist_ok=True)
    run = {**run, "saved_at": datetime.now(timezone.utc).isoformat()}
    _write(p, run)
    return p


def load_city_run(item_id: str) -> dict | None:
    return _read(_run_path(item_id))


def live_runs() -> dict[str, dict]:
    """Every saved live-market research run, by item id."""
    folder = live_dir() / "runs"
    return {p.stem: json.loads(p.read_text()) for p in sorted(folder.glob("live-*.json"))} if folder.exists() else {}


def save_triage(triage: dict) -> None:
    _write(TRIAGE_FILE, triage)


def load_triage() -> dict | None:
    return _read(TRIAGE_FILE)


def load_state() -> dict:
    st = _read(STATE_FILE) or {"later_applied": False, "fired": []}
    st.setdefault("as_of", None)          # None = the demo start date (config.DEMO_START)
    st.setdefault("risk_history", {})     # sim date -> {item_id: score}
    return st


def save_state(state: dict) -> None:
    _write(STATE_FILE, state)


def reset_state() -> None:
    """Forget simulated time (later events) and the saved triage so the next run starts clean.
    Saved per-city results are kept: they may hold paid research."""
    for p in (STATE_FILE, TRIAGE_FILE, _alerts_file()):
        p.unlink(missing_ok=True)


def mark_reset() -> str:
    """Record when the demo was last reset. Saved city runs older than this are hidden from the live demo
    view (they stay on disk and can be shown on request)."""
    ts = datetime.now(timezone.utc).isoformat()
    _write(RESULTS / "demo_epoch.json", {"reset_at": ts})
    return ts


def load_reset_at() -> str | None:
    return (_read(RESULTS / "demo_epoch.json") or {}).get("reset_at")


def load_alerts() -> list[dict]:
    return _read(_alerts_file()) or []


def save_alerts(alerts: list[dict]) -> None:
    _write(_alerts_file(), alerts)


# --------------------------------------------------------------------------- #
# Live mode (real sources): its own folder, never the scenario files above
# --------------------------------------------------------------------------- #
def live_dir() -> Path:
    return RESULTS / "live"          # resolved at call time, like _alerts_file()


def _write_live(name: str, data) -> Path:
    live_dir().mkdir(parents=True, exist_ok=True)
    p = live_dir() / name
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, default=str))
    tmp.replace(p)                   # atomic: the UI never reads a half-written file
    return p


def load_live_state() -> dict:
    st = _read(live_dir() / "state.json") or {}
    st.setdefault("risk_history", {})
    return st


def save_live_state(state: dict) -> None:
    _write_live("state.json", state)


def load_live_alerts() -> list[dict]:
    return _read(live_dir() / "alerts.json") or []


def save_live_alerts(alerts: list[dict]) -> None:
    _write_live("alerts.json", alerts)


def save_live_latest(data: dict) -> Path:
    return _write_live("latest.json", data)


def load_portfolio() -> list[dict]:
    """Rows: city, item_id, outcome, approved_usdc, status, seeded (bool), last_run."""
    rows: list[dict] = []
    triage = load_triage()
    covered: set[str] = set()
    if triage:
        for a in triage.get("allocations", []):
            run = load_city_run(a.get("item_id", ""))
            rows.append({
                "city": a.get("city"), "item_id": a.get("item_id"),
                "outcome": a.get("outcome"), "approved_usdc": a.get("approved_usdc", 0.0),
                "status": "researched" if run and run.get("research") else "triaged",
                "seeded": False,
                "last_run": (run or {}).get("saved_at"),
                "mock": bool((run or {}).get("mock_mode", True)),
            })
            covered.add(a.get("city", ""))
    for s in (_read(SEED) or {}).get("cities", []):
        if s["city"] not in covered:
            rows.append({**s, "seeded": True, "item_id": None, "last_run": None, "mock": True})
    return rows
