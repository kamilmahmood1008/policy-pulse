"""Record raw live-source responses for the offline tests (needs network; run once).

  .venv/bin/python scripts/record_live_fixtures.py [news] [legistar]
Then run scripts/secret_scan.py. Hosts: news.google.com, webapi.legistar.com.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from steps import sources  # noqa: E402
from steps.sources import legistar, news_rss  # noqa: E402
from sweep import make_client  # noqa: E402

OUT = ROOT / "tests" / "fixtures" / "live"


def record_news(client) -> None:
    markets = sources.live_registry()["markets"]
    for key, name in (("austin", "gnews_austin.xml"), ("bar-harbor", "gnews_barharbor.xml")):
        r = client.get(news_rss.URL, params={"q": news_rss.build_query(markets[key], 30),
                                             "hl": "en-US", "gl": "US", "ceid": "US:en"})
        r.raise_for_status()
        (OUT / name).write_text(r.text)
        print(name, len(news_rss.parse_rss(r.text, key)), "items")


def record_legistar(client) -> None:
    base = legistar.API.format(client="austintexas")
    today = legistar._today()
    rows = legistar._matters(client, base, "2025-01-01")
    (OUT / "legistar_austintexas_matters.json").write_text(json.dumps(rows, indent=1))
    print("matters", len(rows))
    r = client.get(f"{base}/events", params={"$filter": f"EventDate ge datetime'{today}'", "$orderby": "EventDate",
                                              "$top": 10})
    r.raise_for_status()
    events = r.json()
    (OUT / "legistar_austintexas_events.json").write_text(json.dumps(events, indent=1))
    council = next(e for e in events if e["EventBodyName"] == "City Council")
    r = client.get(f"{base}/events/{council['EventId']}/eventitems",
                   params={"AgendaNote": 1, "MinutesNote": 0, "Attachments": 0})
    r.raise_for_status()
    (OUT / f"legistar_austintexas_eventitems_{council['EventId']}.json").write_text(json.dumps(r.json(), indent=1))
    print("events", len(events), "items", len(r.json()), "event", council["EventId"], council["EventDate"][:10])


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    with make_client() as c:
        if "news" in sys.argv[1:] or len(sys.argv) == 1:
            record_news(c)
        if "legistar" in sys.argv[1:] or len(sys.argv) == 1:
            record_legistar(c)
