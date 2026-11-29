"""Market-data snapshot id -- `SPEC.md` 5.4.

The bar and fundamentals stores upsert in place, so a run is reproducible only
if the registry also records which market data it read.
"""

from __future__ import annotations

import shutil
from datetime import date
from pathlib import Path
from uuid import UUID, uuid4

from recsignal.store.bars import write_bars
from recsignal.store.fundamentals import write_shares
from recsignal.store.snapshot import market_snapshot_id
from tests.test_bars import _bars, _delisted, _master
from tests.test_fundamentals import _shares

MASTER = _master()


def _stores(root: Path, security_id: UUID | None = None) -> tuple[Path, Path]:
    bars, funds = root / "bars", root / "fundamentals"
    a = security_id or uuid4()
    write_bars(_bars(a, date(2020, 1, 30), [10.0, 11.0, 12.0]), bars)
    write_shares(_shares([(a, date(2020, 1, 1), 100.0)]), funds)
    return bars, funds


def test_same_bytes_same_id_wherever_the_stores_live(tmp_path: Path) -> None:
    bars, funds = _stores(tmp_path / "a")
    moved = tmp_path / "b"
    shutil.copytree(tmp_path / "a", moved)

    assert market_snapshot_id(bars, funds, MASTER) == market_snapshot_id(
        moved / "bars", moved / "fundamentals", MASTER
    )


def test_a_restated_bar_changes_the_id(tmp_path: Path) -> None:
    a = uuid4()
    bars, funds = _stores(tmp_path, a)
    before = market_snapshot_id(bars, funds, MASTER)
    write_bars(_bars(a, date(2020, 1, 31), [11.5]), bars)

    assert market_snapshot_id(bars, funds, MASTER) != before


def test_a_change_to_either_store_changes_the_id(tmp_path: Path) -> None:
    bars, funds = _stores(tmp_path)
    before = market_snapshot_id(bars, funds, MASTER)
    write_shares(_shares([(uuid4(), date(2020, 1, 1), 5.0)]), funds)

    assert market_snapshot_id(bars, funds, MASTER) != before


def test_the_two_stores_are_not_interchangeable(tmp_path: Path) -> None:
    """The same file under the other root is different market data."""
    bars, funds = _stores(tmp_path)

    assert market_snapshot_id(bars, funds, MASTER) != market_snapshot_id(
        funds, bars, MASTER
    )


def test_leftover_temp_files_are_ignored(tmp_path: Path) -> None:
    """A crash mid-write leaves `*.parquet.tmp`; it was never served."""
    bars, funds = _stores(tmp_path)
    before = market_snapshot_id(bars, funds, MASTER)
    (funds / "shares.parquet.tmp").write_bytes(b"partial")

    assert market_snapshot_id(bars, funds, MASTER) == before


def test_empty_stores_have_a_stable_id(tmp_path: Path) -> None:
    empty = market_snapshot_id(tmp_path / "x", tmp_path / "y", MASTER)

    assert empty == market_snapshot_id(tmp_path / "p", tmp_path / "q", MASTER)
    assert len(empty) == 64


# --- the security master is market data too ---------------------------------


def test_a_corrected_delisting_return_changes_the_id(tmp_path: Path) -> None:
    """CRSP restating one DLRET moves every CAR spanning it."""
    a = uuid4()
    bars, funds = _stores(tmp_path, a)
    before = _master(_delisted(a, date(2020, 2, 3), -0.30))
    after = _master(_delisted(a, date(2020, 2, 3), -0.85))

    assert market_snapshot_id(bars, funds, before) != market_snapshot_id(
        bars, funds, after
    )


def test_master_row_order_and_surrogate_ids_do_not_matter(tmp_path: Path) -> None:
    """Reloading the same rows (fresh row uuids, any order) is the same data."""
    a, b = uuid4(), uuid4()
    one = _master(
        _delisted(a, date(2020, 2, 3), -0.3), _delisted(b, date(2021, 1, 4), -0.5)
    )
    two = _master(
        _delisted(b, date(2021, 1, 4), -0.5), _delisted(a, date(2020, 2, 3), -0.3)
    )

    assert market_snapshot_id(tmp_path, tmp_path, one) == market_snapshot_id(
        tmp_path, tmp_path, two
    )


# --- exactly the files the readers open --------------------------------------


def test_files_the_readers_never_open_are_ignored(tmp_path: Path) -> None:
    bars, funds = _stores(tmp_path)
    before = market_snapshot_id(bars, funds, MASTER)
    (bars / "debug.parquet").write_bytes(b"notebook export")
    (funds / "x.parquet").mkdir()

    assert market_snapshot_id(bars, funds, MASTER) == before
