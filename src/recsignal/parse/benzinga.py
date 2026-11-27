"""Benzinga ratings parser -- `SPEC.md` sections 5.2, 6.

Effective rule: next market open at or after publish for overnight changes,
publish itself when the market is already open. An overnight upgrade cannot be
traded at 4am; the reaction lands in the opening print, and what survives past
that print is the thing being measured.

Direction and, where the payload supplies one, conviction. Conviction is ranked
within source only -- never compared across sources (`SPEC.md` 3.2, 13.3).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from recsignal.parse.base import Parser
from recsignal.store.events import RecommendationEvent


class BenzingaRatingsParser(Parser):
    """Upgrades, downgrades, and initiations, with previous rating and target."""

    PARSER_VERSION = "benzinga_ratings.v0"
    source_id = "benzinga_ratings"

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
