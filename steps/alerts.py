"""ALERTS: turn risk changes, deadlines and finished research into a short, deduplicated alert feed.

Three types only: tier_change (a market rises into High/Critical), deadline_near (vote within 7/3/1
days), research_ready (an investigation finished). Each alert = headline + exactly 3 bullets + one
"do now" line + an action. Alerts are stored in results/alerts.json and shown in the app; nothing is
ever sent outside the app. Every alert is labeled simulated (the signals come from the mock feed).

Approval policy:
  * mock mode  -> a Critical, investigable market gets status "auto_investigate" (the UI starts the run
                  on its next render; $0 real spend).
  * real mode  -> status "approval_needed" with the cost; nothing is spent until a person approves, and
                  the spend ceiling is re-checked at approval time (agent.approve_alert).
"""
from __future__ import annotations

from datetime import date, datetime, timezone

import config
from steps.risk import tier_rank


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _days_between(a: str, b: str) -> int:
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def _pretty(d: str | None) -> str:
    if not d:
        return ""
    x = date.fromisoformat(d)
    return f"{x:%b} {x.day}"


def _bucket(days: int | None) -> int | None:
    if days is None or days < 0:
        return None
    for b in sorted(config.DEADLINE_BUCKETS):
        if days <= b:
            return b
    return None


def _cooling(existing: list[dict], item_id: str, typ: str, sim_date: str) -> bool:
    for a in existing:
        if a.get("item_id") == item_id and a.get("type") == typ and a.get("sim_date"):
            if 0 <= _days_between(a["sim_date"], sim_date) < config.ALERT_COOLDOWN_DAYS:
                return True
    return False


def _strip(driver: str) -> str:
    return driver.rsplit(" (+", 1)[0]


def _tier_alert(r: dict, item: dict, alloc: dict, sim_date: str, mock: bool) -> dict:
    prop = item.get("proposal") or {}
    proc = prop.get("process") or {}
    d = r.get("days_to_vote")
    prev = f"{r['prev_tier']} {r['score'] - (r.get('delta') or 0)} → " if r.get("prev_tier") else ""
    when = f", vote in {d} days" if d is not None else ""
    headline = f"{r['city']} rose to {r['tier']} ({prev}{r['score']}): {prop.get('title', 'proposal')}{when}"
    bullets = [
        f"What changed: {prop.get('status', 'new activity')}.",
        (f"Vote {_pretty(prop.get('vote_date'))}" if prop.get("vote_date") else "No vote date yet")
        + (f"; public comment closes {_pretty(proc.get('public_comment_deadline'))}"
           if proc.get("public_comment_deadline") else "") + ".",
        "Why it ranks high: " + "; ".join(_strip(x) for x in r["drivers"][:2]) + ".",
    ]
    outcome = (alloc or {}).get("outcome")
    cost = (alloc or {}).get("approved_usdc")
    if not r.get("investigable"):
        action, status, do_now = "none", "new", "Watchlist market in this demo: scored and mapped, not investigated."
    elif outcome in ("research_now", "light_research"):
        if mock:
            action, status = "investigate", "auto_investigate"
            do_now = (f"Investigating now: message and amendment testing on a synthetic panel "
                      f"(mock run, $0 real spend; real cost would be up to ${cost:.2f}).")
        else:
            action, status = "approve_research", "approval_needed"
            do_now = f"Approve research (up to ${cost:.2f} real USDC) to test messages and amendments before the vote."
    else:
        action, status = "open", "new"
        do_now = "Triage keeps monitoring for now: " + ((alloc or {}).get("recheck_trigger") or {}).get("text", "")
    return {"type": "tier_change", "priority": "urgent" if r["tier"] == "Critical" else "high",
            "headline": headline, "bullets": bullets, "do_now": do_now.strip(), "action": action,
            "status": status, "cost_usdc": cost if action == "approve_research" else None,
            "dedup_key": f"{r['item_id']}:tier_change:{r['tier']}"}


def _deadline_alert(r: dict, item: dict, alloc: dict, bucket: int, has_research: bool) -> dict:
    prop = item.get("proposal") or {}
    proc = prop.get("process") or {}
    d = r["days_to_vote"]
    headline = (f"{r['city']} votes in {d} day{'s' if d != 1 else ''} ({_pretty(prop.get('vote_date'))}): "
                f"{prop.get('title', 'proposal')}")
    bullets = [
        f"Risk index {r['score']} ({r['tier']})" + (f", {r['label']}" if r.get("label") else "") + ".",
        (f"Public comment closes {_pretty(proc.get('public_comment_deadline'))}"
         if proc.get("public_comment_deadline") else "No comment deadline published")
        + (f"; hearing {_pretty(proc.get('hearing_date'))}" if proc.get("hearing_date") else "") + ".",
        f"Triage: {(alloc or {}).get('outcome', 'not triaged').replace('_', ' ')}.",
    ]
    if has_research:
        do_now, action = "Research is ready: use the lead message and the entry points before the deadline.", "open"
    elif (alloc or {}).get("outcome") == "keep_monitoring":
        do_now = ("No research spend: the stakes are small here. Optional: a short written comment"
                  + (f" by {_pretty(proc.get('public_comment_deadline'))}." if proc.get("public_comment_deadline") else "."))
        action = "open"
    else:
        do_now, action = "Research is funded but not run yet: start it now so results land before the vote.", "investigate"
    return {"type": "deadline_near", "priority": "urgent" if bucket == 1 else "high" if bucket == 3 else "normal",
            "headline": headline, "bullets": bullets, "do_now": do_now, "action": action, "status": "new",
            "cost_usdc": None, "dedup_key": f"{r['item_id']}:deadline:{bucket}"}


def evaluate(risk: list[dict], items: list[dict], triage: dict | None, sim_date: str,
             existing: list[dict], mock: bool, researched: set[str] | None = None) -> list[dict]:
    """New alerts for this simulated date (already deduplicated against `existing`)."""
    by_item = {i["id"]: i for i in items}
    allocs = {a["item_id"]: a for a in (triage or {}).get("allocations", [])}
    keys = {a.get("dedup_key") for a in existing}
    researched = researched or set()
    out: list[dict] = []
    for r in risk:
        iid = r["item_id"]
        item = by_item.get(iid) or {"proposal": {"title": r.get("title")}}
        rose = tier_rank(r["tier"]) > tier_rank(r.get("prev_tier"))
        fired_tier = rose and tier_rank(r["tier"]) >= tier_rank("High")   # (even if deduped: no double alert)
        if fired_tier:
            a = _tier_alert(r, item, allocs.get(iid), sim_date, mock)
            if a["dedup_key"] not in keys and not _cooling(existing + out, iid, "tier_change", sim_date):
                out.append(a)
        b = _bucket(r.get("days_to_vote"))
        if b and r.get("investigable") and not fired_tier and tier_rank(r["tier"]) >= tier_rank("Watch"):
            a = _deadline_alert(r, item, allocs.get(iid), b, iid in researched)
            if a["dedup_key"] not in keys and not _cooling(existing + out, iid, "deadline_near", sim_date):
                out.append(a)
    for a in out:
        iid = a["dedup_key"].split(":")[0]
        a.update({"item_id": iid, "city": next((r["city"] for r in risk if r["item_id"] == iid), ""),
                  "sim_date": sim_date, "created_at": _now(), "simulated": True})
    return out


def research_ready(run: dict, sim_date: str) -> dict | None:
    """Alert for a finished investigation, built from the run's own numbers (never canned text)."""
    if not run or run.get("error") or not run.get("analysis"):
        return None
    cands = {c["id"]: c for c in (run.get("research") or {}).get("candidates", [])}
    cands.update({c["id"]: c for c in (run.get("improve") or {}).get("amendments", []) or []})
    rec = ((run.get("improve") or {}).get("recommendation") or {})
    fins = (run.get("analysis") or {}).get("finalists") or []
    mid = rec.get("recommended_message_id") or (fins[0]["candidate_id"] if fins else None)
    fin = next((f for f in fins if f["candidate_id"] == mid), fins[0] if fins else {})
    msg = (cands.get(mid) or {}).get("text") or fin.get("text") or ""
    short = (msg[:110] + "...") if len(msg) > 110 else msg
    objs = (run.get("analysis") or {}).get("top_objections") or []
    am_id = rec.get("recommended_amendment_id")
    am_line = (f"Compromise to offer: {(cands.get(am_id) or {}).get('text', am_id)}" if am_id else
               "No amendment clearly beat the message alone; hold amendments in reserve.")
    proc = ((run.get("watch_item") or {}).get("proposal") or {}).get("process") or {}
    lift = fin.get("lift_overall")
    return {
        "type": "research_ready", "priority": "high", "item_id": run["item_id"], "city": run.get("city", ""),
        "headline": f"{run.get('city', '')} research ready: lead message found"
                    + (f" ({lift:+.2f} pts vs neutral, synthetic)" if isinstance(lift, (int, float)) else ""),
        "bullets": [f"Lead with: “{short}”",
                    am_line if len(am_line) < 180 else am_line[:177] + "...",
                    (f"Top objection to answer: {objs[0]['theme']}." if objs else "No dominant objection.")],
        "do_now": "Open the answer and the entry points"
                  + (f"; public comment closes {_pretty(proc.get('public_comment_deadline'))}."
                     if proc.get("public_comment_deadline") else "."),
        "action": "open", "status": "new", "cost_usdc": None, "sim_date": sim_date,
        "dedup_key": f"{run['item_id']}:research_ready:{run.get('created_at', '')}",
        "created_at": _now(), "simulated": True,
    }
