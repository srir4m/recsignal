"""Configuration loading -- `SPEC.md` section 9.

Pydantic Settings plus the YAML in `config/`, producing a content-addressed
config object per run. `config_hash` is one leg of the reproducibility claim in
section 5.4; `event_snapshot_id` and `market_snapshot_id` are the others.

`SourceConfig.effective_rule` is required, not optional: `SPEC.md` section 5.2
makes a source with no rule a startup failure.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Any, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

CohortGrain = Literal["day", "week", "month", "quarter"]
EffectiveRule = Literal[
    "next_market_open_at_or_after_publish",
    "publish",
    "filing_acceptance_timestamp",
    "filing_date",
    "disclosure_date",
    "mirrors_target_source",
]
SpreadSource = Literal["corwin_schultz", "minute_bar_proxy", "quotes"]


class _Strict(BaseModel):
    """Config models refuse unknown keys: a typo must fail, not leave the
    intended setting at its default."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class SourceConfig(_Strict):
    """One entry from `config/sources.yaml`, after `defaults` are merged in.

    `source_id` is the entry's key in the file. `effective_rule` has no
    default: a source without one is a startup failure (`SPEC.md` 5.2).
    """

    source_id: str
    name: str
    tier: str
    vendor: str | None = None
    cadence: str
    effective_rule: EffectiveRule
    cohort: CohortGrain
    min_cohort_events: int = Field(ge=1)
    is_pick_source: bool = True
    mirrors: tuple[str, ...] = ()


class SourcesFile(_Strict):
    """`config/sources.yaml` as written, before defaults are merged.

    Strict at every level: an unknown top-level section fails, an entry must be
    a mapping, and an entry may not set `source_id` -- its key in the file is
    its id, and a second spelling of it would be silently overwritten.
    """

    version: int
    defaults: dict[str, Any] = Field(default_factory=dict)
    sources: dict[str, dict[str, Any]]

    @model_validator(mode="after")
    def _no_explicit_ids(self) -> Self:
        named = [key for key, entry in self.sources.items() if "source_id" in entry]
        if named:
            msg = f"sources set source_id explicitly (the key is the id): {named}"
            raise ValueError(msg)
        return self


class PartitionBoundaries(_Strict):
    """Exclusive upper ends of `train` and `validation`; holdout is the rest."""

    train_end: date
    validation_end: date

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.train_end >= self.validation_end:
            msg = "train_end must be before validation_end"
            raise ValueError(msg)
        return self


class HoldoutConfig(_Strict):
    """How a holdout query is made deliberate and logged (`SPEC.md` 5.3)."""

    requires_flag: Literal["--use-holdout"]
    records_in_registry: Literal["used_holdout"]


class PurgeConfig(_Strict):
    """Boundary purge -- `SPEC.md` 13.7.

    One fixed window per event, the same for every cell: the event is in its
    partition's sample only if `pre_event_trading_days` before entry through
    `post_event_trading_days` after, extended by the largest swept latency,
    lies inside its partition. Fixed rather than per horizon, so every point
    on a decay curve comes from the same events.
    """

    rule: Literal["fixed_window_within_partition"]
    pre_event_trading_days: int = Field(ge=0)
    post_event_trading_days: int = Field(ge=1)


class PartitionConfig(_Strict):
    """The committed partition rule -- `SPEC.md` section 5.3, INVARIANT."""

    version: int
    timestamp_column: Literal["effective_ts_utc"]
    boundaries: PartitionBoundaries
    purge: PurgeConfig
    holdout: HoldoutConfig


class SpreadConfig(_Strict):
    """Spread estimation choice -- `SPEC.md` sections 7 and 13.6."""

    source: SpreadSource
    sensitivity_sources: tuple[SpreadSource, ...]


class ImpactConfig(_Strict):
    """Square-root participation law parameters -- `SPEC.md` sections 7, 13.2."""

    k: float
    k_sensitivity_range: tuple[float, float]


class BorrowConfig(_Strict):
    """Borrow modelling -- unavailability is a rejection, not a price."""

    reject_when_unavailable: bool


class FinancingConfig(_Strict):
    """Financing -- identically zero in the first pass, `SPEC.md` section 3.4."""

    leverage: float
    enabled: bool


class DelistingConfig(_Strict):
    """Shumway substitutes -- `SPEC.md` section 5.2.1."""

    nyse_amex: float
    nasdaq: float


class ControlGateConfig(_Strict):
    """TOST equivalence bound for the M3 control gate -- `SPEC.md` section 10."""

    tost_bound_bps: float
    tost_confidence: float


class CostConfig(_Strict):
    """`config/costs.yaml` in full."""

    version: int
    spread: SpreadConfig
    impact: ImpactConfig
    borrow: BorrowConfig
    financing: FinancingConfig
    delisting: DelistingConfig
    controls: ControlGateConfig


class Config(BaseSettings):
    """The whole run configuration, content-addressed via `config_hash`.

    Frozen, but not `hash()`-able (`sources` is a dict): identify a config by
    `config_hash`, never by object identity or `hash()`.
    """

    model_config = SettingsConfigDict(extra="forbid", frozen=True)

    sources_version: int

    sources: dict[str, SourceConfig]
    partitions: PartitionConfig
    costs: CostConfig


def load_config(config_dir: Path) -> Config:
    """Load and validate `sources.yaml`, `partitions.yaml`, and `costs.yaml`.

    Each source is its `defaults` merged under its own keys, with its key in
    the file as `source_id`. Raises `pydantic.ValidationError` on a source that
    declares no `effective_rule` (`SPEC.md` section 5.2), on an unknown key, or
    on unordered partition boundaries.
    """

    def read(name: str) -> dict[str, Any]:
        data: dict[str, Any] = yaml.safe_load((config_dir / name).read_text())
        return data

    sources = SourcesFile.model_validate(read("sources.yaml"))
    return Config(
        sources_version=sources.version,
        sources={
            key: SourceConfig.model_validate(
                {**sources.defaults, **entry, "source_id": key}
            )
            for key, entry in sources.sources.items()
        },
        partitions=PartitionConfig.model_validate(read("partitions.yaml")),
        costs=CostConfig.model_validate(read("costs.yaml")),
    )


def config_hash(config: Config) -> str:
    """Stable content hash over the resolved configuration.

    Written to `experiment_run.config_hash`; one leg of the reproducibility
    triple in `SPEC.md` section 5.4. SHA-256 over canonical JSON (sorted keys, no
    whitespace) of the validated config, so comments and key order in the YAML
    do not change it and every resolved value does.
    """
    canonical = json.dumps(
        config.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode()).hexdigest()
