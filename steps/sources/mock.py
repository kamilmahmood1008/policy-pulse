"""MockSource: reads the (already time-adjusted) feed item and reports its signals as SourceSignals.
Everything it returns is labeled simulated."""
from __future__ import annotations

from contracts import SourceSignal


class MockSource:
    name = "mock"

    def fetch(self, item: dict, as_of: str) -> list[SourceSignal]:
        out: list[SourceSignal] = []
        for kind, sig in (item.get("signals") or {}).items():
            if kind not in ("agenda", "news", "social") or not isinstance(sig, dict):
                continue
            vol = sig.get("count") if kind == "news" else sig.get("volume_multiple") if kind == "social" else None
            out.append({"market": item.get("id", ""), "kind": kind, "date": as_of,
                        "title": f"{item.get('city', '')} {kind}", "url": None,
                        "text": sig.get("summary", ""), "volume": vol, "intensity": sig.get("intensity"),
                        "direction": sig.get("direction"), "source": "mock", "simulated": True})
        return out
