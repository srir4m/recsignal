"""Market data store -- Parquet on disk, queried through DuckDB.

Layout: `<root>/year=YYYY/month=MM/bars.parquet`, one file per month holding
every security. Bars are split-adjusted by the vendor; `dividend` is the cash
dividend on its ex-date, adjusted on the same basis, so close-to-close total
return is `(close_t + dividend_t) / close_{t-1} - 1` (CRSP's `RET`). Split
adjustment rescales price and volume together, so dollar volume is unaffected.

The universe includes delisted securities; their final return is applied by
`returns_panel` (`SPEC.md` 5.2.1), which is what the M1 survivorship check
verifies (`SPEC.md` 11).

`security_id` is stored as its canonical UUID string: Parquet, Polars and DuckDB
share no UUID type, and a canonical form makes string equality identity.

Derived columns (`adv_20d_usd`) are computed on read, never stored, so a
restated bar cannot leave a stale derivative behind.

Polars for the event-study transforms, DuckDB for the heavy bar joins. Not
pandas (`CLAUDE.md`).
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from uuid import UUID

import duckdb
import numpy as np
import numpy.typing as npt
import polars as pl
from pydantic import BaseModel

from recsignal.config import DelistingConfig
from recsignal.store.security_master import SecurityMaster, delisting_return

ADV_WINDOW = 20
"""Bars in the ADV window: prior bars only, today's volume is unknown at entry."""

_KEY = ["security_id", "trade_date"]
_PRICES = ["open", "high", "low", "close"]
_STORED: dict[str, pl.DataType] = {
    "security_id": pl.String(),
    "trade_date": pl.Date(),
    "open": pl.Float64(),
    "high": pl.Float64(),
    "low": pl.Float64(),
    "close": pl.Float64(),
    "volume": pl.Float64(),
    "dividend": pl.Float64(),
}
_LOADED: dict[str, pl.DataType] = {**_STORED, "adv_20d_usd": pl.Float64()}
_RETURNS: dict[str, pl.DataType] = {
    "security_id": pl.String(),
    "trade_date": pl.Date(),
    "ret": pl.Float64(),
    "is_delisting_day": pl.Boolean(),
}


class BarStoreError(ValueError):
    """Bars that are malformed, or inconsistent with the security master."""


class BarSchema(BaseModel):
    """Column contract for one stored daily bar (documentation; frames are checked
    column-wise by `write_bars`, not row by row through this model)."""

    security_id: UUID
    trade_date: date
    open: float
    high: float
    low: float
    close: float
    volume: float
    dividend: float


def _validate(frame: pl.DataFrame) -> pl.DataFrame:
    """Return `frame` restricted to the stored columns, or raise `BarStoreError`."""
    missing = [c for c in _STORED if c not in frame.columns]
    if missing:
        msg = f"bars missing columns: {missing}"
        raise BarStoreError(msg)
    if (
        frame.schema["security_id"] != pl.String
        or frame.schema["trade_date"] != pl.Date
    ):
        msg = "security_id must be String and trade_date must be Date"
        raise BarStoreError(msg)
    try:
        out = frame.select(
            pl.col("security_id"),
            pl.col("trade_date"),
            *(
                pl.col(c).cast(pl.Float64, strict=True)
                for c in _STORED
                if c not in _KEY
            ),
        )
    except pl.exceptions.InvalidOperationError as exc:
        msg = f"non-numeric bar column: {exc}"
        raise BarStoreError(msg) from exc

    null_cols = [
        c for c, n in zip(out.columns, out.null_count().row(0), strict=True) if n
    ]
    if null_cols:
        msg = f"nulls in bar columns: {null_cols}"
        raise BarStoreError(msg)

    for raw in out["security_id"].unique().to_list():
        try:
            canonical = str(UUID(raw))
        except ValueError:
            canonical = None
        if canonical != raw:
            msg = f"security_id {raw!r} is not a canonical UUID string"
            raise BarStoreError(msg)

    checks = {
        # NaN is not null to Polars and fails every comparison, so without this
        # it passes every check below and poisons each return it touches.
        "non-finite value": pl.any_horizontal(
            ~pl.col(c).is_finite() for c in _STORED if c not in _KEY
        ),
        "nonpositive price": pl.any_horizontal(pl.col(c) <= 0 for c in _PRICES),
        "high below open/close/low": pl.col("high")
        < pl.max_horizontal("open", "close", "low"),
        "low above open/close": pl.col("low") > pl.min_horizontal("open", "close"),
        "negative volume": pl.col("volume") < 0,
        "negative dividend": pl.col("dividend") < 0,
    }
    for name, bad in checks.items():
        n_bad = out.select(bad.sum()).item()
        if n_bad:
            msg = f"{n_bad} bar(s) with {name}"
            raise BarStoreError(msg)

    if out.select(pl.struct(_KEY).is_duplicated().any()).item():
        msg = "duplicate (security_id, trade_date) in bars"
        raise BarStoreError(msg)
    return out


def _partition_path(root: Path, year: int, month: int) -> Path:
    return root / f"year={year}" / f"month={month:02d}" / "bars.parquet"


def write_bars(frame: pl.DataFrame, root: Path) -> None:
    """Upsert bars into the year/month-partitioned Parquet dataset.

    The whole frame is validated before anything is written. Within each month
    the new rows replace any stored row with the same `(security_id,
    trade_date)` and leave other securities alone, so re-pulling a vendor file
    is idempotent. Each month file is replaced atomically; a crash mid-call can
    leave some months updated and others not, which a re-run repairs.
    """
    bars = _validate(frame)
    by_month = bars.with_columns(
        _year=pl.col("trade_date").dt.year(),
        _month=pl.col("trade_date").dt.month(),
    ).partition_by(["_year", "_month"], as_dict=True)

    for key, part in by_month.items():
        year, month = int(str(key[0])), int(str(key[1]))
        new = part.drop("_year", "_month")
        path = _partition_path(root, year, month)
        if path.exists():
            kept = pl.read_parquet(path).join(new, on=_KEY, how="anti")
            new = pl.concat([kept, new])
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".parquet.tmp")
        new.sort(_KEY).write_parquet(tmp)
        os.replace(tmp, path)


def _bar_files(root: Path) -> list[str]:
    return sorted(str(p) for p in root.glob("year=*/month=*/bars.parquet"))


def _sql_files(files: list[str]) -> str:
    quoted = ", ".join("'" + f.replace("'", "''") + "'" for f in files)
    return f"read_parquet([{quoted}])"


def _query_bars(
    security_ids: Sequence[UUID], start: date, end: date, root: Path
) -> pl.DataFrame:
    """Stored columns plus `adv_20d_usd` and `prev_close`, for `start..end`.

    History before `start` is read so that window functions see it: the first
    row in range still gets its prior close and a full ADV window.
    """
    files = _bar_files(root)
    if not files or not security_ids:
        return pl.DataFrame(schema={**_LOADED, "prev_close": pl.Float64()})
    sql = f"""
        with b as (
            select
                security_id, trade_date, open, high, low, close, volume, dividend,
                case when count(*) over w = {ADV_WINDOW}
                     then avg(close * volume) over w end as adv_20d_usd,
                lag(close) over (partition by security_id order by trade_date)
                    as prev_close
            from {_sql_files(files)}
            where security_id in (select unnest($ids)) and trade_date <= $end
            window w as (
                partition by security_id order by trade_date
                rows between {ADV_WINDOW} preceding and 1 preceding
            )
        )
        select * from b where trade_date >= $start
        order by security_id, trade_date
    """
    params = {"ids": [str(s) for s in security_ids], "start": start, "end": end}
    with duckdb.connect() as con:
        out: pl.DataFrame = con.execute(sql, params).pl()
    return out


def _last_bar_dates(security_ids: Sequence[UUID], root: Path) -> dict[str, date]:
    """Latest stored bar per security, over all history."""
    files = _bar_files(root)
    if not files or not security_ids:
        return {}
    sql = f"""
        select security_id, max(trade_date) from {_sql_files(files)}
        where security_id in (select unnest($ids)) group by security_id
    """
    with duckdb.connect() as con:
        rows: list[tuple[str, date]] = con.execute(
            sql, {"ids": [str(s) for s in security_ids]}
        ).fetchall()
    return dict(rows)


def load_bars(
    security_ids: Sequence[UUID],
    start: date,
    end: date,
    root: Path,
) -> pl.DataFrame:
    """Daily bars for a set of securities, `start` and `end` inclusive.

    Adds `adv_20d_usd`: mean dollar volume over the 20 bars *before* each date,
    null until 20 prior bars exist (no partial windows). Sorted by
    `(security_id, trade_date)`.
    """
    return _query_bars(security_ids, start, end, root).drop("prev_close")


def returns_panel(
    security_ids: Sequence[UUID],
    start: date,
    end: date,
    root: Path,
    master: SecurityMaster,
    substitutes: DelistingConfig,
) -> pl.DataFrame:
    """Daily total returns with the delisting return applied -- `SPEC.md` 5.2.1.

    Columns: `security_id`, `trade_date`, `ret`, `is_delisting_day`.

    The delisting is dated at the security's final stored bar on or before
    `delist_date` (vendor bars often stop before the formal date). That bar's
    return is compounded with the delisting return: `(1 + r)(1 + dlret) - 1`.
    There are no rows after it: the position is closed and contributes zero to
    subsequent `t`, uniformly across every source and cell.

    Raises `BarStoreError` if a delisted security has bars after `delist_date`,
    and propagates `UnresolvableDelistingReturnError` for a delisting inside the
    window with no defensible return.
    """
    last_bar = _last_bar_dates(security_ids, root)
    delist_rows: list[tuple[str, date, float]] = []
    for sid in security_ids:
        sec = master.get_security(sid)
        final = last_bar.get(str(sid))
        if sec.delist_date is None or final is None:
            continue
        if final > sec.delist_date:
            msg = (
                f"security {sid} has bars through {final}, "
                f"after its delisting on {sec.delist_date}"
            )
            raise BarStoreError(msg)
        if start <= final <= end:
            dlret = delisting_return(sec, substitutes)
            assert dlret is not None  # delist_date is set
            delist_rows.append((str(sid), final, dlret))

    bars = _query_bars(security_ids, start, end, root)
    delist = pl.DataFrame(
        delist_rows,
        schema={"security_id": pl.String, "trade_date": pl.Date, "dlret": pl.Float64},
        orient="row",
    )
    price_ret = (pl.col("close") + pl.col("dividend")) / pl.col("prev_close") - 1
    is_delisting_day = pl.col("dlret").is_not_null()
    out = (
        bars.join(delist, on=_KEY, how="left")
        .with_columns(is_delisting_day=is_delisting_day)
        # A security whose only bar is its delisting day has no price return;
        # the delisting return alone still applies.
        .filter(pl.col("prev_close").is_not_null() | is_delisting_day)
        .with_columns(ret=price_ret.fill_null(0.0))
        .with_columns(
            ret=pl.when(is_delisting_day)
            .then((1 + pl.col("ret")) * (1 + pl.col("dlret")) - 1)
            .otherwise(pl.col("ret"))
        )
        .select(list(_RETURNS))
        .sort(_KEY)
    )
    return out


def characteristics_panel(as_of: date, root: Path) -> pl.DataFrame:
    """Point-in-time panel: size, book-to-market, momentum, dollar volume.

    Book value is lagged six months from fiscal period end, so the panel holds
    only what was public at the time. Never join on current fundamentals
    (`SPEC.md` sections 3.1, 11).

    Not built: needs a fundamentals source (book equity, shares outstanding),
    which is not chosen yet.
    """
    raise NotImplementedError


def to_arrays(frame: pl.DataFrame) -> npt.NDArray[np.float64]:
    """Materialise a frame as the raw arrays the simulator takes.

    The simulator does no I/O; the boundary is crossed here, not there
    (`SPEC.md` section 7). Not built: the array layout is fixed by the
    simulator at M3.
    """
    raise NotImplementedError
