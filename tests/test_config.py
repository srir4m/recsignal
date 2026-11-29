"""Configuration loading -- `SPEC.md` 5.2, 5.3, 5.4, 9.

The models must describe the committed YAML exactly: a model that drifts from
its file fails the first real run, which is how `costs.yaml` and
`partitions.yaml` both drifted before these tests existed.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from recsignal.config import config_hash, load_config

CONFIG = Path(__file__).resolve().parent.parent / "config"


def _copy(tmp_path: Path) -> Path:
    out = tmp_path / "config"
    shutil.copytree(CONFIG, out)
    return out


def _rewrite(path: Path, mutate: object) -> None:
    assert callable(mutate)
    data = yaml.safe_load(path.read_text())
    mutate(data)
    path.write_text(yaml.safe_dump(data))


def test_the_committed_config_loads() -> None:
    cfg = load_config(CONFIG)

    assert cfg.partitions.timestamp_column == "effective_ts_utc"
    assert cfg.partitions.purge.rule == "fixed_window_within_partition"
    assert cfg.partitions.purge.pre_event_trading_days == 5
    assert cfg.partitions.purge.post_event_trading_days == 130
    assert cfg.costs.delisting.nasdaq == pytest.approx(-0.55)
    assert set(cfg.sources) >= {"benzinga_ratings", "edgar_form4", "control_null"}


def test_sources_take_their_key_as_id_and_inherit_defaults() -> None:
    sources = load_config(CONFIG).sources

    ratings = sources["benzinga_ratings"]
    assert ratings.source_id == "benzinga_ratings"
    assert ratings.cohort == "day"  # overrides the monthly default
    assert ratings.min_cohort_events == 5  # inherited
    assert ratings.is_pick_source
    assert not sources["benzinga_earnings"].is_pick_source
    assert sources["control_random"].mirrors == (
        "benzinga_ratings",
        "edgar_form4",
        "quiver_congress",
    )


def test_a_source_without_an_effective_rule_is_a_startup_failure(
    tmp_path: Path,
) -> None:
    """`SPEC.md` 5.2: it must never silently default to something plausible."""
    cfg = _copy(tmp_path)
    _rewrite(
        cfg / "sources.yaml",
        lambda d: d["sources"]["edgar_form4"].pop("effective_rule"),
    )

    with pytest.raises(ValidationError, match="effective_rule"):
        load_config(cfg)


def test_an_unknown_key_is_refused(tmp_path: Path) -> None:
    """A typo must fail, not leave the intended setting at its default."""
    cfg = _copy(tmp_path)
    _rewrite(cfg / "partitions.yaml", lambda d: d.update(purge_gap_days=5))

    with pytest.raises(ValidationError, match="purge_gap_days"):
        load_config(cfg)


def test_partition_boundaries_must_be_ordered(tmp_path: Path) -> None:
    cfg = _copy(tmp_path)

    def swap(d: dict[str, dict[str, object]]) -> None:
        b = d["boundaries"]
        b["train_end"], b["validation_end"] = b["validation_end"], b["train_end"]

    _rewrite(cfg / "partitions.yaml", swap)

    with pytest.raises(ValidationError, match="train_end"):
        load_config(cfg)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d.update(control_null_overrides={"cohort": "day"}),
        lambda d: d["sources"]["edgar_form4"].update(source_id="form4"),
        lambda d: d["sources"].update(empty_source=None),
    ],
    ids=["unknown-top-level-key", "source-id-override", "empty-entry"],
)
def test_sources_file_is_strict_at_every_level(tmp_path: Path, mutate: object) -> None:
    cfg = _copy(tmp_path)
    _rewrite(cfg / "sources.yaml", mutate)

    with pytest.raises(ValidationError):
        load_config(cfg)


def test_sources_version_is_part_of_the_hash(tmp_path: Path) -> None:
    cfg = _copy(tmp_path)
    before = config_hash(load_config(cfg))
    _rewrite(cfg / "sources.yaml", lambda d: d.update(version=2))

    assert config_hash(load_config(cfg)) != before


def test_config_hash_is_stable_and_content_sensitive(tmp_path: Path) -> None:
    cfg = _copy(tmp_path)
    before = config_hash(load_config(cfg))

    assert config_hash(load_config(CONFIG)) == before
    _rewrite(cfg / "costs.yaml", lambda d: d["impact"].update(k=0.6))
    assert config_hash(load_config(cfg)) != before
