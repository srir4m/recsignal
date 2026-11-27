"""Placeholder test -- asserts nothing.

Exists so `pytest` collects and passes on a skeleton with no behaviour to test.
Real tests arrive with the milestones (`SPEC.md` section 10); the ones the spec
names outright are:

- M1: a delisted 2019 security resolves correctly and returns bars through its
  final trading day.
- M2: every event has all three timestamps with `effective_ts_utc` non-null;
  re-parsing the full archive is idempotent across multi-event payloads; no
  event changes partition across a re-parse; the partition-rule commit predates
  the earliest `experiment_run.created_at`.
- M3: the simulator's hypothesis property tests (`SPEC.md` section 7), and the
  control-source TOST gate.
"""

from __future__ import annotations


def test_skeleton() -> None:
    """Collect and pass."""
