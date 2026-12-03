"""Pure builders for Live mode (banner, labels, evidence links). No Streamlit state, so unit-testable.
Headlines come from public feeds and are untrusted: they are escaped, shown only as title, publisher,
date and link, and never rendered as markup."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

SCENARIO = "Scenario"
LIVE = "Live"
SWEEP_MIN_GAP_MIN = 30          # at most one button sweep per half hour
NO_SWEEP = "No sweep yet. Run `python sweep.py --once` or click Sweep now."
NO_RESEARCH = ("Nothing to research yet: the sweep found no proposal or rule here that residents would have a "
               "view on (vendor contracts and admin items are skipped).")
DISCLOSURE = ("Live mode reads real public sources: council records through the Legistar API (Austin, Denver, "
              "Nashville) and Google News headlines for all 8 markets. Social media is not monitored. Documents "
              "are labelled by Claude Haiku or by keyword rules, and either can be wrong: open the source before "
              "acting. The company profile (listings and revenue) is fictional. Investigating a market runs the same "
              "research loop as Scenario mode on its public record; synthetic panel results are simulations.")
METHOD = {"llm": "AI-classified (Haiku)", "keyword": "keyword-classified"}
SOURCE = {"legistar": "Legistar", "news_rss": "News"}


def _parse(iso: str | None) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(iso))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _minutes_since(iso: str | None, now: datetime | None = None) -> float | None:
    d = _parse(iso)
    return None if d is None else ((now or datetime.now(timezone.utc)) - d).total_seconds() / 60


def relative_time(iso: str | None, now: datetime | None = None) -> str:
    m = _minutes_since(iso, now)
    if m is None:
        return "at an unknown time"
    if m < 1:
        return "just now"
    if m < 60:
        return f"{int(m)} min ago"
    return f"{int(m // 60)} h ago" if m < 48 * 60 else f"{int(m // 1440)} days ago"


def computed_at(iso: str | None) -> str:
    d = _parse(iso)
    if d is None:
        return "computed from public sources"
    x = d.astimezone(ZoneInfo("America/New_York"))
    return f"computed from public sources at {x:%b} {x.day}, {x.hour % 12 or 12}:{x:%M %p} ET"


def wait_minutes(sweep: dict | None, now: datetime | None = None) -> int:
    """Minutes until the button may sweep again (0 = now)."""
    m = _minutes_since((sweep or {}).get("finished"), now)
    return 0 if m is None or m >= SWEEP_MIN_GAP_MIN else max(1, int(SWEEP_MIN_GAP_MIN - m + 0.999))


def banner(sweep: dict, snapshot: bool = False, now: datetime | None = None) -> str:
    text = (f"Live mode: real public sources, swept {relative_time(sweep.get('finished'), now)} "
            f"({sweep.get('n_docs', 0)} documents, {sweep.get('n_relevant', 0)} relevant). Risk scores use the "
            "same formula as the scenario; they are a triage index, not a probability.")
    return ("Showing a saved snapshot. " if snapshot else "") + text


def error_summary(errors: list[dict] | None) -> str:
    if not errors:
        return "No source errors."
    n: dict[str, int] = {}
    for e in errors:
        n[e.get("source", "?")] = n.get(e.get("source", "?"), 0) + 1
    return "Source errors: " + ", ".join(f"{k} {v}" for k, v in sorted(n.items()))


def md_escape(s) -> str:
    """Plain text for st.markdown: no links, emphasis, HTML or $-math from a headline."""
    s = " ".join(str(s or "").split())
    return re.sub(r"([\\`*_\[\]<>#~|$])", r"\\\1", s)


def safe_url(url) -> str | None:
    u = str(url or "")
    if not u.lower().startswith(("http://", "https://")):
        return None
    return u.replace(" ", "%20").replace("(", "%28").replace(")", "%29")


def link(e: dict) -> str:
    title, url = md_escape(e.get("title")), safe_url(e.get("url"))
    return f"[{title}]({url})" if url else title


def evidence_line(e: dict) -> str:
    parts = [link(e), md_escape(e.get("publisher")), md_escape(e.get("published")),
             SOURCE.get(e.get("source"), md_escape(e.get("source")))]
    if e.get("history"):
        parts.append("*council history, older than 30 days, not scored*")
    return "- " + " · ".join(parts)


def coverage_chips(item: dict) -> list[tuple[str, str]]:
    cov = item.get("coverage") or {}
    return [("Agenda API ✓", "acc") if cov.get("legistar") else ("Agenda: manual (no API)", "warn"),
            ("News ✓", "acc"), ("Social: not monitored", "")]


def market_label(item: dict, r: dict) -> str:
    return f"{item['city']} · {r['score']} {r['tier']}"


def process_line(item: dict) -> str:
    p = item.get("proposal") or {}
    if p.get("type") == "none":
        return "No relevant activity in the scoring window."
    vote = f"vote date {p['vote_date']}" if p.get("vote_date") else "no vote date found"
    return (f"Type: {p.get('type')} · Stage: {str(p.get('stage')).replace('_', ' ')} · {vote} · "
            f"{(p.get('process') or {}).get('body', '')}")
