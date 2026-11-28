# 0001. Adopt the standard quality gates

- Status: accepted
- Date: 2026-11-28

## Context
recsignal predates the machine's project template, so its gates were run by hand: ruff, mypy
strict on `src/recsignal/` and pytest, with no hooks, no CI, no coverage floor and no secret
scan. `proj harden` adds the template's hooks, CI and tasks but never overwrites an existing
`pyproject.toml`, so the template's stricter lint, type and coverage settings had to be merged in
by hand.

Most of the package is still `NotImplementedError` stubs for unbuilt milestones (`SPEC.md` §10).
A coverage floor over stubs would either fail forever or push people into writing tests that
only assert a stub raises.

## Decision
- `mise run check` (lint, format check, mypy strict, pytest with coverage) is the definition of
  done. lefthook runs it on pre-push, plus gitleaks, format and lint on pre-commit and a
  Conventional Commits check on commit-msg. CI runs `mise run ci` on pull requests and on `main`.
- **ruff**: the template's rule set is added to the existing one (`A` and `TID` stay; line length
  stays 88 to avoid reformatting reviewed code). Tests ignore `S101`, `PLR2004`, `ARG001`.
- **mypy strict** now covers `tests/` as well as `src/recsignal/`.
- **Coverage**: 85% branch-coverage floor, with `raise NotImplementedError` excluded. A milestone
  that replaces a stub therefore brings its tests with it, and stubs are not counted as untested
  code. `tests/test_skeleton.py` imports every module so that stubs' imports and signatures are
  still checked.
- **pytest**: `--strict-markers`, `--strict-config`, `xfail_strict`, warnings are errors.
- Suppressions carry a reason on the same line. The current ones are:
  - `simulate_fill`, too many arguments: the signature is fixed by `SPEC.md` §7.
  - `returns_panel`, too many arguments: everything below the event store takes its inputs
    explicitly (`CLAUDE.md`), and bundling them only to satisfy the count would hide that.
  - The DuckDB queries in `store/bars.py`, S608: only module constants and quote-escaped local file
    paths are interpolated; every value binds as a parameter.

## Consequences
- The Claude stop-hook blocks a session from finishing while the gate is red.
- `uv.lock` gains `pytest-cov` (pytest-dev, MIT, the standard coverage plugin).
- CI uses GitHub Actions minutes on a private repo. `mise run ci` takes about 5 s locally; a CI
  run is dominated by toolchain setup (estimate: a minute or two), well inside the free monthly
  allowance, but it is not zero; dependabot opens weekly grouped update PRs that also
  run CI.
- There is no `dev` task until the API exists (M5).
