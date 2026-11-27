"""Quiver Quantitative congressional trades collector -- `SPEC.md` section 6.

~1,800 equities from January 2016, scraped from STOCK Act filings. The
disclosure lag of up to 45 days makes this the latency stress test: trade date
is `publish_ts_utc`, disclosure date is `effective_ts_utc` (`SPEC.md` 5.2).
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime

from recsignal.collect.base import ArchiveObject, Collector


class QuiverCongressCollector(Collector):
    """Fetches Quiver payloads and writes them to the archive unparsed."""

    source_id = "quiver_congress"

    def fetch(self, since: datetime, until: datetime) -> Iterator[bytes]:
        raise NotImplementedError

    def write(self, payload: bytes, ingest_ts_utc: datetime) -> ArchiveObject:
        raise NotImplementedError
