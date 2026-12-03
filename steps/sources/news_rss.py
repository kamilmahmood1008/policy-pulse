"""Live adapter: local news via Google News RSS keyword queries (covers all markets).

The feed is noisy (many hits are about other cities), so every item is marked with a code prefilter:
it must name the market or come from one of the market's local publishers, and must not contain any of
the market's excluded terms. Dropped items are still stored
(prefilter_pass=False) so the sweep can report how many were filtered, but they are never classified.
The Google redirect link is stored as is; articles are not downloaded.
"""
from __future__ import annotations

import time
import xml.etree.ElementTree as ET
from datetime import timezone
from email.utils import parsedate_to_datetime

import httpx

from steps import store
from steps.sources.live_common import doc_id, mentions, strip_html

URL = "https://news.google.com/rss/search"
RETRY_WAIT_S = 10          # one polite retry when Google News rate-limits (HTTP 429)
TOPIC = '("short-term rental" OR "vacation rental" OR Airbnb)'


def build_query(cfg: dict, lookback_days: int) -> str:
    places = " OR ".join(f'"{t}"' for t in cfg["news_terms"])
    return f"{TOPIC} ({places}) when:{lookback_days}d"   # parentheses: else OR swallows the city


def parse_rss(xml_text: str, market_key: str) -> list[dict]:
    out = []
    for item in ET.fromstring(xml_text).iter("item"):
        link = (item.findtext("link") or "").strip()
        pub = item.findtext("pubDate")
        if not link or not pub:
            continue
        publisher = (item.findtext("source") or "").strip() or None
        title = (item.findtext("title") or "").strip()
        text = strip_html(item.findtext("description") or "")
        if publisher:
            title = title.removesuffix(f" - {publisher}")
            text = text.removesuffix(publisher).strip()   # "Austin Monitor" must not count as a mention
        dt = parsedate_to_datetime(pub)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        out.append({"doc_id": doc_id(link), "market": market_key, "source": "news_rss", "kind": "news",
                    "native_id": None, "published": dt.astimezone(timezone.utc).date().isoformat(),
                    "title": title, "url": link, "text": text[:2000], "publisher": publisher, "meta": {}})
    return out


def is_local(doc: dict, cfg: dict) -> bool:
    """Published by one of the market's local outlets (case-insensitive substring)."""
    publisher = (doc.get("publisher") or "").lower()
    return any(p.lower() in publisher for p in cfg.get("local_publishers", []))


def prefilter(doc: dict, cfg: dict) -> bool:
    """Keep items that name this market or come from its local press; excluded terms always win."""
    blob = f"{doc.get('title', '')} {doc.get('text', '')}"
    if mentions(blob, cfg.get("exclude_terms", [])):
        return False
    return is_local(doc, cfg) or mentions(blob, cfg["news_terms"])


def fetch_live(market_key: str, cfg: dict, since: str, client: httpx.Client) -> list[dict]:
    """Documents published on or after `since`. Never raises: errors are logged and give []."""
    try:
        days = int(cfg.get("lookback_days", 30))
        params = {"q": build_query(cfg, days), "hl": "en-US", "gl": "US", "ceid": "US:en"}
        r = client.get(URL, params=params)
        if r.status_code == 429:
            time.sleep(RETRY_WAIT_S)
            r = client.get(URL, params=params)
        r.raise_for_status()
        docs = [d for d in parse_rss(r.text, market_key) if d["published"] >= since]
        return [{**d, "prefilter_pass": prefilter(d, cfg)} for d in docs]
    except Exception as e:  # noqa: BLE001 - one dead source must never stop a sweep
        store.log_error(market_key, "news_rss", f"{type(e).__name__}: {e}")
        return []
