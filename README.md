# simengine

A simulation and inference engine for **proactive commerce and marketing between brands and buyers' AI
shopping agents**.

Today an agent pulls: it asks stores for a product and picks. This engine asks what happens when the **seller
starts**. A brand that already holds a club member can send an offer, a reminder or a request to be remembered.
Which message, through which door, on which day, to which member, and when is silence better? And which rule
of the market would have to change for that to work?

## Read this before any number

> Every number this repository produces today comes from **scripted agents with planted effects**. Such a
> number says one thing only: the engine finds again what was put in. It is **not a finding** about real
> shopping agents or about any market.
>
> The path for real language models is built and tested against a stand-in and against fake services. It has
> **not yet been run against a live model**. Until it has, and until a result is confirmed on real agents,
> nothing here may be quoted as evidence.

Every result carries two marks, and the report prints both:

| Mark | Values | What it tells you |
|---|---|---|
| World label | exists today, protocol draft, does not exist | Whether the rules the result used can run on a live platform. A result takes the weakest label among the dials it used |
| Evidence level | Lab (scripted), Stand-in, Lab (model name) | Who answered the decisions. Scripted and stand-in answers are checks of the engine, not findings |

## The idea in five lines

1. **The unit is a relationship over time**, not one conversation: an invented household, its agent and the
   brands around it, for 180 simulated days. Needs arise, prices move, messages arrive.
2. **A referee in plain code** holds the rules, the clock and the ledger. It has no model inside. Money is whole
   minor units. The same inputs give the same ledger on every machine.
3. **The rules are a vector of 24 dials**: which doors a seller may use, what each side knows, what the agent may
   do alone, what attention costs, what an offer may carry. A world file fixes all of them. A world of today
   is one platform as it works now. A future world is a world of today with one dial moved.
4. **Every member has a twin** who lives the same life with a silent seller. The difference in profit is what
   the seller's policy added. A **fork** replays a life from day k with one thing changed.
5. **The agent is replaceable.** A scripted persona, a stand-in and a real model answer the same decisions
   through the same path, so anything measured for one can be measured for the other.

## Quick start

Python 3.10 or newer. Nothing to install: the core uses the standard library only.

```bash
python -m simengine list                          # experiments, worlds, playbooks
python -m simengine world future_mandate          # one world: every dial, its position, its label
python -m simengine life --hid 3                  # one member's life next to its twin, day by day
python -m simengine run all --n 600 --out out     # all 22 experiments, about 2 minutes
open out/report.html                              # the report: one page, works offline
python -m unittest discover -s tests -t .         # the tests, about 1 minute
```

`run` writes `results.json` (every table, check and chart as data) and `report.html` (the same, readable).
The last line it prints is a **results hash**: two runs with the same inputs print the same hash.

## Commands

| Command | What it does |
|---|---|
| `list` | Experiments, worlds and playbooks |
| `world <name>` | A world's dials. Move a dial on the fly: `today_gemini+agent_may=within_mandate` |
| `run [keys] --n N --agent A --out DIR` | Runs experiments. A key prefix is enough (`E1`, `P`, `all`). `--strict` fails when a check fails |
| `report results.json` | Rebuilds the report from saved results |
| `estimate [keys] --model M` | Counts decisions and estimates the cost on a model, without calling it |
| `life --hid H --world W --playbook P` | One member next to its twin |
| `check-model provider:model` | Sends one decision to a real model, to test the connection |
| `docs` | Rewrites `docs/REFERENCE.md` from the code |

## What is inside

| Part | Folder | In short |
|---|---|---|
| Referee | `simengine/kernel/` | Dials, worlds, the offer object, checks on every binding move, the ledger |
| Invented world | `simengine/world/` | Households, a brand with a club, rival stores, a sponsor, prices that move |
| Actors | `simengine/actors/` | Scripted agent personas (planted effects) and seller policies, including playbook files |
| Run loop | `simengine/engine.py`, `driver.py` | A member's life day by day; twins and forks; thousands of lives in rounds |
| Model path | `simengine/llm/` | Prompts, parsing with one repair, a store of answers, spend cap, clients |
| Inference | `simengine/infer/` | Paired differences, price equivalents, clusters, a linear SVM, readable rules |
| Experiments | `simengine/experiments/` | 22 experiments in five groups, each with its own checks |
| Report | `simengine/report/` | A single HTML page with tables and charts, light and dark |

## Documents

- [docs/DESIGN.md](docs/DESIGN.md): how the engine works: the world, the loop, twins and forks, the model path,
  the inference layer.
- [docs/REFERENCE.md](docs/REFERENCE.md): every dial, world, playbook and experiment. Generated from the code.
- [docs/EXPERIMENTS.md](docs/EXPERIMENTS.md): how to read each group of experiments and each column.
- [docs/REAL-MODELS.md](docs/REAL-MODELS.md): running with real models: keys, the spend cap, cost, the first run.
- [docs/BUILD-STATUS.md](docs/BUILD-STATUS.md): what is built, what is partly built and what is not.
- [CHANGELOG.md](CHANGELOG.md): versions.
- [CLAUDE.md](CLAUDE.md): the rules for anyone, person or agent, who changes this repository.

## Rules that do not bend

- Money is a whole number of minor units. Rates are basis points or parts per million. No floats in the
  referee, the money code or the run loop. A test reads the source and fails on one.
- The referee reads no clock and no randomness. Every random value is a draw from a seeded hash.
- No personal data. Every household and every brand is invented.
- When a check fails, the brand's own list price stands.
- An agent is shown the same facts a person would be shown. No hidden text.
- A simulation result is a lead, never a fact about the market. It becomes a claim only after real models, and
  then real agents, confirm it.
