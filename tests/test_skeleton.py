"""Every module imports cleanly.

Unbuilt milestones are `NotImplementedError` stubs. Importing them still
catches broken imports and signatures before the milestone that fills them in.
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

import importlib
import pkgutil

import pytest

import recsignal

MODULES = sorted(
    m.name for m in pkgutil.walk_packages(recsignal.__path__, prefix="recsignal.")
)


def test_every_subpackage_is_discovered() -> None:
    """Guards the parametrisation below against silently finding nothing."""
    assert {"recsignal.store.bars", "recsignal.execution.simulator"} <= set(MODULES)


@pytest.mark.parametrize("name", MODULES)
def test_module_imports(name: str) -> None:
    importlib.import_module(name)
