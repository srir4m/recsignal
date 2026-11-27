"""SEC EDGAR Form 4 collector -- `SPEC.md` section 6. Free, no licence terms.

One filing carries several transactions, which is why the event store keys on
`(source_id, raw_hash, parser_version, event_ordinal)` -- see `SPEC.md`
section 5.1. The collector still archives the filing whole.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime

from recsignal.collect.base import ArchiveObject, Collector


class EdgarForm4Collector(Collector):
    """Fetches Form 4 filings and writes them to the archive unparsed."""

    source_id = "edgar_form4"

    def fetch(self, since: datetime, until: datetime) -> Iterator[bytes]:
        raise NotImplementedError

    def write(self, payload: bytes, ingest_ts_utc: datetime) -> ArchiveObject:
        raise NotImplementedError
