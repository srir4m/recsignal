"""Market-data snapshot id -- the third leg of reproducibility, `SPEC.md` 5.4.

Market data is everything below the event store that a run reads besides its
events: the bar store, the fundamentals store, and the security master's rows
(delisting returns, ticker and exchange windows). The stores upsert in place and
the master is reloaded from a vendor, so `(config_hash, event_snapshot_id)` pins
a run's config and events but not the returns and characteristics it computed.
The registry records this id alongside the other two.

The id is SHA-256 over:

- each file the readers open -- `year=*/month=*/bars.parquet` under the bar
  root, `fundamentals.parquet` and `shares.parquet` under the fundamentals root
  -- as its store-relative path and the SHA-256 of its bytes. Nothing else under
  a root counts: a stray export or an interrupted write's `*.parquet.tmp` was
  never served;
- the master's rows as canonical JSON, sorted, without the surrogate row ids,
  so reloading the same rows with fresh ids is the same data.

It identifies bytes, not logical content: rewriting identical rows with a
different file layout also changes it, which errs on the side of calling two
snapshots different.

The id is read from disk, not from the reads a run makes. The stores are
single-writer (`store/fundamentals.py`), so no write should land during a run;
the run orchestrator (M4) must still compute the id before and after a run and
refuse to log the run if the two differ.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from pydantic import BaseModel

from recsignal.store.fundamentals import FUNDAMENTALS_FILE, SHARES_FILE
from recsignal.store.security_master import SecurityMaster

_CHUNK = 1 << 20
_SURROGATE_IDS = {"security_ticker_id", "security_exchange_id"}


def _file_digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(_CHUNK):
            h.update(chunk)
    return h.hexdigest()


def _served_files(bars_root: Path, fundamentals_root: Path) -> list[tuple[str, Path]]:
    """`(label, path)` for exactly the files the store readers open."""
    bars = sorted(bars_root.glob("year=*/month=*/bars.parquet"))
    funds = [fundamentals_root / FUNDAMENTALS_FILE, fundamentals_root / SHARES_FILE]
    return [("bars", p) for p in bars if p.is_file()] + [
        ("fundamentals", p) for p in funds if p.is_file()
    ]


def _canonical(rows: tuple[BaseModel, ...]) -> list[str]:
    return sorted(
        json.dumps(r.model_dump(mode="json", exclude=_SURROGATE_IDS), sort_keys=True)
        for r in rows
    )


def market_snapshot_id(
    bars_root: Path, fundamentals_root: Path, master: SecurityMaster
) -> str:
    """Content id of all market data a run reads, for `experiment_run`.

    Stable across machines and checkout locations (paths are relative), and
    changed by any write that changes a served byte or a master row.
    """
    h = hashlib.sha256()
    roots = {"bars": bars_root, "fundamentals": fundamentals_root}
    for label, path in _served_files(bars_root, fundamentals_root):
        rel = path.relative_to(roots[label]).as_posix()
        h.update(f"{label}/{rel}\0{_file_digest(path)}\n".encode())
    for name, rows in zip(
        ("security", "security_ticker", "security_exchange"), master.rows(), strict=True
    ):
        for row in _canonical(rows):
            h.update(f"{name}\0{row}\n".encode())
    return h.hexdigest()
