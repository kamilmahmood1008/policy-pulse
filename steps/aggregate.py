"""AGGREGATE: turn stored, classified documents into one FeedItem-shaped dict per live market, so the
unchanged risk formula (steps/risk.py) can score real sources. All markets are returned every time."""
from __future__ import annotations

from datetime import date, timedelta

import config
from steps import store

EVIDENCE_N = 5
NEWS_WEEK = 7
BASELINE_END = 35            # baseline = news aged 7..34 days, per week
BASELINE_FLOOR = 0.5
BASELINE_READY_DAYS = 14
CONFIDENT = 0.7
UPCOMING = ("on_agenda", "hearing_scheduled")


def _ago(as_of: str, days: int) -> str:
    return (date.fromisoformat(as_of) - timedelta(days=days)).isoformat()


def recency(d: dict) -> str:
    """When the document was last active: Legistar records by meta.modified, everything else by date."""
    if d.get("source") == "legistar":
        return (d.get("meta") or {}).get("modified") or d["published"]
    return d["published"]


def relevant(docs: list[dict]) -> list[dict]:
    return [d for d in docs if (d.get("classification") or {}).get("relevant")
            and d["classification"].get("market_match")]


def _publishers(docs: list[dict]) -> int:
    return len({d.get("publisher") or d["doc_id"] for d in docs})


def effective_stage(d: dict, rel: list[dict], as_of: str) -> str:
    """Council structure first; an LLM stage only if confident or reported by 2+ publishers."""
    meta, cls = d.get("meta") or {}, d["classification"]
    hint = meta.get("stage_hint")
    if hint:
        if hint in UPCOMING and (meta.get("event_date") or as_of) < as_of:
            return "drafted"            # the meeting passed and the outcome is not recorded yet
        return hint
    stage = cls.get("stage")
    if stage in (None, "none", "floated"):
        return "floated"
    same = [x for x in rel if x["classification"].get("stage") == stage
            and x["classification"].get("policy_type") == cls.get("policy_type")]
    return stage if cls.get("confidence", 0) >= CONFIDENT or _publishers(same) >= 2 else "floated"


def pick_lead(rel: list[dict], as_of: str) -> tuple[dict | None, str]:
    """Highest severity x stage; ties prefer council records, then the newest."""
    def key(d):
        st = effective_stage(d, rel, as_of)
        weight = config.SEVERITY.get(d["classification"].get("policy_type"), 0.3) * config.STAGE.get(st, 0.2)
        return (round(weight, 6), d["source"] == "legistar", recency(d), d["doc_id"])
    if not rel:
        return None, "none"
    lead = max(rel, key=key)
    return lead, effective_stage(lead, rel, as_of)


def vote_date(lead: dict, stage: str, rel: list[dict], as_of: str) -> str | None:
    if stage in ("passed", "failed", "none"):
        return None
    hint = (lead.get("meta") or {}).get("vote_date_hint")
    if hint:
        return hint if hint >= as_of else None
    ptype = lead["classification"].get("policy_type")
    by_date: dict[str, list[dict]] = {}
    for d in rel:
        v = d["classification"].get("vote_date")
        if v and v >= as_of and d["classification"].get("policy_type") == ptype:
            by_date.setdefault(v, []).append(d)
    ok = [v for v, ds in by_date.items()
          if _publishers(ds) >= 2 or max(x["classification"].get("confidence", 0) for x in ds) >= CONFIDENT]
    return min(ok) if ok else None


def momentum(news: list[dict], as_of: str) -> dict:
    """News only: this week's relevant stories against the weekly average of the four weeks before."""
    week = sum(d["published"] > _ago(as_of, NEWS_WEEK) for d in news)
    older = sum(_ago(as_of, BASELINE_END) < d["published"] <= _ago(as_of, NEWS_WEEK) for d in news)
    base = max(BASELINE_FLOOR, older / 4)
    return {"count": week, "baseline_week": round(base, 2), "trend": round(week / base, 1)}


def evidence_row(d: dict, history: bool = False) -> dict:
    cls = d["classification"]
    return {"title": d["title"], "url": d["url"], "publisher": d.get("publisher") or "unknown publisher",
            "published": d["published"], "source": d["source"], "kind": d["kind"], "summary": cls.get("summary"),
            "method": cls.get("method"), "history": history}


def evidence(rel: list[dict], older: list[dict], lead: dict | None) -> list[dict]:
    """Up to five relevant documents, newest first, always including the lead; council history fills gaps."""
    top = sorted(rel, key=recency, reverse=True)[:EVIDENCE_N]
    if lead and lead not in top:
        top = top[:-1] + [lead]
    rows = [evidence_row(d) for d in top]
    past = sorted(older, key=lambda d: d["published"], reverse=True)
    return rows + [evidence_row(d, history=True) for d in past[:EVIDENCE_N - len(rows)]]


def _history_days(conn, as_of: str) -> int:
    first = conn.execute("SELECT MIN(first_seen) FROM docs").fetchone()[0]
    return max(1, (date.fromisoformat(as_of) - date.fromisoformat(first[:10])).days + 1) if first else 0


def build_item(key: str, cfg: dict, docs: list[dict], as_of: str, lookback: int, history_days: int) -> dict:
    """docs: every stored, prefilter-passing document for the market."""
    all_rel = relevant(docs)
    since = _ago(as_of, lookback)
    rel = [d for d in all_rel if recency(d) >= since]
    older = [d for d in all_rel if recency(d) < since and d["source"] == "legistar"]
    lead, stage = pick_lead(rel, as_of)
    city = cfg["city"]
    if lead:
        cls = lead["classification"]
        proposal = {"title": cls.get("summary") or lead["title"], "type": cls.get("policy_type", "other"),
                    "stage": stage, "vote_date": vote_date(lead, stage, rel, as_of)}
    else:
        proposal = {"title": "No active STR proposal found", "type": "none", "stage": "none", "vote_date": None}
    body = ((lead or {}).get("meta") or {}).get("body") or f"{city} city council"
    proposal["process"] = {"body": body, "disclosure": "Confirm lobbying registration rules with counsel."}

    m = momentum([d for d in all_rel if d["kind"] == "news"], as_of)
    plural = "" if history_days == 1 else "s"
    note = f"baseline building ({history_days} day{plural} of history)" if history_days < BASELINE_READY_DAYS else None
    agenda = sorted((d for d in rel if d["source"] == "legistar"), key=recency, reverse=True)
    news = {"count": m["count"], "trend": m["trend"], "baseline_week": m["baseline_week"], "baseline_note": note,
            "summary": f"{m['count']} relevant local {'story' if m['count'] == 1 else 'stories'} in 7 days ({m['trend']:.1f}x usual)"}
    return {"id": f"live-{key}", "city": city, "live": True, "source_mode": "live", "proposal": proposal,
            "signals": {"agenda": {"summary": agenda[0]["classification"].get("summary") if agenda
                                   else "No matching agenda items"},
                        "news": news,
                        "social": {"volume_multiple": 1.0, "summary": "Social media not monitored"}},
            "lead": evidence_row(lead) if lead else None,
            "evidence": evidence(rel, older, lead),
            "method": (lead or {}).get("classification", {}).get("method"),
            "coverage": {"legistar": bool(cfg.get("legistar")), "news_rss": True,
                         "agenda_note": cfg.get("agenda_note")},
            "watchlist_only": True}      # live markets are never auto-investigated


def build_live_items(conn, as_of: str, live_cfg: dict, profile: dict) -> list[dict]:
    lookback = int(live_cfg.get("lookback_days", 30))
    history = _history_days(conn, as_of)
    return [build_item(key, cfg, store.docs_for(conn, key, ""), as_of, lookback, history)
            for key, cfg in live_cfg["markets"].items()]


def totals(conn, items: list[dict], as_of: str, lookback: int) -> dict:
    """Banner numbers: documents in the scoring window and how many were labelled relevant."""
    since = _ago(as_of, lookback)
    docs = [d for i in items for d in store.docs_for(conn, i["id"].removeprefix("live-"), "") if recency(d) >= since]
    return {"n_docs": len(docs), "n_relevant": len(relevant(docs))}
