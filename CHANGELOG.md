# Changelog

Versions follow semantic versioning. While the version starts with 0, any release may change results.
A change in behaviour always changes the results hash held in `tests/test_repo.py`, and is listed here.

## 0.2.0 (2027-01-01): version 2

Version 1 could run lives, twins and forks with agents written by hand. Version 2 adds six parts that make
the engine closer to how agents work, cheaper to run at scale, and able to learn from its own runs. The
referee, the dials and the decision interface are unchanged. The specification of every part, with its place
in the code, is the new `docs/SPEC.md`.

### Added

- **Sandbox** (`simengine/sandbox/`). One decision becomes a mock store (search, product pages, checkout
  sessions) or an inbox that the agent has to use through tools. A harness that opens only the first K
  products; an agent in which a model drives the tools (Claude through the official SDK's tool loop, others
  through OpenAI-style function calling, a free stand-in); the same session over local HTTP. Shaped after the
  published shopping protocols, not an implementation of them. Whole tool conversations are stored and
  replayed; the spend cap counts earlier runs and starts no model turn once it is reached. Agents:
  `sandbox:<agent>[@K]`, `sandbox-tools:<provider:model>`. Command: `sandbox`. Experiment B1.
- **Calibration** (`simengine/calibrate/`). Designed probes, a fit of the scripted agents to observed answers
  by indirect inference, the range of agents that fit, and an accuracy score (log loss) on probes held back.
  Agent: `calibrated:<file>`. Command: `calibrate`. Experiment K1.
- **Surrogate** (`simengine/surrogate/`, `simengine/infer/ppi.py`). A recorder, a small student model trained
  on a dear agent's answers, and the prediction-powered estimate that keeps the interval valid with a few dear
  runs. Agent: `surrogate:<file>`. Command: `surrogate`. Experiment S1.
- **Playbook search** (`simengine/evolve/`). A fence every playbook must pass, seeded edits or a language
  model as proposer, an archive with one best playbook per style, a score against the twins that charges for
  mutes and regretted purchases, and a final test on members the search never saw. Command: `evolve`.
  Experiment V1.
- **Rivals that act** (`simengine/engine.py`, `simengine/game.py`). A rival can hold a policy and then reaches
  out through the same gate as our brand, to members of its own club. Accounts per rival. Payoff tables,
  exact Nash equilibria with how firmly each holds, fictitious play, and an arms race of playbooks with a
  guard against noise. Experiments G1, G2.
- **Causal learning from the twins** (`simengine/infer/causal.py`). An honest effect tree (for whom a playbook
  works), a policy tree with a two-standard-error guard (which playbook for whom), and a test bed for what a
  brand's own holdout test can prove. Experiments M1, M2.
- Three experiment groups: learning, rivals, sandbox. 30 experiments in eight groups (was 22 in five).
- `docs/SPEC.md`: the specification of the engine as built, with a code map. `docs/DESIGN.md` gains a section
  per addition. `docs/BUILD-STATUS.md` lists what of each addition is not built.
- 186 tests (was 79).

### Fixed

- **A price equivalent could be reported when it did not exist** (present in 0.1.0). A price equivalent is a
  lever's effect divided by the price's effect. When the price made no difference to the picks in the rows
  at hand, the division produced a huge number with an interval wide enough to contain anything, and a
  "planted value recovered" check could pass on it without meaning. The ratio is now refused when the price
  effect cannot be told from zero (`_ratio_ci` in `simengine/infer/logit.py`); the row reads "not
  measurable", and with scripted agents its check fails. Found by running the one-decision experiments
  through the sandbox with one product opened. With scripted agents handed the whole table the
  price always mattered, so no table of 0.1.0 changed: the 22 experiments of 0.1.0 print the same tables,
  number for number, at 600 households.
- **One experiment that could not be computed stopped the whole run.** It is now marked as not computable,
  fails its own check, and the run continues (`run_experiments` in `simengine/runner.py`).
- A spend cap for the model that proposes playbooks is refused when that model has no known price, as on the
  decision path. A cap without a price would never have stopped anything.

### Changed

- `RunSpec` has a new field `rivals` and `Result` a new field `rivals`. With no rival policy the engine is
  exactly as in 0.1.0: the results hash of the fixed run in `tests/test_repo.py` did not move.
- A rival now has a club of its own (`Rival.club_ppm`). Its membership draw has its own key, so no earlier
  draw moved.
- The gatekeeper's view gains `others_30d` (messages from other brands in 30 days), only when rivals act.
  The scripted personas count it towards muting at a weight (`Persona.crowd_ppm`). Both are assumptions.
- The one-decision situation builders moved from `simengine/experiments/harness.py` to
  `simengine/situations.py`. The old module still exports them.
- No prompt file of the decision path changed, so the prompt version is the same and answer stores of 0.1.0
  still replay. The sandbox's instructions are a new file, `simengine/prompts/sandbox.txt`; tool
  conversations are stored under their own keys.

### Found and fixed while building this version

- The first calibration reported ranges that were too narrow: a "95% range" held a hidden weight about 8
  times in 10. Cause: the width used slopes left over from a few search steps, and the cloud had 40 points.
  The slopes are now measured at the solution and the cloud has 400 points. Over 20 hidden agents the range
  holds the truth 93% to 96% of the time, and a test keeps it there.
- K1 sized its probes from `--n`. With about 150 probes the fit was not reliably better than the unfitted
  default (17 of 20 hidden agents), so the check failed on some seeds. K1 now always uses 400 probes.
- An arms race without a guard moved on the luck of a small search. A side now moves only when the gain on
  its training members is at least two standard errors.
- A policy tree without a guard carved noise and lost to "one playbook for all" on unseen members. It now
  switches a group only on a paired gain of at least two standard errors.

### Not verified

- No part of this version has called a live model: the tool conversations, the model as proposer, a fit to a
  real agent's answers and a student of a real model are checked against fakes and against scripted agents.
- Every number printed by this version comes from scripted agents with planted effects.

## 0.1.0 (2027-01-01)

First version: the engine end to end with scripted agents.

- Referee with 24 dials, labels per position, 4 worlds of today and 9 future worlds.
- Invented world: households, a brand with a club, rivals, a sponsor, 6 product categories.
- A member's life over time with five doors, gatekeeping, talk, pick, owner approval and returns.
- Marketing layer: brand state, proof, payload per agent, paid slot, saved default, member price, sponsor
  credit, menus, option terms and firm quotes.
- Seller policies and playbook files.
- Twins, and forks from any day.
- Model path with an answer store, replay, a spend cap, and clients for Claude and for OpenAI-style services.
  Not yet run against a live service.
- Inference: paired differences, price equivalents, clusters, a linear SVM, readable rules.
- 22 experiments, a single-page HTML report, a command line.
- 79 tests. The reference page is generated from the code, and a fixed run holds a known results hash.
