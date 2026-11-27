"""SEC Form 4 parser -- `SPEC.md` sections 5.2, 6.

Effective rule: the filing acceptance timestamp, which is when the filing
became public -- not the transaction date, which is `publish_ts_utc`.

One filing carries several transactions, so this parser is the primary reason
`event_ordinal` exists. Multi-transaction filings are systematically larger and
more clustered than single ones, so dropping them is a biased loss, not a
random one (`SPEC.md` 5.1).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from recsignal.parse.base import Parser
from recsignal.store.events import RecommendationEvent


class EdgarForm4Parser(Parser):
    """Insider transactions, one event per reported transaction."""

    PARSER_VERSION = "edgar_form4.v0"
    source_id = "edgar_form4"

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
