"""Market-data snapshot id -- the third leg of reproducibility, `SPEC.md` 5.4.

The bar and fundamentals stores upsert in place: a restated bar or a vendor
correction replaces the stored row. `(config_hash, event_snapshot_id)` pins the
config and the events a run saw, but not the market data it computed returns
and characteristics from, so a run re-done after a re-pull could silently
differ. The registry records this id alongside the other two.

The id is SHA-256 over every stored Parquet file's path, relative to its store
root and labelled by store, and the SHA-256 of its bytes. It identifies bytes,
not logical content: rewriting identical rows with a different file layout also
changes it, which errs on the side of calling two snapshots different. Temp
files from an interrupted write (`*.parquet.tmp`) are never served and are
ignored. Hashing reads every file once; at the dataset sizes `SPEC.md` 9
assumes, that is seconds.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

_CHUNK = 1 << 20


def _file_digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(_CHUNK):
            h.update(chunk)
    return h.hexdigest()


def market_snapshot_id(bars_root: Path, fundamentals_root: Path) -> str:
    """Content id of both market-data stores, for `experiment_run`.

    Stable across machines and checkout locations (paths are relative), and
    changed by any write that changes a stored byte in either store.
    """
    h = hashlib.sha256()
    for label, root in (("bars", bars_root), ("fundamentals", fundamentals_root)):
        files = sorted(root.rglob("*.parquet")) if root.exists() else []
        for path in files:
            rel = path.relative_to(root).as_posix()
            h.update(f"{label}/{rel}\0{_file_digest(path)}\n".encode())
    return h.hexdigest()
