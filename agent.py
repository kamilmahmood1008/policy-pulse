"""Policy Pulse agent: WATCH -> TRIAGE -> RESEARCH -> ANALYZE -> IMPROVE -> BRIEF -> LEARN.

Each step lives in steps/ as one function returning a dict; this module wires them together and is
the only API the UI uses:

    list_feed() / run_triage(emit) / run_city(item_id, emit, triage=None) /
    load_city_run(item_id) / load_portfolio() / apply_later_events() / reset_demo() / total_spend()
    v2: current_as_of() / advance_time(days) / portfolio_risk() / list_alerts() / approve_alert(id) /
        update_alert(id, **fields)

CLI:  .venv/bin/python agent.py            # triage, then run every funded city (mock-safe)
      .venv/bin/python agent.py <item_id>  # one city
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import config
import flashpoint_client as fp
from contracts import Emit, make_event, noop_emit
from steps import learn

_WATCH_CACHE: dict[tuple, dict] = {}


# --------------------------------------------------------------------------- #
# Watch / feed
# --------------------------------------------------------------------------- #
def _watch(emit: Emit = noop_emit, *, refresh: bool = False) -> dict:
    from steps.watch import run_watch

    key = (current_as_of(), bool(learn.load_state().get("later_applied")))
    if refresh or key not in _WATCH_CACHE:
        _WATCH_CACHE[key] = run_watch(emit, apply_later_events=key[1], as_of=key[0])
    return _WATCH_CACHE[key]


def current_as_of() -> str:
    """The simulated date (results/state.json), defaulting to config.DEMO_START."""
    return learn.load_state().get("as_of") or config.DEMO_START


def list_feed() -> list[dict]:
    return _watch()["items"]


def total_spend() -> float:
    return fp.total_spend()


def budget_label() -> str:
    """Which wallet the budget comes from (shown in triage events and the UI)."""
    return ("test wallet, no real money" if fp.is_mock_mode()
            else f"real wallet, ${config.TOTAL_SPEND_CEILING:.2f} approved ceiling minus actual spend")


def remaining_budget() -> float:
    """Mock mode: a virtual demo wallet (config.MOCK_VIRTUAL_BUDGET). Real mode: the approved ceiling
    minus what the spend log shows as spent."""
    if fp.is_mock_mode():
        return float(config.MOCK_VIRTUAL_BUDGET)
    return max(0.0, round(config.TOTAL_SPEND_CEILING - fp.total_spend(), 4))


# --------------------------------------------------------------------------- #
# Triage
# --------------------------------------------------------------------------- #
def run_triage(emit: Emit = noop_emit) -> dict:
    from steps.triage import run_triage as _triage

    watch = _watch(emit, refresh=True)
    from steps.risk import score_portfolio
    risk = score_portfolio(watch["items"], watch["as_of"], include_watchlist=False)
    res = _triage(watch, remaining_budget(), emit, wallet=budget_label(), risk=risk)
    res["as_of"] = watch["as_of"]
    learn.save_triage(res)
    return res


def apply_later_events(emit: Emit = noop_emit) -> dict:
    """Simulate time passing: merge later_events from the mock feed and evaluate re-check triggers."""
    from steps.watch import check_triggers

    state = learn.load_state()
    state["later_applied"] = True
    feed_as_of = _feed_as_of()
    if (state.get("as_of") or config.DEMO_START) < feed_as_of:
        state["as_of"] = feed_as_of   # "time passing" lands on or after the feed's own date
    learn.save_state(state)          # save BEFORE _watch, which reads the state to pick the feed
    watch = _watch(emit, refresh=True)
    triage = learn.load_triage() or {"allocations": []}
    fired = check_triggers(triage.get("allocations", []), watch["items"])
    state["fired"] = fired
    learn.save_state(state)
    for f in fired:
        emit(make_event("watch", "decision",
                        f"Re-check trigger fired for {f.get('item_id')}: {f.get('trigger_text')}", f))
    return {"fired": fired, "watch": watch}


def _feed_as_of() -> str:
    import json
    from steps.watch import FEED_PATH
    return json.loads(FEED_PATH.read_text())["as_of"]


# --------------------------------------------------------------------------- #
# v2: simulated clock, risk index, alerts
# --------------------------------------------------------------------------- #
def _prev_day(d: str) -> str:
    return (date.fromisoformat(d) - timedelta(days=1)).isoformat()


def _researched() -> set[str]:
    out = set()
    for i in list_feed():
        r = learn.load_city_run(i["id"])
        if r and r.get("analysis") and not r.get("error"):
            out.add(i["id"])
    return out


def portfolio_risk(emit: Emit = noop_emit) -> list[dict]:
    """Risk index for every market (feed items + watchlist-only demo markets) on the simulated date,
    with deltas vs the previous simulated day. The first look at a date records it and raises alerts."""
    from steps import alerts as al
    from steps.risk import score_portfolio

    state = learn.load_state()
    as_of = current_as_of()
    hist = state.get("risk_history") or {}
    watch = _watch(emit)
    risk = score_portfolio(watch["items"], as_of, prev_scores=hist.get(_prev_day(as_of)))
    if as_of not in hist:
        hist[as_of] = {r["item_id"]: {"score": r["score"], "tier": r["tier"]} for r in risk}
        state["risk_history"] = hist
        learn.save_state(state)
        existing = learn.load_alerts()
        new = al.evaluate(risk, watch["items"], learn.load_triage(), as_of, existing, fp.is_mock_mode(),
                          _researched())
        if new:
            _store_alerts(existing, new)
    return risk


def _number(existing: list[dict], new: list[dict], prefix: str) -> None:
    for i, a in enumerate(new, start=len(existing) + 1):
        a["id"] = f"{prefix}-{i:03d}"


def _store_alerts(existing: list[dict], new: list[dict]) -> list[dict]:
    """Append new alerts. A tighter deadline alert supersedes the older deadline alert for the same market."""
    for a in new:
        if a.get("type") == "deadline_near":
            for old in existing:
                if old.get("item_id") == a.get("item_id") and old.get("type") == "deadline_near" \
                        and old.get("status") == "new":
                    old["status"] = "dismissed"
                    old["superseded"] = True
    _number(existing, new, "al")
    learn.save_alerts(existing + new)
    return new


def list_alerts() -> list[dict]:
    """Newest first."""
    return list(reversed(learn.load_alerts()))


def update_alert(alert_id: str, **fields) -> dict | None:
    alerts = learn.load_alerts()
    for a in alerts:
        if a.get("id") == alert_id:
            a.update(fields)
            learn.save_alerts(alerts)
            return a
    return None


def approve_alert(alert_id: str) -> dict:
    """Real mode: a person approves the research an alert asked for. The spend ceiling is re-checked NOW
    (not when the alert was created). Returns {ok, reason}. Mock mode needs no approval."""
    a = next((x for x in learn.load_alerts() if x.get("id") == alert_id), None)
    if not a:
        return {"ok": False, "reason": "unknown alert"}
    cost = float(a.get("cost_usdc") or 0.0)
    left = remaining_budget()
    if not fp.is_mock_mode() and left + 1e-9 < min(cost, config.LIGHT_RESEARCH_BUDGET):
        return {"ok": False, "reason": f"Only ${left:.2f} of the real ceiling is left; not enough for one round."}
    update_alert(alert_id, status="investigating", approved_at=datetime.now(timezone.utc).isoformat())
    return {"ok": True, "reason": "" if left >= cost else
            f"Approved; only ${left:.2f} is left, so triage will downgrade the plan to fit."}


def advance_time(days: int = 1, emit: Emit = noop_emit) -> dict:
    """Move the simulated clock forward, replay dated feed events, re-score risk, fire re-check triggers,
    re-run triage (free in mock mode) and raise new alerts."""
    from steps import alerts as al
    from steps.risk import score_portfolio
    from steps.watch import check_triggers

    state = learn.load_state()
    old = current_as_of()
    hist = state.get("risk_history") or {}
    if old not in hist:          # make sure "yesterday" has scores to diff against
        portfolio_risk()
        state = learn.load_state()
        hist = state.get("risk_history") or {}
    new_as_of = (date.fromisoformat(old) + timedelta(days=days)).isoformat()
    prev_triage = learn.load_triage() or {"allocations": []}
    state["as_of"] = new_as_of
    learn.save_state(state)
    emit(make_event("watch", "progress", f"Simulated clock: {old} -> {new_as_of}"))
    watch = _watch(emit, refresh=True)
    fired = check_triggers(prev_triage.get("allocations", []), watch["items"])
    risk = score_portfolio(watch["items"], new_as_of, prev_scores=hist.get(old))
    hist[new_as_of] = {r["item_id"]: {"score": r["score"], "tier": r["tier"]} for r in risk}
    state = learn.load_state()
    state.update({"risk_history": hist, "fired": fired})
    learn.save_state(state)
    for f in fired:
        emit(make_event("watch", "decision", f"Re-check trigger fired for {f.get('item_id')}: {f.get('trigger_text')}", f))
    triage = run_triage(emit)
    existing = learn.load_alerts()
    new = al.evaluate(risk, watch["items"], triage, new_as_of, existing, fp.is_mock_mode(), _researched())
    _store_alerts(existing, new)
    for a in new:
        emit(make_event("watch", "result", f"ALERT ({a['priority']}): {a['headline']}", {"alert_id": a["id"]}))
    return {"as_of": new_as_of, "risk": risk, "alerts": new, "fired": fired, "triage": triage}


def start_on_vote_morning() -> dict:
    """Reset, advance to Dec 2 (Austin's cap lands on the agenda and turns Critical) and finish the investigations
    the alerts ask for. Mock mode: $0. Returns the triage."""
    reset_demo()
    out = advance_time(1)
    for a in list_alerts():
        if a.get("status") == "auto_investigate":
            update_alert(a["id"], status="investigating")
            run_city(a["item_id"], triage=out["triage"])
    return out["triage"]


def ensure_demo_started() -> bool:
    """A fresh checkout (e.g. the hosted demo) opens on the morning Austin turns Critical, already researched,
    instead of the quiet Dec 1 start. Runs once: after it, or after any Reset demo, the saved clock is kept.
    Off with PP_START_DAY2=0 (tests) or outside mock mode."""
    if os.getenv("PP_START_DAY2", "1") == "0" or not fp.is_mock_mode():
        return False
    if learn.STATE_FILE.exists() or learn.load_reset_at():
        return False
    start_on_vote_morning()
    return True


def reset_demo() -> None:
    """Fresh demo: clear simulated time (results/state.json), the saved triage and the in-process watch
    cache. Saved city runs are kept (they may contain paid research); the next run_triage starts clean."""
    learn.reset_state()
    learn.mark_reset()
    _WATCH_CACHE.clear()
    from steps import validate
    validate.clear_mock()   # mock approval cards start over; a real (possibly paid) launch record is kept
    from steps import outreach
    outreach.clear_mock()   # canned outreach drafts start over (re-drafted on the next Live view)
    for iid, run in learn.live_runs().items():   # simulated live research starts over; paid runs are kept
        if run.get("mock_mode") and not run.get("spend_usdc"):
            (learn.live_dir() / "runs" / f"{iid}.json").unlink(missing_ok=True)


# --------------------------------------------------------------------------- #
# Live mode: real public sources (scored and alerted here; research runs through investigate_live)
# --------------------------------------------------------------------------- #
LIVE_LABEL = "Live signal from public sources. Investigate the market to run the research loop on it."


def live_portfolio_risk(items: list[dict], as_of: str) -> list[dict]:
    """Score the live market items (same formula as the scenario), record history against the previous
    sweep and raise informational alerts. Writes only under results/live/."""
    from steps import alerts as al
    from steps.risk import score_portfolio

    state = learn.load_live_state()
    hist = state["risk_history"]
    earlier = sorted(d for d in hist if d <= as_of)
    prev = hist[earlier[-1]] if earlier else None
    # include_watchlist=False: the watchlist markets are fictional scenario data.
    risk = [_live_wording(r) for r in score_portfolio(items, as_of, prev_scores=prev, include_watchlist=False)]
    hist[as_of] = {r["item_id"]: {"score": r["score"], "tier": r["tier"]} for r in risk}
    learn.save_live_state(state)

    existing = learn.load_live_alerts()
    # investigable=True only here, so vote-deadline alerts can fire for real markets too
    raised = al.evaluate([{**r, "investigable": True} for r in risk], items, None, as_of, existing,
                         mock=False, researched=set())
    by_item = {i["id"]: i for i in items}
    by_risk = {r["item_id"]: r for r in risk}
    new = [_live_alert(a, by_item[a["item_id"]], by_risk[a["item_id"]]) for a in raised
           if by_item[a["item_id"]].get("lead")]          # no source headline -> no alert
    _number(existing, new, "lv")
    learn.save_live_alerts(existing + new)
    return risk


def _live_wording(r: dict) -> dict:
    """Replace scenario phrasing in the risk drivers (social media is not monitored live)."""
    stage = {"passed": "already passed", "failed": "failed or withdrawn", "none": "no active proposal"}.get(r.get("stage"))
    drivers = []
    for d in r["drivers"]:
        d = d.replace("social 1.0x normal, ", "").replace(" news stories", " relevant news stories in 7 days")
        d = d.replace("none proposal;", "no active proposal;")
        drivers.append(d.replace("stage unknown", stage) if stage else d)
    why = r.get("why_not_next")
    return {**r, "drivers": drivers,
            "why_not_next": why.replace("news and social activity are", "news activity is") if why else why}


def _live_alert(a: dict, item: dict, r: dict) -> dict:
    """Rewrite an alert so every bullet cites the headline it rests on."""
    lead, prop = item["lead"], item["proposal"]
    cite = f"“{lead['title']}” ({lead['publisher']}, {lead['published']})"
    vote = f"vote date {prop['vote_date']}" if prop.get("vote_date") else "no vote date found"
    a.update({"bullets": [f"Found: {cite}.",
                          f"Process: {prop['stage'].replace('_', ' ')}, {vote}. Source: {cite}.",
                          f"Risk index {r['score']} ({r['tier']}), computed from public sources including {cite}."],
              "do_now": LIVE_LABEL, "action": "open", "status": "info", "cost_usdc": None,
              "url": lead["url"], "simulated": False, "live": True})
    return a


def snapshot_path() -> Path | None:
    """The frozen sweep to show: LIVE_SNAPSHOT (a snapshot folder or its latest.json), else the newest
    results/live/snapshot-*/ folder."""
    env = os.getenv("LIVE_SNAPSHOT")
    if env:
        return Path(env).parent if env.endswith(".json") else Path(env)
    found = sorted(learn.live_dir().glob("snapshot-*"))
    return found[-1] if found else None


def _live_folder(use_snapshot: bool | None) -> Path | None:
    if use_snapshot is None:
        use_snapshot = bool(os.getenv("LIVE_SNAPSHOT"))
    return snapshot_path() if use_snapshot else learn.live_dir()


def _read_live(name: str, use_snapshot: bool | None):
    folder = _live_folder(use_snapshot)
    p = folder / name if folder else None
    return json.loads(p.read_text()) if p and p.exists() else None


LIVE_SEED = Path(__file__).resolve().parent / "demo" / "live_seed"


def seed_live_if_empty() -> bool:
    """A fresh checkout (e.g. a hosted demo) has no sweep: start it from the committed real sweep in
    demo/live_seed/ (Dec 2-3, 2026) instead of an empty Live tab. Later sweeps add to it as usual.
    Off with PP_SEED_LIVE=0 (tests)."""
    if os.getenv("PP_SEED_LIVE", "1") == "0" or not (LIVE_SEED / "latest.json").exists():
        return False
    if (learn.live_dir() / "latest.json").exists():
        return False
    import shutil
    from steps import store
    learn.live_dir().mkdir(parents=True, exist_ok=True)
    for name in ("latest.json", "alerts.json", "state.json"):
        if (LIVE_SEED / name).exists():
            shutil.copy(LIVE_SEED / name, learn.live_dir() / name)
    for p in LIVE_SEED.glob("outreach_*.json"):         # researched contact + draft (no network needed)
        if not (learn.RESULTS / p.name).exists():
            shutil.copy(p, learn.RESULTS / p.name)
    db = Path(store.DB_PATH)
    if not db.exists() and (LIVE_SEED / "signals.sqlite").exists():
        db.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(LIVE_SEED / "signals.sqlite", db)
    return True


def live_state(use_snapshot: bool | None = None) -> dict | None:
    """The last live sweep for the UI. Never needs the network. None if there is no sweep yet.
    use_snapshot None means: only if LIVE_SNAPSHOT is set."""
    if not use_snapshot:
        seed_live_if_empty()
    return _read_live("latest.json", use_snapshot)


def live_alerts(use_snapshot: bool | None = None) -> list[dict]:
    """Newest first."""
    return list(reversed(_read_live("alerts.json", use_snapshot) or []))


def run_live_sweep(emit=print, use_llm: bool | None = None) -> dict:
    """Thin wrapper for the UI's "Sweep now" button."""
    import sweep
    return sweep.run_sweep(emit=emit, use_llm=use_llm)


# --------------------------------------------------------------------------- #
# Live -> research bridge: the same agent loop, run on a market the live sweep found
# --------------------------------------------------------------------------- #
INACTIVE_STAGES = ("none", "passed", "failed")


_RULE_WORDS = ("ordinance", "regulat", "cap ", "ban", "moratorium", "permit", "zoning", "licens", "limit", "tax",
               "repeal", "amend title", "code of laws", "city code")
_ADMIN_WORDS = ("contract", "agreement", "amendatory", "vendor", "software", "appropriat")


_LIVE_NAMES = {"cap": "short-term rental cap", "ban": "short-term rental ban", "moratorium": "short-term rental moratorium",
               "enforcement": "short-term rental enforcement measures", "tax": "short-term rental tax",
               "licensing": "short-term rental licensing rules", "zoning": "short-term rental zoning change"}


def _rule_score(doc: dict) -> int:
    """+ for documents that set rules residents can have a view on; - for procurement and admin items."""
    t = f"{doc.get('title', '')} {doc.get('summary', '')}".lower()
    return (2 if any(w in t for w in _RULE_WORDS) else 0) - (3 if any(w in t for w in _ADMIN_WORDS) else 0)


def live_subject(item: dict) -> dict | None:
    """What to research in a live market: its active proposal if the sweep found one, otherwise the newest
    relevant public document (so a quiet market can still be studied before anything is filed)."""
    prop = item.get("proposal") or {}
    if prop.get("type") not in (None, "none") and prop.get("stage") not in INACTIVE_STAGES:
        lead = item.get("lead") or {}
        return {"title": prop.get("title"), "summary": prop.get("summary") or lead.get("summary") or prop.get("title"),
                "url": lead.get("url"), "published": lead.get("published"), "active": True}
    ranked = sorted(((_rule_score(e), e.get("published") or "", e) for e in item.get("evidence") or []),
                    key=lambda x: (x[0], x[1]), reverse=True)
    if not ranked or ranked[0][0] < 0:
        return None          # only vendor contracts and the like: nothing residents would have a view on
    d = ranked[0][2]
    title = (d.get("title") or "").strip()
    return {"title": title if len(title) <= 120 else title[:117].rsplit(" ", 1)[0] + "...",
            "summary": d.get("summary") or title, "url": d.get("url"), "published": d.get("published"),
            "active": False}


def live_feed_item(item: dict) -> dict:
    """A live sweep item in the shape the research loop expects (the scenario FeedItem)."""
    subj = live_subject(item)
    if subj is None:
        raise ValueError(f"{item.get('city')}: the sweep found no public document to research")
    prop = dict(item.get("proposal") or {})
    if not subj["active"]:
        prop.update({"title": subj["title"], "type": prop.get("type") if prop.get("type") != "none" else "regulation",
                     "stage": "discussion"})
    prop["summary"] = subj["summary"]
    # live titles are document headlines or classifier summaries; sentences need a plain noun phrase
    prop["name"] = ("short-term rental rules" if not subj["active"] else
                    _LIVE_NAMES.get(prop.get("type"), "short-term rental proposal"))
    prop.setdefault("process", {}).setdefault("body", f"{item['city']} city council")
    out = {"id": item["id"], "city": item["city"], "proposal": prop, "signals": item.get("signals") or {},
           "days_to_vote": None, "live": True,
           "live_source": {"title": subj["title"], "url": subj["url"], "published": subj["published"],
                           "active_proposal": subj["active"]}}
    if prop.get("vote_date"):
        from steps.watch import days_to_vote
        out["days_to_vote"] = days_to_vote(prop["vote_date"], date.today().isoformat())
    return out


def live_allocation(feed_item: dict, risk_row: dict, requested: bool) -> dict:
    """The triage decision for one live market, by the same risk rule the scenario uses. A market below
    the research threshold is researched only when a person asks (requested=True), on the light budget."""
    from steps.triage import _risk_triage
    a = _risk_triage([feed_item], {feed_item["id"]: risk_row}, remaining_budget())[0]
    if a["outcome"] == "keep_monitoring" and requested:
        a.update({"outcome": "light_research", "approved_usdc": config.LIGHT_RESEARCH_BUDGET,
                  "justification": f"Requested by the policy lead. Risk index {risk_row['score']} ({risk_row['tier']}) "
                                   "would not trigger research on its own; approving one small survey round "
                                   f"(${config.LIGHT_RESEARCH_BUDGET:.2f}) to learn which arguments land here early.",
                  "recheck_trigger": None})
    return a


def investigate_live(item_id: str, emit: Emit = noop_emit, *, requested: bool = True,
                     use_snapshot: bool | None = None, state: dict | None = None) -> dict:
    """Run the full agent loop (triage -> research -> analyze -> improve -> brief -> learn) on a market from
    the live sweep. Saved to results/live/runs/<item_id>.json. Mock mode costs nothing; real mode spends only
    within the approved allocation and the global ceiling, like any scenario run."""
    data = state or live_state(use_snapshot) or {}
    item = next((i for i in data.get("items") or [] if i["id"] == item_id), None)
    risk_row = next((r for r in data.get("risk") or [] if r["item_id"] == item_id), None)
    if item is None or risk_row is None:
        raise KeyError(f"{item_id} is not in the last live sweep")
    feed_item = live_feed_item(item)
    src = feed_item["live_source"]
    emit(make_event("watch", "progress",
                    f"Live sweep: {item['city']}, risk index {risk_row['score']} ({risk_row['tier']}). Researching "
                    + ("its active proposal" if src["active_proposal"] else "its newest public STR document")
                    + f": {src['title']}" + (f" ({src['published']})" if src.get("published") else "")))
    alloc = live_allocation(feed_item, risk_row, requested)
    if alloc["outcome"] == "keep_monitoring":
        raise ValueError(f"{item['city']}: triage decided to keep monitoring; nothing to research")
    return run_city(item_id, emit, item=feed_item, allocation=alloc)


def auto_investigate_live(state: dict, emit=print) -> list[str]:
    """After a sweep: investigate every live market at an auto tier with an active proposal that has no saved
    research yet. Only in mock mode (no spend); in real mode the market waits for a person to approve."""
    if not config.LIVE_AUTO_INVESTIGATE or not fp.is_mock_mode():
        return []
    done = learn.live_runs()
    items = {i["id"]: i for i in state.get("items") or []}
    ran: list[str] = []
    for r in state.get("risk") or []:
        item = items.get(r["item_id"])
        if not item or r["tier"] not in config.LIVE_AUTO_TIERS or r["item_id"] in done:
            continue
        if not (live_subject(item) or {}).get("active"):
            continue
        try:
            investigate_live(r["item_id"], lambda ev: None, requested=False, state=state)
            ran.append(r["item_id"])
            emit(f"Auto-investigated {item['city']} (risk {r['score']}, {r['tier']}): research saved.")
        except Exception as e:  # noqa: BLE001 - a research failure never breaks the sweep
            emit(f"Could not investigate {item['city']} ({type(e).__name__}: {str(e)[:120]}).")
    return ran


# --------------------------------------------------------------------------- #
# One city, end to end
# --------------------------------------------------------------------------- #
def _planned(run: dict) -> float:
    """Planned spend (what real mode would cost): rounds x ROUND_COST + retest + deck."""
    r = run.get("research") or {}
    planned = r.get("spend_planned_usdc")
    if planned is None:
        planned = len(r.get("rounds", [])) * config.ROUND_COST
    rt = ((run.get("improve") or {}).get("retest") or {})
    planned += rt.get("spend_planned_usdc") or (config.ROUND_COST if rt else 0.0)
    if (run.get("brief") or {}).get("deck_status") in ("generated", "mock"):
        planned += config.DECK_COST
    return round(float(planned), 2)


def _real_spend(run: dict) -> float:
    r = run.get("research") or {}
    retest = ((run.get("improve") or {}).get("retest") or {})
    return round(float(r.get("spend_usdc", 0.0)) + float(retest.get("spend_usdc", 0.0)) + _deck_spend(run), 4)


def run_city(item_id: str, emit: Emit = noop_emit, triage: dict | None = None,
             item: dict | None = None, allocation: dict | None = None) -> dict:
    """Run one city end to end. A failing step never loses earlier (possibly paid) work: the partial
    CityRun is saved with an `error` field and returned. Paid steps are never retried.
    `item` + `allocation` run a market that is not in the scenario feed (a live market, see investigate_live)."""
    from steps.analyze import run_analysis
    from steps.brief import run_brief
    from steps.improve import run_improve
    from steps.recruit import make_plan
    from steps.research import run_research

    replay = _replay_source(item_id) if item is None else None
    if replay is not None:
        return _replay_run(replay, emit)

    events: list[dict] = []

    def _emit(ev):
        events.append(ev)
        emit(ev)

    if item is None:
        watch = _watch(_emit)
        item = next((i for i in watch["items"] if i["id"] == item_id), None)
        if item is None:
            raise KeyError(f"unknown feed item: {item_id}")
    if allocation is not None:
        alloc = allocation
    else:
        triage = triage or learn.load_triage() or run_triage(_emit)
        alloc = next((a for a in triage["allocations"] if a["item_id"] == item_id), None)
    if alloc is None:
        raise KeyError(f"no triage allocation for {item_id}")

    run: dict = {
        "item_id": item_id, "city": item["city"], "watch_item": item, "allocation": alloc,
        "research": None, "analysis": None, "improve": None, "recruitment": None, "brief": None,
        "mock_mode": fp.is_mock_mode(), "llm_mock": config.llm_mock(),
        "created_at": datetime.now(timezone.utc).isoformat(), "spend_usdc": 0.0, "spend_planned_usdc": 0.0,
    }

    outcome = alloc["outcome"]
    _emit(make_event("triage", "decision",
                     f"{item['city']}: {outcome.replace('_', ' ')} (${alloc.get('approved_usdc', 0):.2f}): "
                     f"{alloc.get('justification', '')}"))

    current = {"step": "unknown"}

    def step(name: str, fn, key: str):
        current["step"] = name
        run[key] = fn()
        run["spend_usdc"] = _real_spend(run)
        run["spend_planned_usdc"] = _planned(run)

    try:
        if outcome == "keep_monitoring":
            step("brief", lambda: run_brief(run, _emit), "brief")
        else:
            step("research", lambda: run_research(item, alloc, _emit), "research")
            step("analyze", lambda: run_analysis(run["research"], _emit), "analysis")
            if outcome == "research_now":
                step("improve", lambda: run_improve(item, run["research"], run["analysis"], alloc, _emit), "improve")
                step("recruit", lambda: make_plan(run["research"], run["analysis"], _emit), "recruitment")
            step("brief", lambda: run_brief(run, _emit), "brief")
    except Exception as e:  # noqa: BLE001 - keep whatever was paid for
        stage = current["step"]
        run["error"] = {"step": stage, "type": type(e).__name__, "message": str(e)[:500]}
        _emit(make_event(stage, "warning",
                         f"{stage} step failed ({type(e).__name__}: {str(e)[:200]}). Saved the partial run; "
                         f"completed steps and any spend are kept. Paid steps are not retried automatically."))

    run["events"] = events
    if item.get("live"):
        run["live"] = True
        run["live_source"] = item.get("live_source")
    learn.save_city_run(run)
    if not item.get("live"):
        _after_run_alerts(run)
    _emit(make_event("learn", "result",
                     f"Saved {'PARTIAL ' if run.get('error') else ''}results for {item['city']} "
                     f"(spend ${run['spend_usdc']:.2f}, planned ${run['spend_planned_usdc']:.2f})"))
    return run


def _replay_source(item_id: str) -> dict | None:
    """A finished real run to replay (mock mode + REPLAY_REAL only)."""
    if not fp.is_mock_mode() or not getattr(config, "REPLAY_REAL", False):
        return None
    import json
    p = learn.RESULTS / "real" / f"{item_id}.json"
    if not p.exists():
        return None
    run = json.loads(p.read_text())
    return run if run.get("analysis") and not run.get("error") and not run.get("mock_mode", True) else None


def _replay_run(real: dict, emit: Emit) -> dict:
    """Re-emit a real run's saved events (so the live stepper animates) and save it as the current run.
    No Flashpoint call is made: the data is the earlier paid real run, labeled as a replay."""
    import time
    events = []
    emit(make_event("watch", "progress", "Replaying the real Flashpoint run for this market (cached, $0 now)."))
    for ev in real.get("events") or []:
        events.append(ev)
        emit(ev)
        time.sleep(0.04)
    run = {**real, "events": events, "created_at": datetime.now(timezone.utc).isoformat(),
           "replay_of_real_run": {"created_at": real.get("created_at"), "spend_usdc": real.get("spend_usdc")},
           "spend_usdc": 0.0}
    learn.save_city_run(run)
    _after_run_alerts(run)
    return run


def _after_run_alerts(run: dict) -> None:
    """Close the alerts that asked for this investigation and add a research_ready alert."""
    try:
        from steps import alerts as al
        alerts = learn.load_alerts()
        for a in alerts:
            if a.get("item_id") == run["item_id"] and a.get("status") in ("auto_investigate", "approval_needed",
                                                                          "investigating"):
                a["status"] = "done"
        learn.save_alerts(alerts)
        ready = al.research_ready(run, current_as_of())
        if ready and ready["dedup_key"] not in {a.get("dedup_key") for a in alerts}:
            _store_alerts(alerts, [ready])
    except Exception:  # noqa: BLE001 - alerts must never lose a (possibly paid) run
        pass


def _deck_spend(run: dict) -> float:
    return float((run.get("brief") or {}).get("deck_spend_usdc", 0.0))


def load_city_run(item_id: str) -> dict | None:
    return learn.load_city_run(item_id)


def load_portfolio() -> list[dict]:
    return learn.load_portfolio()


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def _print_event(ev: dict) -> None:
    print(f"[{ev.get('step', '?'):8}] {ev.get('kind', ''):8} {ev.get('message', '')}")


if __name__ == "__main__":
    print(f"MOCK_MODE={fp.is_mock_mode()} LLM_MOCK={config.llm_mock()} "
          f"spend=${fp.total_spend():.2f} ceiling=${config.TOTAL_SPEND_CEILING:.2f}")
    tri = run_triage(_print_event)
    targets = sys.argv[1:] or [a["item_id"] for a in tri["allocations"] if a["outcome"] != "keep_monitoring"]
    for t in targets:
        run_city(t, _print_event, triage=tri)
    print(f"done. total spend ${fp.total_spend():.2f}")
