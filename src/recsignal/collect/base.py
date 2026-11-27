"""Collector ABC -- `SPEC.md` sections 4.1 and 8.

A collector fetches bytes and writes them to the immutable, content-hashed raw
archive (Cloudflare R2). It does not decode, validate, reshape, or interpret the
payload; that is the parser's job and it happens on a re-runnable schedule.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from datetime import datetime

from recsignal.config import SourceConfig


class ArchiveObject:
    """A single fetched payload as it lands in the raw archive.

    `raw_hash` is the content hash of `payload` and is what
    `recommendation_event.raw_hash` refers to: "which archived bytes did this
    come from" (`SPEC.md` section 5.1).
    """

    uri: str
    raw_hash: str
    payload: bytes
    ingest_ts_utc: datetime


class Collector(ABC):
    """Fetches raw bytes for one source and writes them to the archive."""

    source_id: str
    config: SourceConfig

    @abstractmethod
    def fetch(self, since: datetime, until: datetime) -> Iterator[bytes]:
        """Yield raw payloads covering `[since, until)`. No parsing."""

    @abstractmethod
    def write(self, payload: bytes, ingest_ts_utc: datetime) -> ArchiveObject:
        """Content-hash `payload` and write it to the archive. Idempotent."""

    def run(self, since: datetime, until: datetime) -> Iterator[ArchiveObject]:
        """Fetch and archive a window, recording `ingest_ts_utc` per object."""
        raise NotImplementedError
