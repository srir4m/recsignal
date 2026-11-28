"""Fundamentals and shares store -- the vendor-neutral inputs to the panel.

Two small Parquet tables under one root, `fundamentals.parquet` and
`shares.parquet`, with the column contract `characteristics_panel` reads
(`store/bars.py`: `FUNDAMENTALS_SCHEMA`, `SHARES_SCHEMA`). A vendor loader --
CRSP/Compustat, or the EDGAR XBRL fallback -- maps its own columns onto these
and writes them here; nothing above this module knows which vendor it was.

Point-in-time is carried by the rows, not by the store: `filed_date` orders
restatements of one fiscal period, and shares are an as-of series keyed by
`effective_date`, with their own nullable `filed_date` because effective is not
publish. Loaders should write only the dates on which shares change; the as-of
lookup gives the same answer either way, and the table stays small.

Two write modes. `upsert` (incremental loads) replaces exact key matches and
keeps everything else, so restatements accumulate; a dated row also supersedes
the undated rows of its fiscal period, since a filing date is more information,
not a conflicting fact. `replace` (a full re-pull of some securities) first
drops every stored row of those securities: the store cannot tell a corrected
`filed_date` from a restatement, and keeping the stale row would let book
equity enter before it was public.

Single writer: like `write_bars`, a write is read-modify-swap with no lock.
Run one loader at a time.

Vendor terms restrict redistribution (`SPEC.md` section 6): like the bars,
these files live under the git-ignored data directory, never in the repo.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Literal

import polars as pl

from recsignal.store.bars import (
    FUNDAMENTALS_SCHEMA,
    SHARES_SCHEMA,
    validate_fundamentals,
    validate_shares,
)

FUNDAMENTALS_FILE = "fundamentals.parquet"
SHARES_FILE = "shares.parquet"

_FUNDAMENTALS_KEY = ["security_id", "period_end", "filed_date"]
_SHARES_KEY = ["security_id", "effective_date"]

Validator = Callable[[pl.DataFrame], pl.DataFrame]
WriteMode = Literal["upsert", "replace"]


def _drop_superseded_undated(stored: pl.DataFrame, new: pl.DataFrame) -> pl.DataFrame:
    """Stored undated rows of a fiscal period the new frame dates."""
    period = ["security_id", "period_end"]
    dated = new.filter(pl.col("filed_date").is_not_null()).select(period).unique()
    return pl.concat(
        [
            stored.filter(pl.col("filed_date").is_not_null()),
            stored.filter(pl.col("filed_date").is_null()).join(
                dated, on=period, how="anti"
            ),
        ]
    )


def _upsert(  # noqa: PLR0913 -- one private helper shared by both tables
    frame: pl.DataFrame,
    path: Path,
    key: list[str],
    validate: Validator,
    *,
    mode: WriteMode,
    supersede: Callable[[pl.DataFrame, pl.DataFrame], pl.DataFrame] | None = None,
) -> None:
    """Replace rows sharing `key`, keep the rest, validate the result, swap in.

    The merged table is validated as a whole: two writes that are each valid
    can still combine into an ambiguous one (a dated and an undated row for the
    same fiscal period). A null `filed_date` is a key value, so it must match
    itself -- without `nulls_equal` a re-pull would duplicate undated rows.
    """
    new = validate(frame)
    if path.exists():
        kept = pl.read_parquet(path)
        if mode == "replace":
            ids = new.select("security_id").unique()
            kept = kept.join(ids, on="security_id", how="anti")
        kept = kept.join(new, on=key, how="anti", nulls_equal=True)
        if supersede is not None:
            kept = supersede(kept, new)
        new = pl.concat([kept, new])
    merged = validate(new).sort(key, nulls_last=False)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".parquet.tmp")
    merged.write_parquet(tmp)
    os.replace(tmp, path)


def _load(path: Path, schema: dict[str, pl.DataType], key: list[str]) -> pl.DataFrame:
    if not path.exists():
        return pl.DataFrame(schema=schema)
    return pl.read_parquet(path).sort(key, nulls_last=False)


def write_fundamentals(
    frame: pl.DataFrame, root: Path, *, mode: WriteMode = "upsert"
) -> None:
    """Write book equity rows keyed on `(security_id, period_end, filed_date)`."""
    _upsert(
        frame,
        root / FUNDAMENTALS_FILE,
        _FUNDAMENTALS_KEY,
        validate_fundamentals,
        mode=mode,
        supersede=_drop_superseded_undated,
    )


def write_shares(
    frame: pl.DataFrame, root: Path, *, mode: WriteMode = "upsert"
) -> None:
    """Write shares outstanding keyed on `(security_id, effective_date)`."""
    _upsert(frame, root / SHARES_FILE, _SHARES_KEY, validate_shares, mode=mode)


def load_fundamentals(root: Path) -> pl.DataFrame:
    """Every stored fundamentals row; empty and typed if none are stored."""
    return _load(root / FUNDAMENTALS_FILE, FUNDAMENTALS_SCHEMA, _FUNDAMENTALS_KEY)


def load_shares(root: Path) -> pl.DataFrame:
    """Every stored shares row; empty and typed if none are stored."""
    return _load(root / SHARES_FILE, SHARES_SCHEMA, _SHARES_KEY)
