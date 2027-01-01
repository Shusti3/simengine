# Rules for this repository

For every person and every coding agent. Read this before you change anything.

## What this repository is

A simulation and inference engine for proactive commerce and marketing between brands and buyers' AI shopping
agents. `README.md` has the layout. `docs/SPEC.md` says exactly what is built and where each part is in the
code. `docs/DESIGN.md` says why it is built this way. `docs/BUILD-STATUS.md` says what is built and what is not.

## The commands

| Command | Use it |
|---|---|
| `python -m unittest discover -s tests -t .` | Every test, about three minutes |
| `python -m simengine run all --n 150 --strict --quiet --out out` | Every experiment with its checks, small |
| `python -m simengine docs` | After a change to dials, worlds, playbooks or experiments: rewrites `docs/REFERENCE.md` |

## Rules that never bend

1. **Money is an integer.** Amounts are whole minor units, rates are basis points or parts per million. No
   floats in `simengine/kernel/`, `simengine/money.py` or `simengine/engine.py`. A test reads the source.
2. **No clock and no randomness in the engine.** Every random value is a draw from `simengine/rng.py`, keyed by
   the seed and by the event. A draw of the world must never depend on what the seller does, or twins break.
3. **No personal data.** Every household, brand and price is invented. Never add a real person's or a real
   club member's data, not in a fixture and not in a test.
4. **No secrets.** No key, token or password in the repository, an issue, a pull request or a log.
5. **The core has no dependencies.** The standard library only. A provider's SDK is an optional extra.
6. **The agent sees what a person would see.** A prompt never holds the owner's hidden truth or the seller's
   cost or floor. C1 checks it.
7. **Every result carries its world label and its evidence level.** A scripted or stand-in result is a check
   of the engine and is never written as a finding. A future-world result is "if, then", never a forecast.
8. **Nothing is cut silently.** A planned part that is not built, or is removed, is listed in
   `docs/BUILD-STATUS.md` in the same pull request.
9. **When a check fails, the brand's list price stands.**

## How a change flows

- Work on a branch and open a pull request. CI runs the tests and a small run of every experiment.
- Tests come with the change.
- A change in behaviour changes the results hash in `tests/test_repo.py`. Update the hash in the same pull
  request, say why in the pull request, and add a line to `CHANGELOG.md`.
- A change to a prompt file changes the prompt version and so every key in an answer store. Old stores then
  replay nothing. Say so in the changelog.
- A new dial needs: its entry in `simengine/kernel/dials.py` with a label per position, a value in every world
  file where today's platforms differ, the code that reads it, an experiment or a check that moves it, and
  `python -m simengine docs`.
- A new experiment states its question in plain words, returns at least one table, and carries checks.
- A new kind of agent is a backend (`decide(list of Decision) -> list of Move`). It comes with a test that it
  changes nothing when it adds nothing: the stand-in, the sandbox with every product opened and a rival with a
  silent policy each reproduce the plain run exactly.
- A playbook from any source (a file, a search, a language model) goes through `validate` in
  `simengine/evolve/genome.py` before it runs. Do not loosen the fence to make a search score higher.
- A part that is added, moved or renamed updates its "Where" table in `docs/SPEC.md` in the same pull request.
- Write in English, in plain words, in code, comments, commits and documents.
