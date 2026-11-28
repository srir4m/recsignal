"""Fundamentals and shares store -- the vendor-neutral inputs to the panel.

Two small Parquet tables under one root, `fundamentals.parquet` and
`shares.parquet`, with the column contract `characteristics_panel` reads
(`store/bars.py`: `FUNDAMENTALS_SCHEMA`, `SHARES_SCHEMA`). A vendor loader --
CRSP/Compustat, or the EDGAR XBRL fallback -- maps its own columns onto these
and writes them here; nothing above this module knows which vendor it was.

Point-in-time is carried by the rows, not by the store: `filed_date` orders
restatements of one fiscal period, and shares are an as-of series keyed by
`effective_date`. Loaders should write only the dates on which shares change;
the as-of lookup gives the same answer either way, and the table stays small.

Vendor terms restrict redistribution (`SPEC.md` section 6): like the bars,
these files live under the git-ignored data directory, never in the repo.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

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


def _upsert(
    frame: pl.DataFrame, path: Path, key: list[str], validate: Validator
) -> None:
    """Replace rows sharing `key`, keep the rest, validate the result, swap in.

    The merged table is validated as a whole: two writes that are each valid
    can still combine into an ambiguous one (a dated and an undated row for the
    same fiscal period). A null `filed_date` is a key value, so it must match
    itself -- without `nulls_equal` a re-pull would duplicate undated rows.
    """
    new = validate(frame)
    if path.exists():
        kept = pl.read_parquet(path).join(new, on=key, how="anti", nulls_equal=True)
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


def write_fundamentals(frame: pl.DataFrame, root: Path) -> None:
    """Upsert book equity rows on `(security_id, period_end, filed_date)`."""
    _upsert(frame, root / FUNDAMENTALS_FILE, _FUNDAMENTALS_KEY, validate_fundamentals)


def write_shares(frame: pl.DataFrame, root: Path) -> None:
    """Upsert shares outstanding on `(security_id, effective_date)`."""
    _upsert(frame, root / SHARES_FILE, _SHARES_KEY, validate_shares)


def load_fundamentals(root: Path) -> pl.DataFrame:
    """Every stored fundamentals row; empty and typed if none are stored."""
    return _load(root / FUNDAMENTALS_FILE, FUNDAMENTALS_SCHEMA, _FUNDAMENTALS_KEY)


def load_shares(root: Path) -> pl.DataFrame:
    """Every stored shares row; empty and typed if none are stored."""
    return _load(root / SHARES_FILE, SHARES_SCHEMA, _SHARES_KEY)
