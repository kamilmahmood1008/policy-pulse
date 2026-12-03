"""Source interface: every adapter turns one market's raw feed into dated SourceSignals."""
from __future__ import annotations

from typing import Protocol

from contracts import SourceSignal


class Source(Protocol):
    name: str

    def fetch(self, item: dict, as_of: str) -> list[SourceSignal]:
        """Observations for this market visible on `as_of` (YYYY-MM-DD). Must not raise on empty data."""
        ...
