"""Event store -- Postgres access and the Pydantic models -- `SPEC.md` 5.1.

INVARIANTS carried here:

- The three timestamps are three columns, never one (`SPEC.md` 5.2).
- `effective_ts_utc` is non-null and rule-derived at parse time.
- `partition` is recomputed on every parse from the committed rule in
  `config/partitions.yaml`, never frozen at first write (`SPEC.md` 5.3).
- Uniqueness is `(source_id, raw_hash, parser_version, event_ordinal)`; without
  the ordinal, multi-event payloads lose all but one event, and the losses are
  not a random sample.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from recsignal.config import PartitionConfig

Direction = Literal["buy", "sell", "hold", "trim", "add"]
Partition = Literal["train", "validation", "holdout"]


class Source(BaseModel):
    """A publishing platform. Controls get rows here too (`SPEC.md` section 6)."""

    source_id: str
    name: str
    tier: str
    cadence: str


class RecommendationEvent(BaseModel):
    """One recommendation, canonical form.

    `ticker_raw` is what the source said; `security_id` is the permanent
    identity it resolved to as-of `effective_ts_utc` (`SPEC.md` 5.1).
    """

    event_id: UUID
    source_id: str
    security_id: UUID | None
    ticker_raw: str
    direction: Direction
    publish_ts_utc: datetime
    ingest_ts_utc: datetime
    effective_ts_utc: datetime
    conviction: float | None
    parser_version: str
    raw_hash: str
    event_ordinal: int
    partition: Partition
    created_at: datetime


class EventSnapshot(BaseModel):
    """The event set one analysis run saw -- `SPEC.md` section 5.4.

    Row count plus a content hash over the event ids in scope. `config_hash`
    alone cannot make a run reproducible: the store is append-only, so the same
    config re-run a month later reads more events.
    """

    event_snapshot_id: str
    event_count: int


def assign_partition(effective_ts_utc: datetime, rule: PartitionConfig) -> Partition:
    """Apply the committed partition rule. Reads effective, never ingest.

    Backfilled history has a uniform ingest date and would collapse into one
    partition (`SPEC.md` 5.3).
    """
    raise NotImplementedError


def write_events(events: Sequence[RecommendationEvent]) -> int:
    """Upsert on the unique index. Re-parsing the same archive is idempotent."""
    raise NotImplementedError


def read_events(
    source_ids: Sequence[str],
    partitions: Sequence[Partition],
    *,
    use_holdout: bool = False,
) -> Sequence[RecommendationEvent]:
    """Read events for analysis.

    INVARIANT (`CLAUDE.md`): requesting `holdout` without `use_holdout=True` is
    an error, and any run that sets it records `used_holdout = true` in the
    registry. Peeking is deliberate and logged, or it does not happen.
    """
    raise NotImplementedError


def snapshot(events: Sequence[RecommendationEvent]) -> EventSnapshot:
    """Compute the `event_snapshot_id` for a run."""
    raise NotImplementedError
