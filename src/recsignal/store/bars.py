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
from datetime import date, timedelta
from pathlib import Path
from uuid import UUID

import duckdb
import numpy as np
import numpy.typing as npt
import polars as pl
from pydantic import BaseModel

from recsignal.config import DelistingConfig
from recsignal.store.security_master import (
    Security,
    SecurityMaster,
    delisting_return,
)

ADV_WINDOW = 20
"""Bars in the ADV window: prior bars only, today's volume is unknown at entry."""

MOMENTUM_BARS = 252
"""Momentum lookback in bars: twelve months of trading days."""

MOMENTUM_SKIP_BARS = 21
"""Most recent bars skipped by momentum: the short-term reversal month (12-1)."""

BOOK_LAG_MONTHS = 6
"""Book equity is public this long after fiscal period end (`SPEC.md` 3.1)."""

PANEL_LOOKBACK_DAYS = 400
"""Calendar cap on the panel's bar history. 253 trading days span about 367
calendar days; the slack absorbs holidays and short halts, while a long halt
leaves momentum null instead of stretching the window over stale prices."""

BAR_ARRAY_FIELDS = ("open", "high", "low", "close", "volume", "dividend", "adv_20d_usd")
"""Column order of `to_arrays` output: the simulator indexes bars by position."""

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


FUNDAMENTALS_SCHEMA: dict[str, pl.DataType] = {
    "security_id": pl.String(),
    "period_end": pl.Date(),
    "filed_date": pl.Date(),
    "book_equity": pl.Float64(),
}
SHARES_SCHEMA: dict[str, pl.DataType] = {
    "security_id": pl.String(),
    "effective_date": pl.Date(),
    "shares_outstanding": pl.Float64(),
    "filed_date": pl.Date(),
}
_PANEL_BARS: dict[str, pl.DataType] = {
    "security_id": pl.String(),
    "trade_date": pl.Date(),
    "close": pl.Float64(),
    "volume": pl.Float64(),
    "dividend": pl.Float64(),
    "prev_close": pl.Float64(),
    "k": pl.Int64(),
}
_PANEL: dict[str, pl.DataType] = {
    "security_id": pl.String(),
    "last_bar_date": pl.Date(),
    "exchange": pl.String(),
    "close": pl.Float64(),
    "shares_outstanding": pl.Float64(),
    "market_equity": pl.Float64(),
    "fiscal_period_end": pl.Date(),
    "book_equity": pl.Float64(),
    "book_to_market": pl.Float64(),
    "momentum_12_1": pl.Float64(),
    "adv_20d_usd": pl.Float64(),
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


def _check_canonical_ids(frame: pl.DataFrame) -> None:
    for raw in frame["security_id"].unique().to_list():
        try:
            canonical = str(UUID(raw))
        except ValueError:
            canonical = None
        if canonical != raw:
            msg = f"security_id {raw!r} is not a canonical UUID string"
            raise BarStoreError(msg)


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
    # A strict cast still parses numeric strings and maps booleans to 0/1, so a
    # swapped or mistyped vendor column would land silently. Refuse it instead.
    not_numeric = [
        f"{c}: {frame.schema[c]}"
        for c in _STORED
        if c not in _KEY and not frame.schema[c].is_numeric()
    ]
    if not_numeric:
        msg = f"bar value columns must be numeric, got {not_numeric}"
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

    _check_canonical_ids(out)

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


def _bar_files(
    root: Path, start: date | None = None, end: date | None = None
) -> list[str]:
    """Month files, pruned by path to the months overlapping `start..end`."""
    lo = (start.year, start.month) if start else (0, 0)
    hi = (end.year, end.month) if end else (9999, 12)
    files = []
    for p in root.glob("year=*/month=*/bars.parquet"):
        ym = (int(p.parent.parent.name[5:]), int(p.parent.name[6:]))
        if lo <= ym <= hi:
            files.append(str(p))
    return sorted(files)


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
    """  # noqa: S608 -- interpolates constants and quote-escaped paths; values bind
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
    """  # noqa: S608 -- interpolates constants and quote-escaped paths; values bind
    with duckdb.connect() as con:
        rows: list[tuple[str, date]] = con.execute(
            sql, {"ids": [str(s) for s in security_ids]}
        ).fetchall()
    return dict(rows)


def _store_end(root: Path) -> date | None:
    """Latest bar date in the whole store: how far the load has reached.

    Loaders write whole vendor months across every security, so the latest
    date on disk is the store's coverage. A security's own last bar cannot
    tell a delisting from the end of a partial backfill; this can.
    """
    files = _bar_files(root)
    if not files:
        return None
    sql = f"select max(trade_date) from {_sql_files(files)}"  # noqa: S608 -- paths are quote-escaped
    with duckdb.connect() as con:
        row = con.execute(sql).fetchone()
    return None if row is None else row[0]


def _security(master: SecurityMaster, security_id: UUID) -> Security:
    try:
        return master.get_security(security_id)
    except KeyError as exc:
        msg = f"security {security_id} has bars but is not in the security master"
        raise BarStoreError(msg) from exc


def _delisting_bars(
    security_ids: Sequence[UUID], root: Path, master: SecurityMaster
) -> dict[UUID, date]:
    """The bar each delisted security closes on, where the store shows it.

    That is the security's final stored bar on or before `delist_date` (vendor
    bars often stop before the formal date), but only once the store's
    coverage reaches `delist_date`. Before that, the last stored bar is just
    where the load stops, and dating a delisting there would put a fake
    delisting return on it. `returns_panel` and `characteristics_panel` both
    read this, so a name is closed in one exactly when it is closed in the
    other.

    Raises `BarStoreError` for bars after `delist_date`, or for an id missing
    from the master.
    """
    securities = {sid: _security(master, sid) for sid in security_ids}
    delisted = {s: sec for s, sec in securities.items() if sec.delist_date is not None}
    if not delisted:
        return {}
    last_bar = _last_bar_dates(list(delisted), root)
    store_end = _store_end(root)
    out: dict[UUID, date] = {}
    for sid, sec in delisted.items():
        final = last_bar.get(str(sid))
        delist_date = sec.delist_date
        if final is None or delist_date is None:
            continue
        if final > delist_date:
            msg = (
                f"security {sid} has bars through {final}, "
                f"after its delisting on {delist_date}"
            )
            raise BarStoreError(msg)
        if store_end is not None and store_end >= delist_date:
            out[sid] = final
    return out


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


def returns_panel(  # noqa: PLR0913, PLR0917 -- every input explicit, no hidden state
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
    `delist_date` (vendor bars often stop before the formal date), once the
    store's coverage reaches `delist_date` -- see `_delisting_bars`. That bar's
    return is compounded with the delisting return: `(1 + r)(1 + dlret) - 1`.
    There are no rows after it: the position is closed and contributes zero to
    subsequent `t`, uniformly across every source and cell. Repeated ids are
    read once.

    Raises `BarStoreError` if a delisted security has bars after `delist_date`
    or an id is missing from the master, and propagates
    `UnresolvableDelistingReturnError` for a delisting inside the window with no
    defensible return.
    """
    delist_rows: list[tuple[str, date, float]] = []
    for sid, final in _delisting_bars(security_ids, root, master).items():
        if start <= final <= end:
            sec = master.get_security(sid)
            dlret = delisting_return(sec, substitutes)
            if dlret is None:  # only for a security that is not delisted
                msg = f"security {sid} has a delist_date but no delisting return"
                raise BarStoreError(msg)
            delist_rows.append((str(sid), final, dlret))

    bars = _query_bars(security_ids, start, end, root)
    delist = pl.DataFrame(
        delist_rows,
        schema={"security_id": pl.String, "trade_date": pl.Date, "dlret": pl.Float64},
        orient="row",
    )
    price_ret = (pl.col("close") + pl.col("dividend")) / pl.col("prev_close") - 1
    is_delisting_day = pl.col("dlret").is_not_null()
    return (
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


def _validate_input(
    frame: pl.DataFrame,
    schema: dict[str, pl.DataType],
    what: str,
    nullable: frozenset[str] = frozenset(),
) -> pl.DataFrame:
    """Shared column, dtype, null and id checks for the panel's frame inputs."""
    missing = [c for c in schema if c not in frame.columns]
    if missing:
        msg = f"{what} missing columns: {missing}"
        raise BarStoreError(msg)
    for col, dtype in schema.items():
        got = frame.schema[col]
        if dtype == pl.Float64:
            ok = got.is_numeric()  # strict casts still parse strings and bools
        else:
            # A frame built without an explicit schema types an all-None column
            # as Null; for a nullable column that is just "no values".
            ok = got == dtype or (col in nullable and got == pl.Null)
        if not ok:
            want = "numeric" if dtype == pl.Float64 else str(dtype)
            msg = f"{what}.{col} must be {want}, got {got}"
            raise BarStoreError(msg)
    try:
        out = frame.select(pl.col(c).cast(t, strict=True) for c, t in schema.items())
    except pl.exceptions.InvalidOperationError as exc:
        msg = f"non-numeric {what} column: {exc}"
        raise BarStoreError(msg) from exc

    null_cols = [
        c
        for c, n in zip(out.columns, out.null_count().row(0), strict=True)
        if n and c not in nullable
    ]
    if null_cols:
        msg = f"nulls in {what} columns: {null_cols}"
        raise BarStoreError(msg)
    floats = [c for c, t in schema.items() if t == pl.Float64]
    if out.select(pl.any_horizontal(~pl.col(floats).is_finite()).any()).item():
        msg = f"non-finite values in {what}"
        raise BarStoreError(msg)
    _check_canonical_ids(out)
    return out


def validate_fundamentals(frame: pl.DataFrame) -> pl.DataFrame:
    """`FUNDAMENTALS_SCHEMA` rows, checked; raises `BarStoreError` otherwise.

    `filed_date` may be null (only the six-month lag then applies), but a
    fiscal period with several rows needs every one of them dated.
    """
    out = _validate_input(
        frame, FUNDAMENTALS_SCHEMA, "fundamentals", nullable=frozenset({"filed_date"})
    )
    # Two rows for one fiscal period are a restatement. Without filing dates
    # there is no way to say which one was public when, so refuse to guess.
    ambiguous = (
        out.group_by("security_id", "period_end")
        .agg(n=pl.len(), undated=pl.col("filed_date").null_count())
        .filter((pl.col("n") > 1) & (pl.col("undated") > 0))
    )
    if ambiguous.height:
        msg = (
            f"{ambiguous.height} fiscal period(s) with several rows and no "
            "filed_date to order them"
        )
        raise BarStoreError(msg)
    if out.select(
        pl.struct("security_id", "period_end", "filed_date").is_duplicated().any()
    ).item():
        msg = "duplicate (security_id, period_end, filed_date) in fundamentals"
        raise BarStoreError(msg)
    return out


def validate_shares(frame: pl.DataFrame) -> pl.DataFrame:
    """`SHARES_SCHEMA` rows, checked: positive, one row per security and date."""
    out = _validate_input(
        frame, SHARES_SCHEMA, "shares", nullable=frozenset({"filed_date"})
    )
    if out.select((pl.col("shares_outstanding") <= 0).any()).item():
        msg = "nonpositive shares_outstanding"
        raise BarStoreError(msg)
    if out.select(
        pl.struct("security_id", "effective_date").is_duplicated().any()
    ).item():
        msg = "duplicate (security_id, effective_date) in shares"
        raise BarStoreError(msg)
    return out


def _panel_bars(as_of: date, root: Path) -> pl.DataFrame:
    """The last `MOMENTUM_BARS + 1` bars strictly before `as_of`, per security.

    `k` counts back from 1, the last bar before `as_of`. Only bars inside the
    calendar lookback cap are read, so the window cannot stretch over a halt.
    """
    start = as_of - timedelta(days=PANEL_LOOKBACK_DAYS)
    files = _bar_files(root, start, as_of)
    if not files:
        return pl.DataFrame(schema=_PANEL_BARS)
    sql = f"""
        with b as (
            select
                security_id, trade_date, close, volume, dividend,
                lag(close) over w as prev_close,
                row_number() over (
                    partition by security_id order by trade_date desc
                ) as k
            from {_sql_files(files)}
            where trade_date >= $start and trade_date < $as_of
            window w as (partition by security_id order by trade_date)
        )
        select * from b where k <= $max_k
    """  # noqa: S608 -- interpolates constants and quote-escaped paths; values bind
    params = {"start": start, "as_of": as_of, "max_k": MOMENTUM_BARS + 1}
    with duckdb.connect() as con:
        out: pl.DataFrame = con.execute(sql, params).pl()
    return out.cast(pl.Schema(_PANEL_BARS))


def characteristics_panel(
    as_of: date,
    root: Path,
    master: SecurityMaster,
    fundamentals: pl.DataFrame,
    shares: pl.DataFrame,
) -> pl.DataFrame:
    """Point-in-time characteristics, as known at the start of `as_of`.

    One look-ahead rule for every column but `exchange` (below): nothing dated
    on or after `as_of`
    enters, so the panel holds what an order at the open of `as_of` could have
    known (`SPEC.md` 3.1, 11). Columns:

    - `close`, `last_bar_date`: the last bar strictly before `as_of`.
    - `exchange`: the listing exchange on `as_of`, from the master's exchange
      history: NYSE breakpoints use the exchange as of the formation date
      (`SPEC.md` 5.1). The one column dated on `as_of` itself, because a
      transfer is announced before it takes effect.
    - `shares_outstanding`: the latest row with `effective_date < as_of` that,
      when its `filed_date` is known, was filed before `as_of` (shares as of a
      quarter end are reported weeks later; effective is not publish).
      It must be on the same split-adjustment basis as the stored bars, so
      that `close * shares` is market equity (the product is invariant to the
      adjustment; each factor alone is not).
    - `market_equity`: `close * shares_outstanding`; null without shares.
    - `book_equity`, `fiscal_period_end`: the latest fiscal period that is at
      least `BOOK_LAG_MONTHS` past its end (FYE December enters at the end of
      June) and, when `filed_date` is known, filed before `as_of`. Among
      restatements of that period, the latest filed one. Book equity is the
      loader's Fama-French definition; this function does not derive it.
    - `book_to_market`: `book_equity / market_equity`, null when book equity is
      nonpositive (Fama-French drop those from the sort) or either is missing.
    - `momentum_12_1`: total return from bar `k = MOMENTUM_BARS + 1` to bar
      `k = MOMENTUM_SKIP_BARS + 1`, skipping the most recent month; null without
      a full window.
    - `adv_20d_usd`: mean dollar volume of the `ADV_WINDOW` bars before
      `as_of`. It equals `load_bars`' value for a bar dated `as_of` whenever
      those bars fall inside the lookback cap; a name too thinly traded to have
      them there gets null here, where `load_bars` looks further back.

    The universe is every security with a bar inside the lookback cap, no
    delisting before `as_of`, and no position already closed before `as_of` by
    `returns_panel`'s delisting rule (`_delisting_bars`): a name whose bars
    stopped before its formal delisting does not enter matching on a stale
    price. Raw values only: size, book-to-market and ADV
    buckets need NYSE breakpoints and are formed by the consumer
    (`study/matching.py`, the `q` axis), not here.

    Raises `BarStoreError` for malformed inputs, for a security with bars but
    no security-master row, for bars after a security's `delist_date`, or for
    a listed security with no exchange window on `as_of`.
    """
    funds = validate_fundamentals(fundamentals)
    shrs = validate_shares(shares)
    bars = _panel_bars(as_of, root)

    k = pl.col("k")
    recent_adv = k <= ADV_WINDOW
    in_momentum = k.is_between(MOMENTUM_SKIP_BARS + 1, MOMENTUM_BARS)
    log_factor = ((pl.col("close") + pl.col("dividend")) / pl.col("prev_close")).log()
    per_security = bars.group_by("security_id").agg(
        last_bar_date=pl.col("trade_date").filter(k == 1).first(),
        close=pl.col("close").filter(k == 1).first(),
        momentum_12_1=pl.when(k.max() > MOMENTUM_BARS).then(
            log_factor.filter(in_momentum).sum().exp() - 1
        ),
        adv_20d_usd=pl.when(recent_adv.sum() == ADV_WINDOW).then(
            (pl.col("close") * pl.col("volume")).filter(recent_adv).mean()
        ),
    )

    ids = [UUID(s) for s in per_security["security_id"].to_list()]
    closes_on = _delisting_bars(ids, root, master)
    listed: list[str] = []
    for sid in ids:
        sec = master.get_security(sid)
        if sec.delist_date is not None and sec.delist_date < as_of:
            continue
        if sid in closes_on and closes_on[sid] < as_of:
            continue  # returns_panel has already closed the position
        listed.append(str(sid))

    listings = {sid: master.exchange_as_of(UUID(sid), as_of) for sid in listed}
    unlisted = [sid for sid, exchange in listings.items() if exchange is None]
    if unlisted:
        # Matching selects NYSE names on this column; a silent null would
        # shrink the breakpoint set instead of failing.
        msg = (
            f"{len(unlisted)} listed securities have no exchange window on "
            f"{as_of}, e.g. {unlisted[0]}"
        )
        raise BarStoreError(msg)
    exchanges = pl.DataFrame(
        {"security_id": list(listings), "exchange": list(listings.values())},
        schema={"security_id": pl.String, "exchange": pl.String},
    )

    shares_filed = pl.col("filed_date").is_null() | (pl.col("filed_date") < as_of)
    known_shares = (
        shrs.filter((pl.col("effective_date") < as_of) & shares_filed)
        .sort("security_id", "effective_date")
        .unique("security_id", keep="last")
        .select("security_id", "shares_outstanding")
    )
    public = pl.col("period_end").dt.offset_by(f"{BOOK_LAG_MONTHS}mo") <= as_of
    filed = pl.col("filed_date").is_null() | (pl.col("filed_date") < as_of)
    known_book = (
        funds.filter(public & filed)
        .sort("security_id", "period_end", "filed_date", nulls_last=False)
        .unique("security_id", keep="last")
        .select("security_id", "book_equity", fiscal_period_end=pl.col("period_end"))
    )

    market_equity = pl.col("close") * pl.col("shares_outstanding")
    out = (
        per_security.filter(pl.col("security_id").is_in(listed))
        .join(exchanges, on="security_id", how="left")
        .join(known_shares, on="security_id", how="left")
        .join(known_book, on="security_id", how="left")
        .with_columns(market_equity=market_equity)
        .with_columns(
            book_to_market=pl.when(pl.col("book_equity") > 0).then(
                pl.col("book_equity") / pl.col("market_equity")
            )
        )
        .select(list(_PANEL))
        .sort("security_id")
    )
    return out.cast(pl.Schema(_PANEL))


def to_arrays(frame: pl.DataFrame) -> npt.NDArray[np.float64]:
    """One security's bars as the raw 2-D array the simulator takes.

    Shape `(n_bars, len(BAR_ARRAY_FIELDS))`, float64, C-contiguous, columns in
    `BAR_ARRAY_FIELDS` order. Row `i` is the simulator's `timestamp == i`, so
    rows must be in strictly increasing `trade_date`; a null `adv_20d_usd`
    becomes NaN. The simulator does no I/O; the boundary is crossed here, not
    there (`SPEC.md` section 7).
    """
    missing = [
        c
        for c in ("security_id", "trade_date", *BAR_ARRAY_FIELDS)
        if c not in frame.columns
    ]
    if missing:
        msg = f"frame missing columns for the simulator: {missing}"
        raise BarStoreError(msg)
    if frame["security_id"].n_unique() > 1:
        msg = "to_arrays takes one security at a time"
        raise BarStoreError(msg)
    dates = frame["trade_date"]
    if not dates.is_sorted() or dates.is_duplicated().any():
        msg = "trade_date must be strictly increasing"
        raise BarStoreError(msg)
    arr = frame.select(pl.col(f).cast(pl.Float64) for f in BAR_ARRAY_FIELDS)
    return np.ascontiguousarray(arr.to_numpy(), dtype=np.float64)
