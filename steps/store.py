"""STORE: SQLite for Live mode (data/live/signals.sqlite). Documents are deduplicated by doc_id; each
sweep is logged. Adapter errors are collected in memory and written onto the sweep row."""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "live" / "signals.sqlite"

SCHEMA = """
CREATE TABLE IF NOT EXISTS docs (
  doc_id TEXT PRIMARY KEY, market TEXT NOT NULL, source TEXT NOT NULL, kind TEXT NOT NULL,
  native_id TEXT, published TEXT NOT NULL, first_seen TEXT NOT NULL,
  title TEXT, url TEXT, text TEXT, publisher TEXT, meta TEXT,
  prefilter_pass INTEGER NOT NULL DEFAULT 1,
  classification TEXT, classified_at TEXT
);
CREATE INDEX IF NOT EXISTS docs_market_pub ON docs(market, published);
CREATE TABLE IF NOT EXISTS sweeps (
  sweep_id TEXT PRIMARY KEY, started TEXT, finished TEXT, markets TEXT,
  new_docs INTEGER, classified INTEGER, errors TEXT, llm_cost_usd REAL
);
"""

_ERRORS: list[dict] = []


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def connect(path=None) -> sqlite3.Connection:
    p = Path(path or DB_PATH)
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(p, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def _row(r: sqlite3.Row) -> dict:
    d = dict(r)
    d["meta"] = json.loads(d.get("meta") or "{}")
    d["classification"] = json.loads(d["classification"]) if d.get("classification") else None
    return d


def upsert_docs(conn: sqlite3.Connection, docs: list[dict], sweep_ts: str) -> int:
    """Insert unseen documents; returns how many were new. first_seen is never overwritten. A known doc
    whose agenda status or hints changed gets the new meta and is queued for reclassification."""
    new = 0
    for d in docs:
        meta = d.get("meta") or {}
        old = conn.execute("SELECT meta FROM docs WHERE doc_id=?", (d["doc_id"],)).fetchone()
        if old is None:
            conn.execute(
                "INSERT INTO docs (doc_id, market, source, kind, native_id, published, first_seen, title, url,"
                " text, publisher, meta, prefilter_pass) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (d["doc_id"], d["market"], d["source"], d["kind"], d.get("native_id"), d["published"], sweep_ts,
                 d.get("title"), d.get("url"), (d.get("text") or "")[:2000], d.get("publisher"),
                 json.dumps(meta), int(d.get("prefilter_pass", True))))
            new += 1
            continue
        if d.get("prefilter_pass", True):
            # The same link first arrived as another market's noise: hand it to the market it is about.
            conn.execute("UPDATE docs SET market=?, prefilter_pass=1 WHERE doc_id=? AND prefilter_pass=0",
                         (d["market"], d["doc_id"]))
        was = json.loads(old["meta"] or "{}")
        if was != meta:      # keep meta current: agenda recency is judged by meta.modified
            conn.execute("UPDATE docs SET meta=? WHERE doc_id=?", (json.dumps(meta), d["doc_id"]))
        if any(was.get(k) != meta.get(k) for k in ("matter_status", "stage_hint", "vote_date_hint")):
            conn.execute("UPDATE docs SET classification=NULL, classified_at=NULL WHERE doc_id=?", (d["doc_id"],))
    conn.commit()
    return new


def unclassified(conn: sqlite3.Connection, limit: int = 200, include_keyword: bool = False) -> list[dict]:
    """Documents awaiting a label. include_keyword also returns keyword-labelled ones, so a later LLM
    sweep can upgrade them."""
    redo = " OR json_extract(classification, '$.method')='keyword'" if include_keyword else ""
    q = (f"SELECT * FROM docs WHERE prefilter_pass=1 AND (classification IS NULL{redo})"
         " ORDER BY market, published DESC, doc_id LIMIT ?")
    return [_row(r) for r in conn.execute(q, (limit,))]


def set_classification(conn: sqlite3.Connection, doc_id: str, cls: dict) -> None:
    conn.execute("UPDATE docs SET classification=?, classified_at=? WHERE doc_id=?",
                 (json.dumps(cls), now_iso(), doc_id))
    conn.commit()


def docs_for(conn: sqlite3.Connection, market: str, since: str) -> list[dict]:
    """Prefilter-passing documents published, or (agenda records) last modified, on or after `since`;
    newest first. Pass since="" for everything stored, including Legistar history."""
    q = "SELECT * FROM docs WHERE market=? AND prefilter_pass=1 ORDER BY published DESC, doc_id"
    rows = [_row(r) for r in conn.execute(q, (market,))]
    return [d for d in rows if max(d["published"], d["meta"].get("modified") or "") >= since]


def counts(conn: sqlite3.Connection) -> list[dict]:
    """Per market and source: stored documents, and how many the prefilter dropped."""
    q = ("SELECT market, source, COUNT(*) AS total, SUM(prefilter_pass=0) AS dropped FROM docs"
         " GROUP BY market, source ORDER BY market, source")
    return [dict(r) for r in conn.execute(q)]


# --------------------------------------------------------------------------- #
# Sweeps and errors
# --------------------------------------------------------------------------- #
def start_sweep(conn: sqlite3.Connection, markets: list[str]) -> str:
    _ERRORS.clear()
    sweep_id = uuid.uuid4().hex[:12]
    conn.execute("INSERT INTO sweeps (sweep_id, started, markets) VALUES (?,?,?)",
                 (sweep_id, now_iso(), json.dumps(markets)))
    conn.commit()
    return sweep_id


def finish_sweep(conn: sqlite3.Connection, sweep_id: str, new_docs: int = 0, classified: int = 0,
                 llm_cost_usd: float = 0.0) -> None:
    conn.execute("UPDATE sweeps SET finished=?, new_docs=?, classified=?, errors=?, llm_cost_usd=?"
                 " WHERE sweep_id=?",
                 (now_iso(), new_docs, classified, json.dumps(_ERRORS), llm_cost_usd, sweep_id))
    conn.commit()


def last_sweep(conn: sqlite3.Connection) -> dict | None:
    """The most recent FINISHED sweep."""
    r = conn.execute("SELECT * FROM sweeps WHERE finished IS NOT NULL ORDER BY finished DESC LIMIT 1").fetchone()
    if r is None:
        return None
    d = dict(r)
    d["markets"] = json.loads(d.get("markets") or "[]")
    d["errors"] = json.loads(d.get("errors") or "[]")
    return d


def log_error(market: str, source: str, msg: str) -> None:
    _ERRORS.append({"market": market, "source": source, "msg": str(msg)[:300]})


def errors() -> list[dict]:
    return list(_ERRORS)
