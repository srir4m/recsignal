"""Reproduce a known published result -- `SPEC.md` sections 8, 10 (M3).

The M3 acceptance test, and the project's trust gate. Two things must hold:

1. This reproduces a documented published result -- analyst upgrade/downgrade
   post-recommendation drift is the natural target -- landing inside that
   paper's published confidence interval and matching its qualitative shape.
2. The random and null control sources pass a TOST equivalence test against a
   bound of +/-10bp on CAR at each horizon at 90% confidence, with the bound
   read from `config/costs.yaml`. Failure-to-reject is not the test: at small
   `n` it passes trivially and would certify a broken pipeline.

If the controls show alpha, there is a bug, and everything downstream is noise.
"""

from __future__ import annotations

import argparse


def main(argv: list[str] | None = None) -> int:
    """Run the validation and return a process exit code."""
    raise NotImplementedError


def build_parser() -> argparse.ArgumentParser:
    """CLI surface.

    `--use-holdout` is the explicit flag required by `SPEC.md` section 5.3; any
    run that sets it records `used_holdout = true` in the registry.
    """
    raise NotImplementedError


if __name__ == "__main__":
    raise SystemExit(main())
