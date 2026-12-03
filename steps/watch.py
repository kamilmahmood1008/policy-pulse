"""WATCH step: load the (mock) feed, compute days to vote, have Claude write a digest per item,
optionally apply `later_events`, and evaluate re-check triggers."""
from __future__ import annotations

import copy
import json
from datetime import date
from pathlib import Path

import config
import llm
from contracts import Emit, FeedItem, WatchResult, make_event

ROOT = Path(__file__).resolve().parent.parent
FEED_PATH = ROOT / "mock_feed.json"
PROFILE_PATH = ROOT / "company_profile.json"


def _deep_merge(base: dict, update: dict) -> dict:
    for k, v in update.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _deep_merge(base[k], v)
        else:
            base[k] = copy.deepcopy(v)
    return base


def days_to_vote(vote_date: str | None, as_of: str) -> int | None:
    if not vote_date:
        return None
    return (date.fromisoformat(vote_date) - date.fromisoformat(as_of)).days


def _refresh_days(item: FeedItem, as_of: str) -> None:
    item["days_to_vote"] = days_to_vote(item.get("proposal", {}).get("vote_date"), as_of)


def evaluate_trigger(condition: dict, item: FeedItem) -> bool:
    """True if `condition` (a dict with `type` in config.TRIGGER_TYPES) now holds for `item`."""
    t = (condition or {}).get("type")
    v = condition.get("value") if condition else None
    prop = item.get("proposal", {})
    sig = item.get("signals", {})
    if t == "vote_date_set":
        return bool(prop.get("vote_date"))
    if t == "vote_within_days":
        d = item.get("days_to_vote")
        return d is not None and v is not None and d <= v
    if t == "draft_text_published":
        return "draft" in (prop.get("status") or "").lower()
    if t == "social_volume_multiple":
        m = sig.get("social", {}).get("volume_multiple")
        return m is not None and v is not None and m >= v
    if t == "news_count":
        c = sig.get("news", {}).get("count")
        return c is not None and v is not None and c >= v
    return False


def check_triggers(allocations: list[dict], items: list[FeedItem]) -> list[dict]:
    """Return {item_id, trigger_text, condition} for keep_monitoring allocations whose trigger now fires."""
    by_id = {i["id"]: i for i in items}
    fired = []
    for a in allocations:
        trig = a.get("recheck_trigger")
        item = by_id.get(a.get("item_id"))
        if a.get("outcome") != "keep_monitoring" or not trig or not item:
            continue
        if evaluate_trigger(trig.get("condition", {}), item):
            fired.append({"item_id": a["item_id"], "trigger_text": trig.get("text", ""),
                          "condition": trig["condition"]})
    return fired


def _digest(item: FeedItem, profile: dict, later: bool, pre: bool = False) -> dict:
    city_profile = profile.get("cities", {}).get(item["city"], {})
    user = json.dumps({"item": item, "company_footprint_in_city": city_profile,
                       "company_total_listings": profile.get("total_listings")}, indent=2)
    key = item["id"] + (":later" if later else ":pre" if pre else "")
    try:
        out = llm.call_json("watch_digest", llm.load_prompt("watch_digest"), user,
                            key=key, model=config.MODEL_CHEAP, max_tokens=800)
        if not isinstance(out, dict) or not out.get("digest"):
            raise ValueError("bad digest")
        return out
    except Exception:  # noqa: BLE001 - digest is cosmetic; never break the run
        p = item["proposal"]
        return {"headline": f"{item['city']}: {p['title']}", "digest": p["summary"],
                "threat_level": "watch"}


def run_watch(emit: Emit, apply_later_events: bool = False, feed_path=None,
              profile_path=None, as_of: str | None = None) -> WatchResult:
    """`as_of` is the simulated date (default: the feed's own as_of). Dated `later_events` apply when
    their date <= as_of; `apply_later_events=True` applies every later event regardless of date
    (the original "simulate time passing" behaviour, kept for tests and the classic sidebar)."""
    feed = json.loads(Path(feed_path or FEED_PATH).read_text())
    profile = json.loads(Path(profile_path or PROFILE_PATH).read_text())
    feed_as_of = feed["as_of"]
    as_of = as_of or feed_as_of
    items: list[FeedItem] = copy.deepcopy(feed["items"])
    by_id = {i["id"]: i for i in items}
    emit(make_event("watch", "progress",
                    f"Reading {len(items)} agenda items from the MOCK feed (as of {as_of}); "
                    "real sources would be council agendas, local news and social listening."))

    fired: list[dict] = []
    updated: set[str] = set()      # changed by an event AFTER the feed's own date (digest key ":later")
    pending: set[str] = set()      # has an event dated on/before the feed date that is not applied yet (":pre")
    applied: list[str] = []
    for ev in feed.get("later_events", []):
        item = by_id.get(ev["item_id"])
        if not item:
            continue
        date_ok = bool(ev.get("date")) and ev["date"] <= as_of
        if not (date_ok or apply_later_events):
            if ev.get("date") and ev["date"] <= feed_as_of:
                pending.add(item["id"])
            continue
        _deep_merge(item, ev["update"])
        applied.append(ev["id"])
        if not ev.get("date") or ev["date"] > feed_as_of:
            updated.add(item["id"])
            for t in ev.get("fires", []):
                cond: dict = {"type": t}
                if t == "social_volume_multiple":
                    cond["value"] = item["signals"]["social"].get("volume_multiple")
                fired.append({"item_id": item["id"], "event_id": ev["id"], "condition": cond,
                              "trigger_text": f"New feed update for {item['city']} ({ev['id']}): {t}"})
            emit(make_event("watch", "progress",
                            f"New update for {item['city']}: {item['proposal'].get('status')}",
                            {"item_id": item["id"]}))

    for item in items:
        _refresh_days(item, as_of)
        d = _digest(item, profile, later=item["id"] in updated, pre=item["id"] in pending)
        item["digest"] = d["digest"]
        item["digest_headline"] = d.get("headline", "")  # extra field for the UI
        item["threat_level"] = d.get("threat_level", "watch")
        dv = item["days_to_vote"]
        when = f"vote in {dv} days" if dv is not None else "no vote date"
        emit(make_event("watch", "decision",
                        f"Claude flagged {item['city']} ({when}): {d.get('headline', '')}",
                        {"item_id": item["id"], "days_to_vote": dv,
                         "threat_level": item["threat_level"]}))
    emit(make_event("watch", "result",
                    f"Watch complete: {len(items)} items digested"
                    + (f", {len(fired)} trigger(s) fired by new events" if fired else "") + ".",
                    {"triggers_fired": len(fired)}))
    # "canonical" = exactly the scenario the canned (LLM_MOCK) triage fixture was written for.
    canonical = as_of == feed_as_of and not updated and not pending
    return {"items": items, "triggers_fired": fired, "as_of": as_of, "applied_events": applied,
            "scenario": "canonical" if canonical else "shifted"}
