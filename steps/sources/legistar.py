"""Live adapter: council agendas from the public Legistar web API (cities with a client in sources.json).

Two kinds of documents:
  * matters: legislation whose title names short-term rentals, looked back `legistar_lookback_days`
    (longer than the news window, so recent history is kept as background);
  * upcoming agenda items: items on meetings in the next 21 days that match a keyword.
Process facts are read from the structure, not by an LLM: meta.stage_hint and meta.vote_date_hint.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx

from steps import store
from steps.sources.live_common import doc_id, mentions

API = "https://webapi.legistar.com/v1/{client}"
PHRASES = ("short-term rental", "short term rental", "vacation rental")
TOP = 50
MAX_EVENTS = 15
AHEAD_DAYS = 21
PASSED = ("passed", "adopted", "approved", "enacted")
FAILED = ("failed", "defeated", "withdrawn", "rejected", "disapproved")


def _today() -> str:
    return datetime.now(ZoneInfo("America/New_York")).date().isoformat()


def _day(s: str | None) -> str | None:
    return s[:10] if s else None


def _status_hint(status: str | None) -> str | None:
    s = (status or "").lower()
    if s.startswith(PASSED):
        return "passed"
    return "failed" if s.startswith(FAILED) else None


def parse_matters(rows: list[dict], market_key: str, client_name: str) -> list[dict]:
    out = []
    for m in rows:
        modified = _day(m.get("MatterLastModifiedUtc"))
        published = _day(m.get("MatterIntroDate")) or modified
        title = " ".join((m.get("MatterTitle") or m.get("MatterName") or "").split())
        if not published or not title:
            continue
        meta = {"matter_status": m.get("MatterStatusName"), "matter_type": m.get("MatterTypeName"),
                "body": m.get("MatterBodyName"), "agenda_date": _day(m.get("MatterAgendaDate")),
                "modified": modified, "file": m.get("MatterFile"), "passed": _day(m.get("MatterPassedDate"))}
        if _status_hint(meta["matter_status"]):
            meta["stage_hint"] = _status_hint(meta["matter_status"])
        out.append({"doc_id": doc_id(f"legistar:{client_name}:matter:{m['MatterId']}"), "market": market_key,
                    "source": "legistar", "kind": "agenda", "native_id": str(m["MatterId"]),
                    "published": published, "title": title[:300],
                    "url": f"https://{client_name}.legistar.com/LegislationDetail.aspx?ID={m['MatterId']}"
                           f"&GUID={m.get('MatterGuid', '')}",
                    "text": title[:2000], "publisher": m.get("MatterBodyName"), "meta": meta})
    return out


def parse_event_items(rows: list[dict], event: dict, market_key: str, client_name: str,
                      keywords: list[str], today: str) -> list[dict]:
    """Agenda items of one meeting that match a keyword."""
    body = event.get("EventBodyName") or ""
    event_date = _day(event.get("EventDate"))
    is_council = "council" in body.lower() and "committee" not in body.lower()
    out = []
    for it in rows:
        title = " ".join((it.get("EventItemTitle") or "").split())
        name = " ".join((it.get("EventItemMatterName") or "").split())
        if not mentions(f"{title} {name}", keywords):
            continue
        meta = {"event_date": event_date, "body": body, "agenda_number": it.get("EventItemAgendaNumber"),
                "matter_id": it.get("EventItemMatterId"), "matter_status": it.get("EventItemMatterStatus"),
                "modified": today}
        if event_date and event_date >= today:
            meta["stage_hint"] = "on_agenda" if is_council else "hearing_scheduled"
            if is_council:
                meta["vote_date_hint"] = event_date
        out.append({"doc_id": doc_id(f"legistar:{client_name}:item:{it['EventItemId']}"), "market": market_key,
                    "source": "legistar", "kind": "agenda", "native_id": str(it["EventItemId"]),
                    "published": today, "title": (title or name)[:300], "url": event.get("EventInSiteURL") or "",
                    "text": f"{title} {name}".strip()[:2000], "publisher": body, "meta": meta})
    return out


def _get(client: httpx.Client, url: str, params: dict) -> list[dict]:
    r = client.get(url, params=params)
    r.raise_for_status()
    return r.json()


def _matters(client, base: str, since: str) -> list[dict]:
    after = f"MatterLastModifiedUtc ge datetime'{since}'"
    order = {"$orderby": "MatterLastModifiedUtc desc", "$top": TOP}
    clauses = [f"substringof('{p}',MatterTitle)" for p in PHRASES]
    try:
        return _get(client, f"{base}/matters", {"$filter": f"({' or '.join(clauses)}) and {after}", **order})
    except httpx.HTTPStatusError:   # some clients reject the combined filter: one call per phrase
        merged: dict = {}
        for c in clauses:
            for m in _get(client, f"{base}/matters", {"$filter": f"{c} and {after}", **order}):
                merged[m["MatterId"]] = m
        return list(merged.values())


def _agenda_items(client, base: str, market_key: str, client_name: str, keywords: list[str],
                  today: str) -> list[dict]:
    end = (date.fromisoformat(today) + timedelta(days=AHEAD_DAYS)).isoformat()
    events = _get(client, f"{base}/events",
                  {"$filter": f"EventDate ge datetime'{today}' and EventDate le datetime'{end}'",
                   "$orderby": "EventDate", "$top": TOP})
    out: list[dict] = []
    for ev in events[:MAX_EVENTS]:
        try:
            items = _get(client, f"{base}/events/{ev['EventId']}/eventitems",
                         {"AgendaNote": 1, "MinutesNote": 0, "Attachments": 0})
            out += parse_event_items(items, ev, market_key, client_name, keywords, today)
        except Exception as e:  # noqa: BLE001 - one bad agenda must not lose the others
            store.log_error(market_key, "legistar", f"event {ev.get('EventId')}: {type(e).__name__}: {e}")
    return out


def fetch_live(market_key: str, cfg: dict, since: str, client: httpx.Client) -> list[dict]:
    """Matters touched since the (longer) Legistar lookback plus upcoming agenda matches. Never raises."""
    name = cfg.get("legistar")
    if not name:
        return []
    base, today = API.format(client=name), cfg.get("today") or _today()
    history = (date.fromisoformat(today) - timedelta(days=int(cfg.get("legistar_lookback_days", 365)))).isoformat()
    out: list[dict] = []
    parts = (("matters", lambda: parse_matters(_matters(client, base, min(since, history)), market_key, name)),
             ("agendas", lambda: _agenda_items(client, base, market_key, name, cfg.get("keywords", list(PHRASES)), today)))
    for label, fn in parts:
        try:
            out += fn()
        except Exception as e:  # noqa: BLE001 - one dead source must never stop a sweep
            store.log_error(market_key, "legistar", f"{label}: {type(e).__name__}: {e}")
    return out


# --------------------------------------------------------------------------- #
# Outreach contacts (steps/outreach.py). PUBLIC RECORD ONLY, ROLE ONLY: the parsers below drop every name and
# email address Legistar returns, so nothing personal is ever stored or shown.
# --------------------------------------------------------------------------- #
def parse_sponsors(rows: list[dict]) -> list[int]:
    """Person ids of a matter's sponsors, lead sponsor first. Names are discarded."""
    rows = sorted((r for r in rows or [] if r.get("MatterSponsorNameId")), key=lambda r: r.get("MatterSponsorSequence") or 0)
    return [int(r["MatterSponsorNameId"]) for r in rows]


def parse_office(rows: list[dict], as_of: str, body_hint: str = "Council") -> dict | None:
    """The person's CURRENT seat on the legislative body, as a role: {title, body, term_end}. No names, no email."""
    cur = [r for r in rows or [] if (r.get("OfficeRecordEndDate") or "9999")[:10] >= as_of
           and (r.get("OfficeRecordStartDate") or "0000")[:10] <= as_of and body_hint in (r.get("OfficeRecordBodyName") or "")]
    if not cur:
        return None
    main = next((r for r in cur if (r.get("OfficeRecordBodyName") or "").endswith("Council")), cur[0])
    committees = sorted({r["OfficeRecordBodyName"] for r in rows or []
                         if r.get("OfficeRecordBodyName") and "Committee" in r["OfficeRecordBodyName"]
                         and (r.get("OfficeRecordEndDate") or "9999")[:10] >= as_of})
    return {"title": main.get("OfficeRecordTitle") or "Member", "body": main.get("OfficeRecordBodyName"),
            "term_end": _day(main.get("OfficeRecordEndDate")), "committees": committees}


def fetch_sponsor_role(client_name: str, matter_id: int | str, as_of: str, client: httpx.Client) -> dict | None:
    """Lead sponsor's current role on the council, from the public Legistar record. None on any failure."""
    base = API.format(client=client_name)
    try:
        ids = parse_sponsors(_get(client, f"{base}/matters/{matter_id}/sponsors", {}))
        if not ids:
            return None
        office = parse_office(_get(client, f"{base}/persons/{ids[0]}/officerecords", {}), as_of)
        return office and {**office, "source": f"https://{client_name}.legistar.com/People.aspx"}
    except Exception as e:  # noqa: BLE001 - never raise from an adapter
        store.log_error(client_name, "legistar", f"sponsor lookup failed: {type(e).__name__}")
        return None


def fetch_matter_facts(client_name: str, matter_id: int | str, client: httpx.Client) -> dict:
    """File number and passed date of one matter (public record). {} on any failure."""
    try:
        r = client.get(f"{API.format(client=client_name)}/matters/{matter_id}")
        r.raise_for_status()
        m = r.json()
        return {"file": m.get("MatterFile"), "passed": _day(m.get("MatterPassedDate")),
                "status": m.get("MatterStatusName")}
    except Exception as e:  # noqa: BLE001
        store.log_error(client_name, "legistar", f"matter lookup failed: {type(e).__name__}")
        return {}
