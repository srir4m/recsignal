"""Experiment registry -- `SPEC.md` section 5.4.

INVARIANT (`CLAUDE.md`): every analysis run writes a row here. No exceptions.

Two fields carry more weight than the rest:

- `event_snapshot_id` identifies the event set the run saw -- row count plus a
  content hash over the event ids in scope. `config_hash` alone cannot make a
  run reproducible, because the store is append-only and the same config re-run
  a month later reads more events.
- `market_snapshot_id` does the same for market data, which upserts in place
  (`store/snapshot.py`). A run is reproducible from
  `(config_hash, event_snapshot_id, market_snapshot_id)`.
- `hypothesis_family` and `is_primary` implement section 3.7. Family is
  declared by the run, never inferred afterwards, which is what stops it being
  redrawn around whatever turned out to be significant.

`used_holdout` is set by any run passing `--use-holdout`. Peeking is a
deliberate, logged act (section 5.3).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class ExperimentRun(BaseModel):
    """One row per analysis run."""

    run_id: UUID
    config_hash: str
    event_snapshot_id: str
    market_snapshot_id: str
    parser_version: str
    event_count: int
    hypothesis_family: str
    is_primary: bool
    created_at: datetime
    results_uri: str
    used_holdout: bool


def log_run(run: ExperimentRun) -> UUID:
    """Write the run row. Called before results are considered valid."""
    raise NotImplementedError


def list_runs(hypothesis_family: str | None = None) -> Sequence[ExperimentRun]:
    """Runs, optionally within one family.

    M4 requires the registry to report exactly how many hypotheses have been
    tested and how many were primary (`SPEC.md` section 10).
    """
    raise NotImplementedError


def earliest_run_created_at() -> datetime | None:
    """Timestamp of the first analysis run ever recorded.

    The pre-registration check compares the partition-rule commit timestamp
    against this -- not against the earliest archive fetch. With purchased
    history a fetch-based check passes vacuously and proves nothing
    (`SPEC.md` section 5.3).
    """
    raise NotImplementedError
