"""OUTREACH step: proactive, relationship-building outreach in LOW-risk markets (docs/AGENT_OUTREACH_PRINCIPLES.md).

When a quiet market does something favourable (a passed ordinance or resolution in the public record), the agent:
  1. finds the opportunity in the live sweep store (code-built, no spend),
  2. researches who acted, from the public Legistar record, reduced to a ROLE (no names, no personal contact data),
  3. drafts one short, disclosed email (Claude; canned fixture in LLM_MOCK mode),
  4. checks it against the principles (`check`), and
  5. waits for a person to approve it. Approved messages go to a local outbox (results/outbox/*.eml).

Real sending exists but is OFF: it needs an official recipient address, OUTREACH_SEND=1 and SMTP_* settings in .env.

States (results/outreach_<market>.json): draft -> queued (approved, in the local outbox) -> sent | failed.
"""
from __future__ import annotations

import json
import os
import re
import smtplib
from datetime import date, datetime, timezone
from email.message import EmailMessage
from pathlib import Path

import config
import llm
from contracts import Emit, make_event, noop_emit
from steps import learn

STEP = "outreach"
PRINCIPLES_DOC = "docs/AGENT_OUTREACH_PRINCIPLES.md"
ROOT = Path(__file__).resolve().parent.parent
LOOKBACK_DAYS = 365
LOW_RISK_BELOW = 30          # risk index under this = Low tier (config.TIER thresholds)
MAX_WORDS = 200
MATTER_RANK = {"Bill": 0, "Ordinance": 0, "Resolution": 1}
FORBIDDEN = ("astroturf", "fake grassroots", "pose as", "posing as", "undisclosed", "swing vote", "voter file",
             "bribe", "anonymous", "free stay", "free night", "complimentary", "discount", "gift", "tickets",
             "donation", "contribution", "campaign", "election", "re-election", "endorse",
             "remember this vote", "or else", "consequences")
DISCLOSURE_MARKERS = ("operates short-term rentals", "on the company's behalf", "on behalf of hosthaven")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def path_for(market: str) -> Path:
    return learn.RESULTS / f"outreach_{market}.json"


def outbox_dir() -> Path:
    return learn.RESULTS / "outbox"


def load(market: str) -> dict | None:
    p = path_for(market)
    try:
        return json.loads(p.read_text()) if p.exists() else None
    except (OSError, json.JSONDecodeError):
        return None


def save(o: dict) -> dict:
    learn.RESULTS.mkdir(parents=True, exist_ok=True)
    path_for(o["market"]).write_text(json.dumps(o, indent=2))
    return o


def _log(o: dict, status: str, note: str) -> None:
    o["status"] = status
    o.setdefault("history", []).append({"at": _now(), "status": status, "note": note})


def clear_mock() -> int:
    """Demo reset: remove outreach drafted from canned text (and their outbox files). Real ones are kept."""
    n = 0
    for p in learn.RESULTS.glob("outreach_*.json"):
        try:
            o = json.loads(p.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if o.get("mode") == "mock":
            eml = (o.get("queued") or {}).get("path")
            if eml and Path(eml).exists():
                Path(eml).unlink()
            p.unlink()
            n += 1
    return n


# --------------------------------------------------------------------------- #
# 1. Opportunities: favourable, concluded public actions in low-risk markets
# --------------------------------------------------------------------------- #
def _matter_id(url: str | None) -> str | None:
    m = re.search(r"[?&]ID=(\d+)", url or "")
    return m.group(1) if m else None


def pick_opportunity(docs: list[dict]) -> dict | None:
    """Best outreach trigger among one market's stored docs: a PASSED, PERMISSIVE Legistar action.
    Ordinances/bills beat resolutions (broader than a single-address exemption); then newest."""
    good = []
    for d in docs:
        cls = d.get("classification") or {}
        meta = d.get("meta") or {}
        if isinstance(cls, str):
            cls = json.loads(cls)
        if isinstance(meta, str):
            meta = json.loads(meta)
        if d.get("source") != "legistar" or not cls.get("relevant") or cls.get("stance") != "permissive":
            continue
        if cls.get("stage") != "passed" and meta.get("stage_hint") != "passed":
            continue
        good.append((MATTER_RANK.get(meta.get("matter_type"), 2), -(int((meta.get("agenda_date") or d["published"])
                                                                         .replace("-", "")[:8]) or 0), d, cls, meta))
    if not good:
        return None
    _, _, d, cls, meta = sorted(good, key=lambda x: (x[0], x[1]))[0]
    return {"doc_id": d["doc_id"], "title": d.get("title"), "summary": cls.get("summary"), "url": d.get("url"),
            "matter_id": d.get("native_id") or _matter_id(d.get("url")), "matter_type": meta.get("matter_type"),
            "passed": meta.get("passed") or meta.get("agenda_date") or d.get("published"), "body": meta.get("body"),
            "file": meta.get("file"), "classified_by": cls.get("method")}


def opportunities(risk: list[dict], as_of: str | None = None, conn=None, low_risk_only: bool = True) -> list[dict]:
    """Live markets with a favourable passed action, from the sweep store. Empty if there is no store.
    Outreach uses low-risk markets only; the map's good-news marker uses every market (low_risk_only=False)."""
    from steps import store
    from steps.sources import live_registry
    as_of = as_of or date.today().isoformat()
    since = date.fromordinal(date.fromisoformat(as_of).toordinal() - LOOKBACK_DAYS).isoformat()
    try:
        conn = conn or store.connect()
        cfg = live_registry()["markets"]
    except Exception:  # noqa: BLE001
        return []
    out = []
    for r in risk:
        market = str(r.get("item_id", "")).replace("live-", "")
        if market not in cfg or (low_risk_only and (r.get("score") or 0) >= LOW_RISK_BELOW):
            continue
        opp = pick_opportunity(store.docs_for(conn, market, since))
        if opp:
            out.append({"market": market, "city": cfg[market]["city"], "legistar": cfg[market].get("legistar"),
                        "risk_score": r.get("score"), "risk_tier": r.get("tier"), **opp})
    return out


def good_news(risk: list[dict], as_of: str | None = None, conn=None) -> dict[str, str]:
    """{item_id: one-line hover text} for markets that passed something favourable in the last year."""
    out = {}
    for o in opportunities(risk, as_of, conn, low_risk_only=False):
        when = o.get("passed") or ""
        try:
            when = date.fromisoformat(str(when)[:10]).strftime("%b %-d, %Y")
        except ValueError:
            pass
        rec = load(o["market"]) or {}
        status = {"draft": "outreach drafted, awaiting approval", "queued": "outreach approved, in the outbox",
                  "sent": "outreach sent"}.get(rec.get("status"), "")
        what = (o.get("summary") or o.get("title") or "a favourable short-term rental action").rstrip(".")
        file_no = o.get("file") or (rec.get("opportunity") or {}).get("file") or "Council action"
        out[f"live-{o['market']}"] = (f"{file_no} passed {when}: {what}."
                                      + (f" {status[0].upper() + status[1:]}." if status else ""))
    return out


# --------------------------------------------------------------------------- #
# 2. Contact: a role from the public record
# --------------------------------------------------------------------------- #
def research_contact(opp: dict, as_of: str | None = None, client=None) -> dict:
    """The lead sponsor's current council role (Legistar), or the acting body as a fallback. Never a name."""
    as_of = as_of or date.today().isoformat()
    role = None
    if opp.get("legistar") and opp.get("matter_id") and (client is not None or os.getenv("PP_OFFLINE") != "1"):
        import certifi
        import httpx
        from steps.sources.legistar import fetch_sponsor_role
        own = client is None
        client = client or httpx.Client(timeout=10, verify=certifi.where(),
                                        headers={"User-Agent": "policy-pulse-research/0.1 (hackathon prototype)"})
        try:
            role = fetch_sponsor_role(opp["legistar"], opp["matter_id"], as_of, client)
            if not opp.get("file"):
                from steps.sources.legistar import fetch_matter_facts
                facts = fetch_matter_facts(opp["legistar"], opp["matter_id"], client)
                opp["file"] = facts.get("file")
                opp["passed"] = facts.get("passed") or opp.get("passed")
        finally:
            if own:
                client.close()
    city = opp["city"].split(",")[0]
    if role:
        body = "Metro Council" if "Metropolitan" in (role.get("body") or "") else role.get("body")
        return {"role": f"{body} member, lead sponsor of this {(opp.get('matter_type') or 'item').lower()}",
                "salutation": "Dear Council Member,", "body": role.get("body"), "term_end": role.get("term_end"),
                "committees": role.get("committees", [])[:4], "source": role.get("source"), "found_by": "legistar_sponsor"}
    return {"role": f"{opp.get('body') or city + ' council'} (the office that acted)", "salutation": "Dear Council Members,",
            "body": opp.get("body"), "term_end": None, "committees": [], "source": opp.get("url"), "found_by": "fallback"}


# --------------------------------------------------------------------------- #
# 3-4. Draft + principle checks
# --------------------------------------------------------------------------- #
def _profile(city: str) -> dict:
    try:
        p = json.loads((ROOT / "company_profile.json").read_text())
        return {"company": p.get("company", "").split(" (")[0] or "Hosthaven", **(p.get("cities", {}).get(city) or {})}
    except (OSError, json.JSONDecodeError):
        return {"company": "Hosthaven"}


def draft(opp: dict, contact: dict) -> dict:
    prof = _profile(opp["city"])
    payload = {"city": opp["city"], "action": {k: opp.get(k) for k in ("title", "summary", "url", "passed", "file",
                                                                         "matter_type", "body")},
               "recipient_role": contact["role"], "salutation": contact["salutation"],
               "company": prof.get("company"), "registered_listings_in_city": prof.get("listings"),
               "sender": "[Your name], Local Policy Lead", "max_words": MAX_WORDS}
    out = llm.call_json(STEP, llm.load_prompt("outreach"), json.dumps(payload, indent=1), key=opp["market"],
                        model=config.MODEL_MAIN, max_tokens=1200)
    return {"subject": str(out.get("subject", "")).strip(), "body": str(out.get("body", "")).strip(),
            "ask": out.get("ask"), "notes": out.get("notes")}


def check(d: dict, opp: dict) -> list[dict]:
    """Principle checks (docs/AGENT_OUTREACH_PRINCIPLES.md). Every one must pass before approval."""
    text = f"{d.get('subject', '')}\n{d.get('body', '')}"
    low = text.lower()
    words = len(re.findall(r"\b\w+\b", d.get("body", "")))
    bad = [w for w in FORBIDDEN if re.search(rf"\b{re.escape(w)}\b", low)]
    year = (opp.get("passed") or "")[:4]
    cites = bool(opp.get("file") and opp["file"].lower() in low) or (bool(year) and year in text)
    asks = d.get("body", "").count("?") + len(re.findall(r"\b(glad|happy) to (share|meet)\b", low))
    return [
        {"rule": "Says who we are", "ok": any(m in low for m in DISCLOSURE_MARKERS),
         "note": "Company named, and that it operates short-term rentals here."},
        {"rule": "Cites the public record", "ok": cites and bool(opp.get("url")),
         "note": "Names the action by number or date; source link kept."},
        {"rule": f"Under {MAX_WORDS} words", "ok": 0 < words <= MAX_WORDS, "note": f"{words} words."},
        {"rule": "One soft ask", "ok": asks <= 1, "note": "At most one offer or question."},
        {"rule": "No gifts, pressure or campaign talk", "ok": not bad,
         "note": "Clean." if not bad else "Remove: " + ", ".join(bad)},
        {"rule": "Role, not a person", "ok": True, "note": "Addressed to the office; no names stored."},
    ]


def all_ok(o: dict) -> bool:
    return all(c["ok"] for c in o.get("checks") or [])


# --------------------------------------------------------------------------- #
# State transitions
# --------------------------------------------------------------------------- #
def prepare(opp: dict, emit: Emit = noop_emit, as_of: str | None = None, client=None) -> dict:
    """Research the contact and draft the email. Keeps an existing queued/sent record."""
    old = load(opp["market"])
    if old and (old.get("status") in ("queued", "sent") or old.get("opportunity", {}).get("doc_id") == opp["doc_id"]):
        return old
    contact = research_contact(opp, as_of, client)
    emit(make_event(STEP, "progress", f"{opp['city']}: contact from the public record: {contact['role']}"))
    d = draft(opp, contact)
    o = {"market": opp["market"], "city": opp["city"], "mode": "mock" if config.llm_mock() else "real",
         "created_at": _now(), "opportunity": opp, "contact": contact, "draft": d, "recipient": None,
         "principles": PRINCIPLES_DOC, "history": []}
    o["checks"] = check(d, opp)
    _log(o, "draft", f"Drafted a note to {contact['role']} about {opp.get('file') or opp.get('title', '')[:60]}.")
    emit(make_event(STEP, "decision",
                    f"Claude decided to thank {contact['role']} in {opp['city']} for a favourable action "
                    f"({opp.get('summary') or opp.get('title', '')[:80]}); waiting for approval, nothing sent."))
    return save(o)


def update(market: str, *, subject: str | None = None, body: str | None = None, recipient: str | None = None) -> dict:
    o = load(market)
    if not o or o["status"] in ("queued", "sent"):
        return o
    if subject is not None:
        o["draft"]["subject"] = subject
    if body is not None:
        o["draft"]["body"] = body
    if recipient is not None:
        o["recipient"] = recipient.strip() or None
    o["checks"] = check(o["draft"], o["opportunity"])
    return save(o)


def to_email(o: dict, sender: str | None = None) -> EmailMessage:
    msg = EmailMessage()
    msg["Subject"] = o["draft"]["subject"]
    msg["From"] = sender or os.getenv("SMTP_FROM") or "policy-team@example.invalid"
    msg["To"] = o.get("recipient") or "add-official-address@example.invalid"
    msg["X-Policy-Pulse-Source"] = o["opportunity"].get("url") or ""
    msg["X-Policy-Pulse-Approved-By"] = (o.get("approval") or {}).get("approved_by", "")
    msg.set_content(o["draft"]["body"])
    return msg


class OutboxTransport:
    """Default transport: write the approved message to results/outbox/ as .eml. Never leaves the machine."""
    name = "outbox"

    def deliver(self, o: dict) -> dict:
        outbox_dir().mkdir(parents=True, exist_ok=True)
        p = outbox_dir() / f"{o['market']}_{datetime.now(timezone.utc):%Y%m%dT%H%M%S}.eml"
        p.write_bytes(bytes(to_email(o)))
        return {"transport": self.name, "path": str(p)}


class SMTPTransport:
    """Real sending. Refuses unless OUTREACH_SEND=1, SMTP_HOST/SMTP_USER/SMTP_PASSWORD/SMTP_FROM are set in .env,
    and the message has an official recipient address. Secrets are read from the environment, never logged."""
    name = "smtp"

    def ready(self, o: dict) -> tuple[bool, str]:
        if os.getenv("OUTREACH_SEND") != "1":
            return False, "off until OUTREACH_SEND=1 is set, after counsel signs off."
        if not o.get("recipient"):
            return False, "needs the official's published office address."
        missing = [k for k in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "SMTP_FROM") if not os.getenv(k)]
        if missing:
            return False, "missing in .env: " + ", ".join(missing)
        return True, ""

    def deliver(self, o: dict) -> dict:
        ok, why = self.ready(o)
        if not ok:
            raise RuntimeError(why)
        with smtplib.SMTP(os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT", "587")), timeout=20) as s:
            s.starttls()
            s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
            s.send_message(to_email(o, os.environ["SMTP_FROM"]))
        return {"transport": self.name, "to": o["recipient"]}


def approve(market: str, approved_by: str, emit: Emit = noop_emit) -> dict:
    """A person approved the draft: record it and queue it in the local outbox (nothing is sent)."""
    o = load(market)
    if not o:
        raise ValueError(f"no outreach draft for {market}")
    if o["status"] != "draft":
        return o
    if not all_ok(o):
        raise ValueError("the draft fails a principle check: " + ", ".join(c["rule"] for c in o["checks"] if not c["ok"]))
    o["approval"] = {"approved_at": _now(), "approved_by": approved_by}
    o["queued"] = OutboxTransport().deliver(o)
    _log(o, "queued", f"Approved by {approved_by}; saved to the local outbox. Not sent.")
    emit(make_event(STEP, "result", f"{o['city']}: outreach approved and queued in the local outbox (not sent)."))
    return save(o)


def send(market: str, transport=None, emit: Emit = noop_emit) -> dict:
    """Send a queued message through a real transport (SMTP). Refuses unless every condition is met."""
    o = load(market)
    if not o or o["status"] != "queued":
        raise ValueError("only an approved, queued message can be sent")
    transport = transport or SMTPTransport()
    try:
        res = transport.deliver(o)
    except Exception as e:  # noqa: BLE001
        o["error"] = str(e)[:300]
        save(o)
        raise
    o["sent"] = {**res, "sent_at": _now()}
    _log(o, "sent", f"Sent via {res['transport']}.")
    emit(make_event(STEP, "result", f"{o['city']}: outreach sent via {res['transport']}."))
    return save(o)
