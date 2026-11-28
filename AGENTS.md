# recsignal

Rules for every contributor, human or agent (Claude Code, Codex, Gemini). They are enforced by
git hooks, CI and a Claude Code stop-hook, so following them is the fast path.

## Definition of done
A change is done when **all** of these hold:
1. `mise run check` passes locally (format, lint, types, tests + coverage floor).
2. Behaviour changes ship with tests. Bug fixes start with a failing test that reproduces the bug.
3. Public functions, endpoints and config have types and a one-line docstring/comment saying *why*.
4. Anything a newcomer would ask "why is it like this?" about has an ADR in `docs/adr/`.
5. The commit message follows Conventional Commits (`feat: …`, `fix(api): …`).

## Never
- Never bypass the gates: no `--no-verify`, no `# type: ignore` / `eslint-disable` / `noqa`
  without a comment explaining the exact reason, never lower a coverage threshold or turn off a
  rule to get green. If a rule is wrong, write an ADR proposing the change.
- Never commit secrets. Config comes from the environment; document keys in `.env.example`.
- Never add a dependency without saying why in the PR (size, maintenance, licence, alternative).
- Never push to `main` directly; open a PR, let CI pass.

## How to work here
- **Map first, then read.** If `graphify-out/GRAPH_REPORT.md` exists, read it and use
  `graphify query "<question>"`, `graphify path "A" "B"`, `graphify explain "X"` before grepping.
  Refresh with `proj graph` (a post-commit hook also keeps it current).
- **Small steps.** One concern per commit, one feature per PR. Prefer boring, well-known patterns.
- **Plan before large changes.** For anything touching >3 files or a public interface, write the
  plan (or an ADR draft) first and get it agreed.

## Commands
| Task | Command |
|---|---|
| install deps | `mise run install` |
| auto-format | `mise run fmt` |
| everything CI runs | `mise run check` |

There is no runnable app yet: the API is a stub until M5 (`SPEC.md` §10), so there is
no `dev` task. Project rules (hard rules, layer boundaries, milestone gate) are in `CLAUDE.md`.

## Python stack
- Layout: `src/recsignal/` (importable package, layered per `SPEC.md` §4/§8) and `tests/`.
  FastAPI app factory in `api/main.py` (M5).
- Dependencies: `uv add <pkg>` / `uv add --dev <pkg>`; commit `uv.lock`. Never `pip install`.
- Types: `mypy --strict` on src *and* tests. No `Any` leaking out of module boundaries.
- Tests: pytest, Arrange/Act/Assert, one behaviour per test, no network in unit tests.
  Coverage floor is 85% branch coverage; `NotImplementedError` stubs are excluded, so a
  milestone that replaces a stub brings its tests with it. Simulator: hypothesis property tests.
- Config only via `recsignal.config.Config`, validated from `config/*.yaml`; secrets from the
  environment through it. No `os.environ[...]` elsewhere.
- Errors: raise specific exceptions; never bare `except:`; log, don't print.
