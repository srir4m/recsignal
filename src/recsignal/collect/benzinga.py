"""Benzinga collector (via Massive, formerly Polygon.io) -- `SPEC.md` section 6.

Covers analyst ratings, analyst insight text, and earnings/guidance. Licensed
history: treat everything archived here as private research input, never
redistributed (`SPEC.md` section 6, legal note).
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime

from recsignal.collect.base import ArchiveObject, Collector


class BenzingaCollector(Collector):
    """Fetches Benzinga payloads and writes them to the archive unparsed."""

    source_id = "benzinga_ratings"

    def fetch(self, since: datetime, until: datetime) -> Iterator[bytes]:
        raise NotImplementedError

    def write(self, payload: bytes, ingest_ts_utc: datetime) -> ArchiveObject:
        raise NotImplementedError
