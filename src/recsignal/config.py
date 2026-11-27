"""Configuration loading -- `SPEC.md` section 9.

Pydantic Settings plus the YAML in `config/`, producing a hashable config object
per run. `config_hash` is one half of the reproducibility claim in section 5.4;
`event_snapshot_id` is the other.

`SourceConfig.effective_rule` is required, not optional: `SPEC.md` section 5.2
makes a source with no rule a startup failure.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel
from pydantic_settings import BaseSettings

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


class SourceConfig(BaseModel):
    """One entry from `config/sources.yaml`."""

    source_id: str
    name: str
    tier: str
    cadence: str
    effective_rule: EffectiveRule
    cohort: CohortGrain
    min_cohort_events: int
    is_pick_source: bool
    mirrors: tuple[str, ...]


class PartitionConfig(BaseModel):
    """The committed partition rule -- `SPEC.md` section 5.3, INVARIANT."""

    timestamp_column: Literal["effective_ts_utc"]
    train_end: date
    validation_end: date
    purge_gap_trading_days: int


class SpreadConfig(BaseModel):
    """Spread estimation choice -- `SPEC.md` sections 7 and 13.6."""

    source: SpreadSource
    sensitivity_sources: tuple[SpreadSource, ...]


class ImpactConfig(BaseModel):
    """Square-root participation law parameters -- `SPEC.md` sections 7, 13.2."""

    k: float
    k_sensitivity_range: tuple[float, float]


class BorrowConfig(BaseModel):
    """Borrow modelling -- unavailability is a rejection, not a price."""

    reject_when_unavailable: bool


class FinancingConfig(BaseModel):
    """Financing -- identically zero in the first pass, `SPEC.md` section 3.4."""

    leverage: float
    enabled: bool


class DelistingConfig(BaseModel):
    """Shumway substitutes -- `SPEC.md` section 5.2.1."""

    nyse_amex: float
    nasdaq: float


class ControlGateConfig(BaseModel):
    """TOST equivalence bound for the M3 control gate -- `SPEC.md` section 10."""

    tost_bound_bps: float
    tost_confidence: float


class CostConfig(BaseModel):
    """`config/costs.yaml` in full."""

    spread: SpreadConfig
    impact: ImpactConfig
    borrow: BorrowConfig
    financing: FinancingConfig
    delisting: DelistingConfig
    controls: ControlGateConfig


class Config(BaseSettings):
    """The whole run configuration, hashable via `config_hash`."""

    sources: dict[str, SourceConfig]
    partitions: PartitionConfig
    costs: CostConfig


def load_config(config_dir: Path) -> Config:
    """Load and validate `sources.yaml`, `partitions.yaml`, and `costs.yaml`.

    Raises on a source that declares no `effective_rule` (`SPEC.md` section 5.2).
    """
    raise NotImplementedError


def config_hash(config: Config) -> str:
    """Stable content hash over the resolved configuration.

    Written to `experiment_run.config_hash`; half of the reproducibility pair in
    `SPEC.md` section 5.4.
    """
    raise NotImplementedError
