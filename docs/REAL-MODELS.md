# Running with real models

Status: the clients below are tested against a fake SDK and a local HTTP server. **They have not been run
against a live service.** The first real run is therefore a test of the connection too. Do step 1 first.

## The agent argument

| `--agent` | Who answers | Needs |
|---|---|---|
| `scripted` (default) | Scripted personas with planted effects | Nothing |
| `stand-in` | The same personas behind the whole model path: prompt, JSON, parsing, store | Nothing |
| `openrouter:<model>` | Any model on OpenRouter | `OPENROUTER_API_KEY` |
| `openai:<model>` | OpenAI | `OPENAI_API_KEY` |
| `xai:<model>` | xAI | `XAI_API_KEY` |
| `anthropic:<model>` | Claude through the official SDK | `pip install anthropic`, then `ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart` |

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

## What a real-model result may be called

A result with a real model is **Lab** evidence about that model, in an invented market. It is a lead. It
becomes a claim about agents only after the same rule is tested in the real agents, in their own apps.
