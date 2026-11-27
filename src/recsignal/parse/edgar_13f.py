"""SEC 13F parser -- `SPEC.md` sections 5.2, 6.

Effective rule: the filing date, not the period end. Quarterly and stale by
design; the low-frequency anchor of the source set. Cohort grain is quarterly,
because forcing a fine grain onto a sparse source yields cohorts of one, where
a rank correlation is undefined (`SPEC.md` 3.2).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from recsignal.parse.base import Parser
from recsignal.store.events import RecommendationEvent


class Edgar13FParser(Parser):
    """Institutional holdings changes, one event per position change."""

    PARSER_VERSION = "edgar_13f.v0"
    source_id = "edgar_13f"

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
