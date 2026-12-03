"""Signal sources. Risk scoring only ever sees SourceSignals, so mock and live feeds are interchangeable.

    registry()                      -> sources.json (which adapters each market uses)
    live_registry()                 -> the "live" block of sources.json
    get_source(name)                -> a Source ("mock" is the only implemented adapter)
    collect(item, as_of)            -> list[SourceSignal] for one market
    to_item_signals(signals)        -> the FeedItem `signals` dict that watch/triage already use

Live adapters (legistar.py, news_rss.py) use a separate fetch_live() interface and are run by sweep.py.
"""
from __future__ import annotations

import json
from pathlib import Path

from contracts import SourceSignal
from steps.sources.base import Source
from steps.sources.mock import MockSource

ROOT = Path(__file__).resolve().parent.parent.parent
REGISTRY = ROOT / "sources.json"
_ADAPTERS: dict[str, type[Source]] = {"mock": MockSource}


def registry() -> dict:
    return json.loads(REGISTRY.read_text()) if REGISTRY.exists() else {"default": ["mock"], "markets": {}}


def live_registry() -> dict:
    """Live mode settings and markets (real public sources)."""
    return registry()["live"]


def get_source(name: str) -> Source:
    if name not in _ADAPTERS:
        raise NotImplementedError(f"source adapter '{name}' is planned but not implemented")
    return _ADAPTERS[name]()


def collect(item: dict, as_of: str) -> list[SourceSignal]:
    if item.get("source_mode") == "live":
        return []      # live items arrive with signals already filled in by steps.aggregate
    reg = registry()
    names = reg.get("markets", {}).get(item.get("id"), reg.get("default", ["mock"]))
    out: list[SourceSignal] = []
    for n in names:
        try:
            out += get_source(n).fetch(item, as_of)
        except NotImplementedError:
            continue   # fail soft: a planned adapter never breaks the run
    return out


def to_item_signals(signals: list[SourceSignal]) -> dict:
    """Fold dated observations into {agenda|news|social: Signal}, latest observation per kind."""
    out: dict = {}
    for s in sorted(signals, key=lambda x: x.get("date", "")):
        sig = {"summary": s.get("text", ""), "intensity": s.get("intensity"), "direction": s.get("direction")}
        if s["kind"] == "news" and s.get("volume") is not None:
            sig["count"] = int(s["volume"])
        if s["kind"] == "social" and s.get("volume") is not None:
            sig["volume_multiple"] = float(s["volume"])
        out[s["kind"]] = {k: v for k, v in sig.items() if v is not None}
    return out
