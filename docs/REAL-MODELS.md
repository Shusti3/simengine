# Running with real models

Status: the clients below are tested against a fake SDK and a local HTTP server. **They have not been run
against a live service.** That holds for the prompt path, for the tool conversations of the sandbox and for
the model that proposes playbooks. The first real run is therefore a test of the connection too. Do step 1
first.

## The agent argument

| `--agent` | Who answers | Needs |
|---|---|---|
| `scripted` (default) | Scripted personas with planted effects | Nothing |
| `stand-in` | The same personas behind the whole model path: prompt, JSON, parsing, store | Nothing |
| `openrouter:<model>` | Any model on OpenRouter | `OPENROUTER_API_KEY` |
| `openai:<model>` | OpenAI | `OPENAI_API_KEY` |
| `xai:<model>` | xAI | `XAI_API_KEY` |
| `anthropic:<model>` | Claude through the official SDK | `pip install anthropic`, then `ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart` |
| `calibrated:<file>` | Scripted agents drawn from a fit to observed answers (`calibrate fit`) | The fit file |
| `surrogate:<file>` | A trained student of recorded answers (`surrogate train`) | The student file |
| `sandbox:<agent>[@K]` | Any agent of this table behind the mock store and inbox. A harness opens the first K products (all when K is left out), then the agent decides on what was opened | What the inner agent needs |
| `sandbox-tools:<provider:model>` | The model drives the tools itself. `sandbox-tools:stand-in` is a free scripted tool user | As the provider; `--cap` |

Several models can be named at once, separated by commas. Members are then spread over them, so one run
compares models on the same lives.

## Keys

- A key never goes into this repository, a command kept in shell history, an issue or a pull request.
- On your own machine, set the provider's usual environment variable.
- In a managed cloud environment whose network proxy adds the key to outgoing requests, set nothing: the client
  sends a placeholder and the proxy replaces it.

## The spend cap

A real model needs `--cap` in dollars. The run stops before the request that would pass the cap and says so.
Every answer is stored with its tokens and cost, and the report prints the total.

A model with no listed price needs `--price-in` and `--price-out` (dollars per million tokens), so that the cap
can be enforced. When the provider returns the cost of a request, that figure is used.

## The first run, step by step

```bash
# 1. One decision, to test the connection. Costs a fraction of a cent.
python -m simengine check-model openrouter:<model> --cap 0.25 --price-in <p> --price-out <q>

# 2. What would it cost? Counts decisions with the scripted agent and multiplies.
python -m simengine estimate E1 E2 E4 --n 200 --model <model> --price-in <p> --price-out <q>

# 3. The three cheapest experiments, one decision each, with a store so nothing is paid twice.
python -m simengine run E1 E2 E4 --n 200 --agent openrouter:<model> \
    --store runs/answers.sqlite --cap 5 --price-in <p> --price-out <q> --out runs/first

# 4. Replay without calling anything. The results hash must equal the one of step 3.
python -m simengine run E1 E2 E4 --n 200 --agent openrouter:<model> \
    --store runs/answers.sqlite --offline --cap 5 --price-in <p> --price-out <q> --out runs/replay
```

`runs/` and `*.sqlite` are ignored by git.

## What the estimate does and does not count

`estimate` assumes about 800 input tokens and 150 output tokens per decision. Models that reason before they
answer bill that reasoning as output, so the real cost can be several times the estimate. The first run
measures it: the report prints tokens and dollars per experiment.

| Experiments at `--n 200` | Decisions | Order of cost on a small model |
|---|---|---|
| E1 | about 1,100 | tens of cents |
| E2 | about 700 | tens of cents |
| P1 (relationships, 6 arms with twins) | about 22,000 | a few dollars |

These are the engine's own estimates, not measured bills.

## Claude

- Thinking is left to the model and no sampling parameter is sent. Depth is set with `--effort` (default
  `medium`).
- `--batch` sends each round as a message batch: half the price, and a round may take up to an hour. A run that
  is interrupted picks up the same batch from the store.
- A refusal is counted and answered with the safe fallback move. The model that actually served the answer is
  recorded.

## Version 2 with real models

Every step below is built and is checked against fakes only. Costs are not measured.

### Calibrate the engine to a model, and score the fit

```bash
# Asks the model the probes (one decision each), fits the scripted agent on three quarters of them,
# and scores the fit on the quarter it held back. Writes the fit and the answered probes next to it.
# Use at least 540 probes, so that 400 go to the fit: with about 150 the fit is not reliably better
# than the unfitted default.
python -m simengine calibrate --agent openrouter:<model> --probes 540 --store runs/answers.sqlite \
    --cap 5 --price-in <p> --price-out <q> --out runs/fit.json

# Answers collected elsewhere, as JSON lines in the same shape: nothing is asked.
python -m simengine calibrate --probes-file runs/fit.json.probes.jsonl --out runs/fit.json

# Experiments over the range of agents that fit the answers. Free.
python -m simengine run P1 --agent calibrated:runs/fit.json --out runs/calibrated
```

The command prints each fitted weight with its range, and the accuracy score of the fitted agent next to
the unfitted default and "always the usual answer". A run with `calibrated:` is a rehearsal on a fitted
stand-in. It is not a measurement of the model.

### Train a cheap student and keep the estimate honest

```bash
# Records the model on whole lives (each member and its twin), trains the student on three quarters of
# the members and reports its agreement with the model on the rest.
python -m simengine surrogate --agent openrouter:<model> --n 150 --store runs/answers.sqlite \
    --cap 20 --price-in <p> --price-out <q> --out runs/student.json

# Many lives on the student. Free.
python -m simengine run P1 --agent surrogate:runs/student.json --n 5000 --out runs/student-run
```

A number from the student alone is not evidence. Experiment S1 shows the correction that makes it so: a few
lives run on both the model and the student (`ppi_mean` in `simengine/infer/ppi.py`).

### The sandbox

```bash
# Look at one decision as a store or an inbox, with the scripted agent's trace. Free.
python -m simengine sandbox --kind pick --hid 3

# The model decides, a harness looks: opens the first 2 products. One model call per decision.
python -m simengine run B1 E2 --n 100 --agent sandbox:openrouter:<model>@2 --store runs/answers.sqlite \
    --cap 5 --price-in <p> --price-out <q> --out runs/sandbox

# The model drives the tools itself. Several model turns per decision: start very small.
python -m simengine run E2 --n 40 --agent sandbox-tools:openrouter:<model> --store runs/answers.sqlite \
    --cap 5 --price-in <p> --price-out <q> --out runs/sandbox-tools
```

- A tool conversation is stored whole, under the model, its settings, the instructions, the situation behind
  the tools and the decision event. A replay sends nothing.
- With Claude, the tool loop follows the SDK's rules: the model's whole answer is sent back unchanged, a tool
  runs only when the answer stopped for tool use, and an answer that was cut off or refused runs nothing and
  is counted. The tool choice is left to the model.
- An agent that runs out of steps, or ends without a deciding call, gets the safe fallback move. The report
  prints how often.
- The spend cap on this path: the cost of a model turn is known only after it, so no new turn starts once
  the cap is reached, and the run stops. The cap counts everything the store holds for the model, earlier
  runs included. It can be passed by the turns already in flight (at most 8 conversations run at once). A
  conversation cut short by the cap or by a failed request is kept for its cost only and is asked again on
  the next run.
- `python -m simengine sandbox --serve` serves one session over local HTTP, for an outside agent stack.

### A model that writes playbooks

```bash
python -m simengine evolve --proposer openrouter:<model> --proposer-cap 3 --price-in <p> --price-out <q> \
    --generations 4 --children 6 --n 300 --out runs/found_playbook.json
```

The model only proposes: one request per generation. Every proposal goes through the same fence as a random
edit, and is scored by the engine with whatever `--agent` is set (scripted by default). `--proposer-cap` is
required, and a model with no listed price needs `--price-in` and `--price-out` for the cap to mean anything.
When the cap is reached the search goes on with seeded edits.

## What a real-model result may be called

A result with a real model is **Lab** evidence about that model, in an invented market. It is a lead. It
becomes a claim about agents only after the same rule is tested in the real agents, in their own apps.
