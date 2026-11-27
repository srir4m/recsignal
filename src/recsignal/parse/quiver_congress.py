"""Quiver congressional trades parser -- `SPEC.md` sections 5.2, 6.

Effective rule: the disclosure date. The trade date is `publish_ts_utc`, and
the gap between them is the STOCK Act lag, up to 45 days. That gap is reported
as this source's structural embargo, separately from latency, so `l = 0` here
already sits weeks after the trade (`SPEC.md` section 3).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from recsignal.parse.base import Parser
from recsignal.store.events import RecommendationEvent


class QuiverCongressParser(Parser):
    """Congressional trades, one event per disclosed transaction."""

    PARSER_VERSION = "quiver_congress.v0"
    source_id = "quiver_congress"

    def parse(
        self,
        payload: bytes,
        raw_hash: str,
        ingest_ts_utc: datetime,
    ) -> Sequence[RecommendationEvent]:
        raise NotImplementedError

    def effective_ts(
        self,
        publish_ts_utc: datetime,
        payload_fields: dict[str, object],
    ) -> datetime:
        raise NotImplementedError
