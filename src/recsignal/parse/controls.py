"""Random and null control sources -- `SPEC.md` section 6. Not optional.

Built at M2, alongside the Tier A parsers -- not at M3 where the gate is.
Writing them at M3, under pressure to pass a gate you are already invested in
passing, is how gates end up tuned to the result you wanted.

- Random: picks matched on size and liquidity to each real source's universe,
  fired on the same dates. Matching draws from the same characteristics panel
  section 3.1 uses.
- Null: fires on the same dates with no ticker signal.

Both get `source` rows and partition assignments like any other source. If the
pipeline shows alpha on either, there is a bug.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from recsignal.parse.base import Parser
from recsignal.store.events import RecommendationEvent


class RandomControlParser(Parser):
    """Size- and liquidity-matched random picks on the target source's dates."""

    PARSER_VERSION = "control_random.v0"
    source_id = "control_random"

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


class NullControlParser(Parser):
    """Events on the target source's dates carrying no ticker signal."""

    PARSER_VERSION = "control_null.v0"
    source_id = "control_null"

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
