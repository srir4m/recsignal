"""Parser ABC -- `SPEC.md` sections 4.1, 5.2, 5.3.

A parser turns archived bytes into `RecommendationEvent` rows. It is a pure
function of `(bytes, config)` plus its own `PARSER_VERSION`: re-running it over
the full archive must be idempotent, including across multi-event payloads.

Two derivations happen here and nowhere else:

- `effective_ts_utc`, from the `effective_rule` declared per source in
  `config/sources.yaml`. A source with no rule is a startup failure.
- `partition`, recomputed from the committed rule on every parse.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from datetime import datetime

from recsignal.config import SourceConfig
from recsignal.store.events import RecommendationEvent


class Parser(ABC):
    """Turns one archived payload into zero or more canonical events."""

    PARSER_VERSION: str
    source_id: str
    config: SourceConfig

    @abstractmethod
    def parse(
        self,
        payload: bytes,
        raw_hash: str,
        ingest_ts_utc: datetime,
    ) -> Sequence[RecommendationEvent]:
        """Emit events in a stable order.

        `event_ordinal` is the index within this payload and is part of the
        uniqueness key, so a filing carrying several transactions produces
        several rows rather than one surviving row (`SPEC.md` 5.1).
        """

    @abstractmethod
    def effective_ts(
        self,
        publish_ts_utc: datetime,
        payload_fields: dict[str, object],
    ) -> datetime:
        """Apply this source's `effective_rule`. Never returns None.

        If this fell back to `publish_ts_utc`, the system would report alpha at
        a latency no one could have traded (`SPEC.md` 5.2).
        """
