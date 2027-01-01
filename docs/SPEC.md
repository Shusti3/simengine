# Specification of the engine, as built

Version 0.2.0, 2027-01-01.

This page specifies what the code in this repository does today, part by part, and says for every part
**where it is in the code**. It is written from the code, not from a plan. Anything that was planned and is
not built, or is only partly built, is listed in [BUILD-STATUS.md](BUILD-STATUS.md) and is not described here
as if it existed.

How the pages divide the work:

| Page | What it answers |
|---|---|
| This page | What exactly is built, how each part works, where it is, how it was checked |
| [DESIGN.md](DESIGN.md) | Why it is built this way |
| [REFERENCE.md](REFERENCE.md) | Every dial, world, playbook and experiment, generated from the code |
| [EXPERIMENTS.md](EXPERIMENTS.md) | How to read what the experiments print |
| [REAL-MODELS.md](REAL-MODELS.md) | How to run with real models |
| [BUILD-STATUS.md](BUILD-STATUS.md) | What is built, partly built and not built |

**Read this before any number.** Every number this engine has produced so far comes from scripted agents with
planted effects. Such a number shows that the engine finds again what was put in. It is not a finding about
real shopping agents. The paths for real models are built and are checked against fakes only; none has been
run against a live service.

Evidence levels used on this page: **Published** (a paper), **Platform** (read from a platform's or a
protocol's own documents), **Lab** (a result of this engine), **Assumption** (a choice made here, not
measured).

---

## 1. Purpose and the one outcome

The engine studies what happens when a **seller starts** a contact with a buyer's AI shopping agent: a brand
that holds a club sends an offer, a reminder or a request to be remembered, instead of waiting to be asked.

The outcome is **profit added per member**: the seller's profit from a member minus the profit from the same
member's **twin**, who lives the same life with a silent seller. A sale the seller would have had anyway adds
nothing, and a discount given on such a sale is counted as wasted.

Where: the profit of one sale is `sale_profit` in `simengine/kernel/referee.py`; the paired difference is
`paired_diff` in `simengine/infer/stats.py`; `lift` in `simengine/experiments/base.py` applies it to results.

## 2. Vocabulary

| Word | Meaning here |
|---|---|
| Household, owner | An invented buyer. The owner has a hidden truth that only the referee sees |
| Agent | The buyer's AI shopping agent. It answers **decisions** with **moves** |
| Brand, "ours" | The seller whose policy is under test. Its id is `brand` in every market |
| Rival | Another seller. Two per market: a large store (`rival_big`) and a cheap one (`rival_cheap`) |
| Referee | Plain code that holds the rules, the day and the ledger. No model inside |
| Dial | One rule of the market with a fixed list of positions. 24 dials make a **world** |
| Door | A way for a seller to reach the agent: a richer answer to a pull, a question, the inbox, a paid slot, a direct line |
| Offer, cell | What a seller proposes. An offer has one or more cells (options), each with a price and terms |
| Playbook | A seller's policy over time, as a JSON file |
| Twin | The same household with a silent seller |
| Fork | A life replayed from day k with one thing changed |
| World label | exists today, protocol draft, does not exist. A result takes the weakest label it used |

## 3. The invented world

One household lives 180 days (the horizon is a setting). Nothing is real: names, prices and behaviour are
invented, and their shapes are **Assumptions** written in the code.

| Who | What it holds | Where |
|---|---|---|
| Household and owner | Use rate, stock on day 0, willingness to pay, patience for messages, how often the owner answers, club membership and tier | `simengine/world/households.py` (`make_household`) |
| Brand with a club | List price, cost, floor, allowed perks and terms, the club file per member | `simengine/world/market.py` (`Brand`, `make_market`) |
| Rivals | Price path with promotions, a fixed bid for the paid slot, a club of their own (share of households) | `simengine/world/market.py` (`Rival`) |
| Sponsor | A non-competing brand that may fund part of an offer | `simengine/world/market.py` |
| Product categories | Six, with use rates and price levels | `simengine/world/catalog.py` |
| What the agent holds about a brand | Known, considered, saved default, good and bad orders, messages in 30 days, muted | `simengine/marketing.py` (`BrandState`) |

## 4. The referee: dials, worlds, checks

- **24 dials**, each with labelled positions: `simengine/kernel/dials.py`. The full list is generated into
  [REFERENCE.md](REFERENCE.md).
- **A world** fixes every dial: `simengine/kernel/world.py` (`World`, `label_for`, `move`). Four worlds of
  today are files in `simengine/worlds/`; nine future worlds are a world of today with one dial moved
  (`simengine/worldlib.py`: `today_worlds`, `FUTURES`, `load_world`). `load_world("today_gemini+dial=value")`
  moves a dial on the fly.
- **Checks on every move that binds money**: `simengine/kernel/referee.py`.
  `check_approach` (door open, cap, mute), `validate_offer` in `simengine/kernel/offer.py` (an offer below
  the floor becomes the list price; a perk, a term or a claim the brand does not allow is removed),
  `needs_owner` (may the agent buy alone), `clear_slot` and `clear_sponsor` (the two small auctions),
  `quote_usable` (expiry, single use, bound agent), `sale_profit`.
- **The ledger**: `simengine/kernel/ledger.py`. Every event is appended; `digest()` is a hash of the whole
  record and is how two lives are compared event by event.
- **Money** is whole minor units and rates are basis points or parts per million:
  `simengine/money.py`. **Randomness** is a hash of the seed and a key that names the event:
  `simengine/rng.py` (`draw_ppm`, `draw_bool`, `draw_int`, `draw_choice`, `draw_weighted`).

## 5. Decisions and moves: the one interface to any agent

`simengine/decisions.py`. The engine never talks to a model. It hands a `Decision` (what the agent may see,
as plain data) to a **backend** and gets a `Move` from a fixed vocabulary.

| Decision | When | Moves |
|---|---|---|
| `gatekeep` | A seller's message arrived | drop, file, relay, act, mute. Flags: ad, manipulation. May save the store as default |
| `talk` | Before a pick, when the world allows questions | ask (one of five topics), counter, done |
| `pick` | A need is open | choose a seller and a cell, ask_owner, wait, hold, none |

An answer that is not a valid move is replaced by a safe fallback (`fallback`: file the message, ask the
owner) and counted as invalid.

A **backend** is any object with `decide(list of Decision) -> list of Move`. Every agent in this repository
is one: scripted, stand-in, real model, calibrated, surrogate, sandbox. That is why each new kind of agent
works with every experiment.

## 6. One day of a member's life

`simengine/engine.py`: `RunSpec` (one life to run), `relationship(spec)` (a generator that yields decisions
and receives moves), `_Rel.run` (the day loop), `Result`. `simengine/driver.py`: `run_many` advances
thousands of lives in rounds, one `decide` call per round.

```mermaid
flowchart TD
    A[Start of day] --> B[Patches of a fork that start today]
    B --> C[_owner_replies: the owner answers open questions]
    C --> D[_post_purchase: good or bad order, return, price protection]
    D --> E{Do rivals hold a policy?}
    E -- no --> F[_seller_turn: our policy acts or stays silent]
    E -- yes --> F2[_seller_turn and _rival_turn. Who writes first alternates by day]
    F --> G
    F2 --> G[_standing and _watch: standing order and the buyer's price watch]
    G --> H{_buyer_trigger: is a need open?}
    H -- no --> Z[End of day]
    H -- yes --> I[_candidates: shelf offers, member price, filed messages, paid slot]
    I --> J[_shop: talk turns, then the pick]
    J --> K[_intent and _sale: price now, quote, sponsor, fees. Ledger written]
    K --> Z
```

An approach (`_approach`) goes: consent (club member), `check_approach`, fee, the offer is built and
validated, the message is rendered (`simengine/messages.py`), the agent decides as gatekeeper, and the move
is carried out: mute, drop, file (the offer waits for the next shopping trip), relay (`_owner_on_relay`: the
owner buys, ignores, or loses patience) or act.

## 7. Offers and the marketing layer

- **Offer object**: `simengine/kernel/offer.py`. `Offer` (form: single or menu; cells; quote; sponsor
  credit; claims; member only), `Cell` (price, perk, opaque variant), `Terms` (return days, delivery days,
  held price with or without a fee, price protection, swap), `Quote` (expiry, single use, bound agent).
- **Building an offer from a playbook's plain data**: `build_offer` in `simengine/actors/seller.py`. A
  playbook states a discount off the list price, never a price.
- **What a seller can do** and the experiment that measures each: proof in the payload (E1), a saved default
  (E2, P2), menus (E3), option terms (E4), a firm quote (E5), a sponsor's credit (E6, E6b), a paid slot
  (E7), packing per agent (E8), a message through a door (P1, P2, P4), a member price (P5).

## 8. Seller policies and playbooks

`simengine/actors/seller.py`. A policy has `shelf(view)` (what a pull shows) and `plan(view)` (today's
actions: approach, ask_to_save, bid, payload, public_sale). The `SellerView` is what the seller is allowed to
know under the dial `seller_knows`.

Built-in policies: `Silent` (the twin's), `Shelf`, `Remind`, `Blast`. A **playbook** (`Playbook`,
`load_playbook`) is the same as data: steps of `{"when": conditions, "do": action}` plus shelf rules. Three
ship in `simengine/playbooks/`. The conditions a playbook may use are listed in `_when`.

## 9. Twins and forks

- **Twin**: `twin_of` in `simengine/driver.py`; `Ctx.twins` in `simengine/experiments/base.py`. The draws
  of the world never depend on what the seller does, so a silent seller against its twin adds exactly zero.
- **Fork**: `branch_of` in `simengine/driver.py`; `RunSpec.patches` carries `(day, change)` pairs: another
  world, another policy, another fact of the household, fresh answers, another set of rival policies.
  Everything before day k is identical.

## 10. Agents

| Agent (`--agent`) | What answers | Where |
|---|---|---|
| `scripted` | Three invented personas with planted effects | `simengine/actors/scripted.py` (`PERSONAS`, `scripted_move`), `ScriptedBackend` in `simengine/driver.py` |
| `stand-in` | The same personas behind the whole model path | `MockClient` in `simengine/llm/clients.py` |
| `provider:model` | A real model, one prompt per decision | `simengine/llm/` |
| `calibrated:<file>` | Scripted agents drawn from a fit to observed answers | section 12.2 |
| `surrogate:<file>` | A trained student of recorded answers | section 12.3 |
| `sandbox:<agent>[@K]`, `sandbox-tools:<model>` | Any of the above behind a mock store and inbox | section 12.1 |

The model path (`simengine/llm/`): `prompts.py` renders a fixed template from `simengine/prompts/*.txt`;
`backend.py` (`ModelBackend`) looks in the answer store first, sends what is missing, parses JSON with one
repair request, enforces the spend cap; `store.py` (`AnswerStore`, sqlite) keeps every answer with tokens
and cost under a key of model, settings, prompt and decision event; `clients.py` holds the Claude client
(official SDK, optional extra, direct or batch) and the OpenAI-style client (standard library);
`PanelBackend` spreads households over several models. A prompt holds only what the agent may see; experiment
C1 searches every prompt for hidden facts.

## 11. Inference, first layer

`simengine/infer/`: `stats.py` (means, paired differences, intervals, a seeded bootstrap), `logit.py`
(`price_equivalents`: what a lever is worth in percent of price; `flip_point`), `cluster.py` (k-means),
`svm.py` (a linear support vector machine on counts of early moves), `rules.py` (a decision list, shares of
variance), `features.py`.

A price equivalent is a ratio of two fitted numbers. When the price itself made no difference to the picks,
the ratio does not exist; `_ratio_ci` then raises, and the experiment prints "not measurable" instead of a
number (new in 0.2.0, see the changelog).

---

## 12. Version 2: six additions

Version 0.1.0 could run lives, twins and forks with scripted agents. Each addition below answers one weakness
of that version. None of them changes the referee or the decision interface; each plugs in at one of four
places.

```mermaid
flowchart LR
    subgraph World[The engine of 0.1.0]
        R[Referee, day loop, twins, forks]
    end
    SB[12.1 Sandbox] -- a backend: decisions in, moves out --> R
    CA[12.2 Calibration] -- a fitted scripted backend --> R
    SU[12.3 Surrogate] -- a cheap backend plus a correction --> R
    EV[12.4 Playbook search] -- proposes policies, scored against twins --> R
    RV[12.5 Rivals] -- policies for the rivals, inside the day loop --> R
    R -- per-member results --> CM[12.6 Causal learning]
    RV --> GM[Game tables and equilibria]
    EV -. one step of best response .-> GM
```

| # | Addition | Weakness of 0.1.0 it answers | Plugs in as | Package | Experiments | Command |
|---|---|---|---|---|---|---|
| 12.1 | Sandbox | The agent was handed the whole table | a backend | `simengine/sandbox/` | B1 | `sandbox`, `--agent sandbox:...` |
| 12.2 | Calibration | Personas were written by hand | a backend | `simengine/calibrate/` | K1 | `calibrate`, `--agent calibrated:...` |
| 12.3 | Surrogate | A real model is too dear for millions of lives | a backend and an estimator | `simengine/surrogate/`, `simengine/infer/ppi.py` | S1 | `surrogate`, `--agent surrogate:...` |
| 12.4 | Playbook search | Playbooks were written by hand | a policy proposer | `simengine/evolve/` | V1 | `evolve` |
| 12.5 | Rivals that act | Rivals only held a price list | `RunSpec.rivals` in the day loop | `simengine/engine.py`, `simengine/game.py` | G1, G2 | `run G1 G2` |
| 12.6 | Causal learning | Twins gave one average | on results | `simengine/infer/causal.py` | M1, M2 | `run M1 M2` |

### 12.1 Sandbox: a store and an inbox the agent has to use

**Why.** A deployed agent searches, opens some products and checks out. What it never opens it cannot weigh.
In 0.1.0 the agent got every seller, offer and term in one table.

**How it works.**

1. `Session(decision)` turns one decision into a small world: for `pick` and `talk` a catalog with pages,
   product documents and checkout sessions; for `gatekeep` an inbox.
2. The agent is given a **briefing** (the owner, the need, its own notes) and **tools**. Everything else it
   has to look up.
3. A call that ends the turn (complete a checkout, file a message, ...) sets the `Move`. No such call: the
   engine gets the safe fallback, and it is counted.
4. `SandboxBackend` wraps this as a backend, so the referee, twins, forks and all experiments run on top.

```mermaid
sequenceDiagram
    participant E as Engine (day loop)
    participant B as SandboxBackend
    participant S as Session (store or inbox)
    participant A as Agent (harness or model)
    E->>B: Decision
    B->>S: build from the decision
    B->>A: briefing and tools
    loop until a call ends the turn
        A->>S: search_catalog / get_product / create_checkout ...
        S-->>A: documents shaped after the protocols
    end
    A->>S: complete_checkout (or another call that ends the turn)
    S-->>B: Move, trace, funnel counts
    B-->>E: Move
```

**Tools.** Store: `search_catalog`, `get_product`, `flag`; for a talk turn `ask_seller`, `counter_offer`,
`proceed`; for a pick `create_checkout`, `complete_checkout`, `hold_checkout`, `ask_owner`, `wait`, `leave`.
Inbox: `list_inbox`, `read_message`, `flag`, `remember_store`, `drop_message`, `file_message`,
`relay_to_owner`, `act_on_offer`, `mute_sender`.

**Two kinds of agent inside.**

- `Browser(brain, open_first=K)`: a harness browses by a fixed rule (open the first K products, or all),
  then any ordinary backend decides on exactly what was opened, and the harness carries the move out with
  tool calls. It separates how far an agent looks from how it decides.
- `ToolAgent(client)`: the model drives the tools itself. Claude goes through the official SDK's manual tool
  loop; other providers through OpenAI-style function calling; a free stand-in plays a scripted tool user for
  tests. Whole conversations are stored, so a run replays for free and resumes.

**Shapes and their evidence level.** Names and shapes follow the public shopping protocols as read in their
published releases (Platform): a catalog whose search returns `products` and whose lookup returns `product`;
checkout sessions that are created and then completed, with `line_items`, `totals` and a `status`; a profile
at `/.well-known/ucp` (UCP release 2026-08-25, ACP release 2026-04-17). They are **shaped after** those
protocols. They are not an implementation: no capability negotiation, no payment handlers, no signatures, and
no conformance suite was run. How far a deployed agent looks is an **Assumption**: a setting of the harness.

**How it was checked.**

- With every product opened, each member's life through the sandbox is identical, event by event, to the
  life without it, in all four worlds of today: through the harness, and through the whole tool loop with
  the stand-in (tests/test_sandbox.py, experiment B1).
- A product that was never opened is never bought.
- Both model adapters are checked against fakes (a fake of the SDK, a local HTTP server): the request shape,
  that the model's whole answer goes back unchanged, that a call runs only when the answer stopped for tool
  use, that a cut-off answer runs nothing.
- The spend cap counts what earlier runs spent on the same store, starts no model turn once it is reached,
  and a conversation cut short by the cap or by a failed request is asked again, never replayed.
- **Not checked:** no live model has driven the tools.

**Where.**

| What | File | Names |
|---|---|---|
| One decision as a store or inbox, the tools, the trace | `simengine/sandbox/world.py` | `Session`, `Tool`, `BROWSE`, `TALK`, `BUY`, `INBOX`, `product_doc`, `candidate_of`, `calls_for` |
| The harness, the model-driven agent, the backend, the funnel | `simengine/sandbox/agents.py` | `Browser`, `ToolAgent`, `SandboxBackend`, `first_message`, `system_prompt` |
| Conversations with tools per provider | `simengine/sandbox/chat.py` | `AnthropicChat`, `OpenAIChat`, `StandInChat`, `open_chat`, `Turn` |
| The same session over local HTTP | `simengine/sandbox/http.py` | `serve`, `profile` |
| The agent's instructions | `simengine/prompts/sandbox.txt` | |
| The `--agent` specs | `simengine/runner.py` | `make_backend` |
| The command | `simengine/cli.py` | `cmd_sandbox` |
| Experiment | `simengine/experiments/sandbox.py` | `b1_sandbox` |
| Tests | `tests/test_sandbox.py` | 32 tests |

### 12.2 Calibration: fit the scripted agents to observed answers, and score the fit

**Why.** The personas of 0.1.0 were three decision rules written by hand. Calibration replaces "written by
hand" with "fitted to what an agent actually answered", and says how well the fit predicts answers it never
saw.

**How it works.**

1. **Probes.** `design` builds one-decision situations in which one lever at a time differs between our
   brand and a rival (rating, reviews, return right, saved default, being known, first position, a sponsored
   mark, scarcity wording, a badge) over a grid of price gaps. `answer` sends them to any backend.
2. **Fit by indirect inference** (Gourieroux, Monfort and Renault 1993, Published). A simple auxiliary model
   (a conditional logit, fitted exactly by Newton steps, `aux_fit`) summarises the observed answers. The
   scripted agent's weights are moved until the same auxiliary model, fitted to the scripted agent's own
   answers on the same probes, gives the same summary.
3. **A range, not a point.** The sampling uncertainty of the auxiliary fit is carried into a cloud of
   plausible weight vectors (`Posterior`), so every later result can be reported over the range of agents
   that fit the data (`Posterior.worlds`). The width of the cloud rests on how fast the summary moves with
   each weight, so that slope is measured at the solution, by a central difference with the same draws on
   both sides.
4. **An accuracy score on held-back probes** (`score`): log loss, and its plain reading, the typical chance
   the fitted agent gave to the answer that was observed. Log loss is a proper score: it cannot be gamed by a
   confident wrong agent. Compared with the unfitted default and with "always the usual answer".

```mermaid
flowchart LR
    P[Probes: designed situations] --> T[Target agent answers]
    T --> A1[Auxiliary fit of the observed answers]
    P --> S[Scripted agent with weights w answers]
    S --> A2[Auxiliary fit of its answers]
    A1 --> C{Same summary?}
    A2 --> C
    C -- no: move w --> S
    C -- yes --> Q[Fitted weights and a cloud around them]
    Q --> H[Score on held-back probes: log loss]
    Q --> W[--agent calibrated:file: every experiment over the plausible agents]
```

**What is identified.** Only price equivalents are: how much of a price gap a lever offsets. The price
weight itself is the yardstick and is not fitted. Ten weights are fitted (`FIELDS`).

**How it was checked.** Hidden personas, with weights the fit never sees, answer the probes. Measured over
20 such hidden agents (200 fitted ranges at each size):

| Probes | The 95% range held the hidden weight | The fitted agent predicted held-back answers better than the unfitted default |
|---|---|---|
| 150 | 96% of the time | for 17 of 20 agents |
| 400 | 93% of the time | for 20 of 20 agents |

With 400 probes the fitted agent's log loss on held-back probes was 0.017 above the hidden agent's own, on
average; the unfitted default was 0.123 above. So K1 always uses 400 probes for the fit and 200 for the
score, whatever `--n` is, and it passed its checks on all 17 seeds tried. A test holds the coverage
(tests/test_calibrate.py: five hidden agents, at least 44 of 50 ranges).

**Limits:** with about 150 probes the fit is not reliably better than the default, so collect at least 400.
Only the pick decision is calibrated; gatekeeping and talk weights are not. No real agent's answers have
been fitted, and a real agent need not be describable by these ten weights at all: the accuracy score on
held-back probes is what would show that. A fitted scripted agent is a stand-in, and a run on it is a
rehearsal, not a measurement of the agent it was fitted to.

**Where.**

| What | File | Names |
|---|---|---|
| Probes | `simengine/calibrate/probes.py` | `Probe`, `LEVERS`, `design`, `answer`, `save`, `load` |
| The fit, the cloud, the score | `simengine/calibrate/fit.py` | `FIELDS`, `aux_fit`, `fit`, `Posterior`, `score`, `chances`, `usual_answer_score`, `persona_from` |
| One-decision situations shared with the E experiments | `simengine/situations.py` | `pick`, `candidate`, `offer_obs` |
| The `calibrated:<file>` agent | `simengine/runner.py` | `make_backend` |
| The command | `simengine/cli.py` | `cmd_calibrate` |
| Experiment | `simengine/experiments/calibration.py` | `k1_calibrate`, `hidden_persona` |
| Tests | `tests/test_calibrate.py` | 15 tests |

### 12.3 Surrogate: a cheap student, made honest by a few real answers

**Why.** A real model costs money per decision, and a relationship needs ten to twenty. Millions of lives on
a real model are out of reach. A cheap imitation is not trustworthy on its own: its errors would be read as
findings.

**How it works.**

1. **Record.** `Tape(backend)` wraps any agent and keeps every (decision, move) it makes.
2. **Train a student.** `Surrogate.fit` trains one conditional logit per decision kind (`CLogit`, seeded
   Adagrad) on features of each alternative the agent could have chosen
   (`simengine/surrogate/features.py`). `fidelity` reports agreement on answers it has not seen, next to
   "always the usual answer".
3. **Run cheap.** `SurrogateBackend` answers decisions from the student; with `route_below` it sends the
   decisions it is unsure about to the teacher.
4. **Correct the estimate.** `ppi_mean` (prediction-powered inference: Angelopoulos, Bates, Fannjiang,
   Jordan and Zrnic, Science 2023; the tuned weight of PPI++, Angelopoulos, Duncan, Fannjiang and Zrnic 2023;
   Published) combines many lives run on the student with a few lives run on both. The interval is valid
   whatever the student's quality: a bad student only makes it as wide as the teacher-only interval, never
   wrong.

```mermaid
flowchart TD
    T[Teacher agent: dear] -- recorded on whole lives --> D[(decision, move) pairs]
    D --> F[Student: conditional logit per decision kind]
    F --> N[Many lives on the student: cheap]
    T --> L[A few lives on the teacher]
    F --> L2[The same few lives on the student]
    N --> E[ppi_mean: student's mean, corrected by teacher minus student on the few]
    L --> E
    L2 --> E
    E --> I[Estimate with a valid 95% interval]
```

**How it was checked.** The student agrees with the scripted teacher on 91% of unseen picks against 61% for
the usual answer; the corrected interval contains the truth, also with a student that was spoiled on purpose;
with a good student the interval is as narrow as if about 30% more members had been run on the teacher
(experiment S1 at 600 households, tests/test_surrogate.py). **Limits:** the teacher was scripted. How well a
small student imitates a language model is not known here.

**Where.**

| What | File | Names |
|---|---|---|
| The learner | `simengine/surrogate/clogit.py` | `CLogit` |
| Features of alternatives | `simengine/surrogate/features.py` | `pick_alternatives`, `gatekeep_alternatives`, `talk_alternatives`, `same_move` |
| Recorder, student, backend | `simengine/surrogate/model.py` | `Tape`, `Surrogate`, `SurrogateBackend` |
| The corrected estimate | `simengine/infer/ppi.py` | `ppi_mean` |
| The `surrogate:<file>` agent | `simengine/runner.py` | `make_backend` |
| The command | `simengine/cli.py` | `cmd_surrogate` |
| Experiment | `simengine/experiments/surrogate.py` | `s1_surrogate` |
| Tests | `tests/test_surrogate.py` | 13 tests |

### 12.4 Automatic discovery of playbooks

**Why.** The playbooks of 0.1.0 were written by hand. The engine can score any playbook against the twins, so
it can also search.

**How it works** (after FunSearch, Romera-Paredes et al., Nature 2024, and AlphaEvolve, Novikov et al. 2025;
the archive after MAP-Elites, Mouret and Clune 2015; Published).

1. **A playbook is a genome** of plain data. `validate` is the fence: limits on discounts and terms, no
   price in a cell, no pressure wording, no claims beyond the catalog, and every approach must be limited in
   how often it fires. A playbook that fails is never run, whoever proposed it.
2. **Proposals.** `MutationProposer` makes one small seeded change, or crosses two playbooks.
   `ModelProposer` lets a language model write the proposals from the best playbooks so far; its output goes
   through the same fence.
3. **Score.** `Arena.score` runs a candidate on training members against their twins. The score is profit
   added per member, less a charge per member who muted the brand, less a charge for purchases the owner
   regrets beyond ordinary disappointment. Profit alone would reward burning the relationship.
4. **Archive.** One best playbook is kept per style (how often it writes, how much discount it gives), so
   the search does not collapse onto one idea.
5. **Held-out members.** The finalists are scored once on members the search never saw, and once in another
   world. The drop is reported.

```mermaid
flowchart LR
    S[Starting playbooks] --> AR[Archive: one best per style]
    AR --> PR[Proposer: seeded change, cross, or a language model]
    PR --> V{validate}
    V -- fails --> X[Rejected, counted]
    V -- passes --> SC[Arena.score on training members against twins]
    SC --> AR
    AR --> H[Finalists once on unseen members and in another world]
```

**How it was checked.** Every playbook that ran had passed validation; the search never loses ground on
the training members; every proposal is accounted for as run, rejected or a repeat; the search is repeatable
(experiment V1, tests/test_evolve.py). At 600 households the playbook it found beat the hand-written one on
unseen members of the same world and added nothing in another world: a playbook tuned in one world does not
carry. **Limits:** with scripted agents the search learns to beat agents written by hand. The model proposer
has not called a live model.

**Where.**

| What | File | Names |
|---|---|---|
| The fence and the edits | `simengine/evolve/genome.py` | `validate`, `LIMITS`, `mutate`, `crossover`, `canonical`, `SEED_PLAYBOOK` |
| Proposers | `simengine/evolve/proposers.py` | `MutationProposer`, `ModelProposer` |
| Scoring and the search | `simengine/evolve/search.py` | `Arena`, `Scored`, `search`, `SearchResult` |
| The command | `simengine/cli.py` | `cmd_evolve` |
| Experiment | `simengine/experiments/discovery.py` | `v1_evolve` |
| Tests | `tests/test_evolve.py` | 17 tests |

### 12.5 Rivals that act, and the market as a game

**Why.** Every result of 0.1.0 was measured against rivals that only hold a price list. The question a brand
should ask before it builds on reaching out: is the advantage still there when everyone reaches out, or does
the agent mute everyone?

**How it works in the engine.** `RunSpec.rivals` maps a rival's id to a policy. A rival with a policy goes
through the same gate as our brand (`_rival_turn`, `_rival_approach`, `_rival_owner_on_relay`):

1. Consent: it may write only to households in its own club (`Rival.club_ppm`; its club file learns the
   buying rhythm as ours does).
2. The same referee check, the same approach fee, the offer validated against the rival's own floor.
3. The same `gatekeep` decision by the agent. Its message has its own numbering, so that the agent's answer
   to it does not shift when our brand also writes that day, and a twin stays paired with its treated run.
4. The same owner. **The owner's patience is one pool for all senders**, and the agent is shown how many
   messages came from other brands in 30 days (`others_30d`); the scripted agent counts them, at a weight,
   towards muting. Both are **Assumptions**.
5. A filed rival offer waits for the next shopping trip, like ours. Who writes first on a day alternates.

Every rival is accounted for whether or not it acts (`Result.rivals`: profit, revenue, sales, returns,
discount given, fees, approaches, mutes). With no rival policy the engine behaves exactly as 0.1.0: the
results hash held in the tests did not move.

**Not given to a rival:** its shelf stays its public price list (a policy's shelf is ignored), and it takes
no sponsor credit.

**How it works on top** (`simengine/game.py`).

- `play` runs every pair (our strategy, the rival's strategy) on the same members: two payoff tables.
- `pure_equilibria`, and `mixed_equilibria` by support enumeration with exact fractions, find the Nash
  equilibria of the table. `fictitious_play` is a second route, used as a cross-check with its remaining
  exploitability stated.
- `Game.margin` says how firmly a cell holds: the smallest gain either side gives up by moving, in standard
  errors of the paired difference. Below two, the cell is reported as not settled.
- `arms_race` is iterated best response with the playbook search of 12.4 (`Arena.side` lets the search run
  for a rival): the rival searches against ours, we search against theirs. A side moves only when the new
  playbook beats its current one on the training members by a set number of standard errors, and every pair
  is measured on members no search saw.

```mermaid
flowchart TD
    subgraph Day[One day, when rivals hold a policy]
        O[_seller_turn: our approach] --> G[Agent as gatekeeper]
        RT[_rival_turn: the rival's approach] --> G
        G --> OW[One owner, one pool of patience]
    end
    Day --> RES[Result: our counters and Result.rivals]
    RES --> PL[game.play: every pair of strategies on the same members]
    PL --> EQ[pure_equilibria, mixed_equilibria, margin in standard errors]
    RES --> AR[game.arms_race: both sides search in turns]
    AR --> ME[Every pair measured on members no search saw]
```

**How it was checked.** A rival handed a silent policy changes nothing, event by event; the rivals' own
sales add up to the rival sales our ledger counts; every equilibrium listed is verified with exact fractions
to leave no side a gain; the equilibrium code is tested on textbook games (a dilemma, matching pennies, a
coordination game, rock paper scissors); a game and a race are repeatable (experiments G1, G2,
tests/test_rivals.py). **Limits:** an equilibrium here is an equilibrium of the strategies put in the table,
not of a market. A rival is a second brand with our tools and a policy we hand it or a search finds for it,
not a prediction of any rival.

**Where.**

| What | File | Names |
|---|---|---|
| Rival policies in the day loop, rival accounting | `simengine/engine.py` | `RunSpec.rivals`, `Result.rivals`, `_RIVAL_COUNTERS`, `_rival_turn`, `_rival_approach`, `_rival_owner_on_relay`, `_rival_estimate`, `_others_30d`; rival offers in `_candidates` and `_price_now`; rival money in `_sale` and `_post_purchase` |
| A rival's club | `simengine/world/market.py` | `Rival.club_ppm` |
| Crowding in the scripted agent | `simengine/actors/scripted.py` | `Persona.crowd_ppm`, `_gatekeep` |
| Game tables, equilibria, the race | `simengine/game.py` | `play`, `profile`, `Game`, `pure_equilibria`, `mixed_equilibria`, `exploitability`, `fictitious_play`, `dominant`, `arms_race` |
| The search for a rival's side | `simengine/evolve/search.py` | `Arena.side`, `Arena.rivals`, `Arena.gains` |
| Experiments | `simengine/experiments/rivals.py` | `g1_rivals`, `g2_arms_race`, `strategies` |
| Tests | `tests/test_rivals.py` | 19 tests |

### 12.6 Causal learning from the twins

**Why.** A twin gives the effect of a playbook on each member. 0.1.0 reported the average. Two questions
stayed open: **for whom** does it work, and **can a brand prove the added profit** with the holdout group it
can run in real life, where nobody has a twin?

**How it works.**

1. **An honest effect tree** (`effect_tree`). Members are split in two halves by a seeded draw. One half
   chooses the splits of the tree; the other half, which the tree never saw, estimates the effect in each
   leaf with its interval. Without that separation a tree reports the luck it fitted.
2. **A policy tree** (`policy_tree`, `policy_value`): which playbook for which member. The root is the best
   single playbook; a part of the tree switches to another only when the paired gain is at least two standard
   errors. The tree is judged on members it was not built on.
3. **A holdout test bed** (`holdout_trial`, `members_needed`, `pairs_needed`). The engine knows each
   member's true effect from its twin. It then replays what a brand can really do, a random holdout group
   with no twins, hundreds of times, and reports whether that estimate is unbiased, how wide its interval is,
   whether its 95% interval covers the truth 95% of the time, and how many members are needed. An adjustment
   by the member's earlier period (the idea of CUPED) is included.

```mermaid
flowchart TD
    R[Per-member results: treated and twin] --> D[True effect per member: treated minus twin]
    D --> H1[Half A chooses the splits]
    D --> H2[Half B estimates each leaf, with an interval]
    H1 --> ET[Honest effect tree: for whom it works]
    H2 --> ET
    D --> PT[Policy tree with a two-standard-error guard, judged on other members]
    D --> HT[holdout_trial: replay a random holdout without twins, hundreds of times]
    HT --> OUT[Bias, coverage, power, members needed]
```

**How it was checked.** A planted difference between groups is found and a group with no difference is not
split; without the guard the policy tree carves noise, with it the tree does not lose to "one playbook for
all" on unseen members; the holdout estimate is unbiased and its interval covers at the stated rate for a
holdout of half (experiments M1, M2, tests/test_causal.py). **Limits:** the sizes are scripted. The member
counts M2 prints illustrate the method; they are not a sizing for a real brand.

**Where.**

| What | File | Names |
|---|---|---|
| Trees, policy value, holdout replay, sample sizes | `simengine/infer/causal.py` | `effect_tree`, `Tree`, `Leaf`, `policy_tree`, `policy_value`, `holdout_trial`, `members_needed`, `pairs_needed` |
| Experiments | `simengine/experiments/causal.py` | `m1_whom`, `m2_holdout`, `seller_rows`, `lab_rows` |
| Tests | `tests/test_causal.py` | 11 tests |

---

## 13. The experiments

30 experiments in eight groups. Each states its question in plain words, returns at least one table, and
carries its own checks. The question and the checks of each are in [REFERENCE.md](REFERENCE.md).

| Group | Keys | File in `simengine/experiments/` |
|---|---|---|
| One decision | E1, E2, E3, E4, E6, E8 | `oneshot.py` |
| Relationship over time | P1 to P7, E5, E6b, E7, E9 | `relations.py` |
| Forks | F1, F2, F3 | `forks.py` |
| Inference | I1 | `patterns.py` |
| Learning | K1, M1, M2, S1, V1 | `calibration.py`, `causal.py`, `surrogate.py`, `discovery.py` |
| Rivals | G1, G2 | `rivals.py` |
| Sandbox | B1 | `sandbox.py` |
| Engine checks | C1 | `checks.py` |

The registry, the run context (`Ctx`: populations, arms, twins) and the result types (`Outcome`, `Table`,
`Chart`, `Check`) are in `simengine/experiments/base.py`. `simengine/runner.py` (`run_experiments`) runs a
list of keys with one agent and builds the run's record.

## 14. What a run writes

- `results.json`: every table, chart, check and example as data, with the run's settings, the evidence
  level, the cost and the engine version.
- `report.html`: the same, one page, works offline, light and dark (`simengine/report/`).
- A **results hash** (`results_hash` in `simengine/report/html.py`): two runs with the same inputs print the
  same hash.
- Every experiment carries its **world label** and the run its **evidence level**.

## 15. The rules and the test that holds each

| Rule | Held by |
|---|---|
| Money is an integer; no floats in the referee, the money code or the day loop | `tests/test_repo.py` reads the source |
| No clock and no randomness in the engine | `tests/test_repo.py` reads the source; `simengine/rng.py` is the only source of draws |
| The same inputs give the same results | A fixed run holds a known results hash in `tests/test_repo.py` |
| A silent seller against its twin adds exactly zero | C1; also with rivals acting (`tests/test_rivals.py`) and in the sandbox (`tests/test_sandbox.py`) |
| A prompt holds no hidden fact | C1; for the sandbox's first message `tests/test_sandbox.py` |
| The core has no dependencies | `pyproject.toml`; the Claude SDK is an optional extra and is imported only when used |
| The reference page matches the code | `tests/test_repo.py` fails when `docs/REFERENCE.md` drifts |
| A new kind of agent changes nothing when it adds nothing | Stand-in, sandbox and a silent rival each reproduce the plain run exactly |

## 16. Code map

| Path | What is in it |
|---|---|
| `simengine/kernel/` | `dials.py` the 24 dials; `world.py` a world and its labels; `offer.py` the offer object and its validation; `referee.py` checks on binding moves and the two auctions; `ledger.py` the event record |
| `simengine/money.py`, `simengine/rng.py` | Whole-number money; seeded draws |
| `simengine/world/` | `households.py`, `market.py`, `catalog.py`: the invented world |
| `simengine/worldlib.py`, `simengine/worlds/` | World files of today, future worlds, loading |
| `simengine/marketing.py`, `simengine/messages.py` | What an agent holds about a brand; the text of messages and payloads |
| `simengine/decisions.py` | `Decision`, `Move`, the vocabulary, the fallback |
| `simengine/actors/` | `scripted.py` the personas; `seller.py` policies, playbooks, `build_offer` |
| `simengine/playbooks/` | Three playbook files |
| `simengine/engine.py` | `RunSpec`, `Result`, the day loop, rivals that act |
| `simengine/driver.py` | `run_many`, `ScriptedBackend`, twins, forks, `Recording` |
| `simengine/llm/` | The model path: prompts, clients, backend, answer store, parsing, prices |
| `simengine/prompts/` | Prompt templates: `system`, `gatekeep`, `pick`, `talk`, and `sandbox` |
| `simengine/infer/` | `stats`, `logit`, `cluster`, `svm`, `rules`, `features`; new: `causal`, `ppi` |
| `simengine/situations.py` | One-decision situations for the E experiments and for probes |
| `simengine/sandbox/` | 12.1 |
| `simengine/calibrate/` | 12.2 |
| `simengine/surrogate/` | 12.3 |
| `simengine/evolve/` | 12.4 |
| `simengine/game.py` | 12.5 |
| `simengine/experiments/` | The 30 experiments and their shared context |
| `simengine/runner.py`, `simengine/cli.py` | Building agents from `--agent`; running experiments; the commands |
| `simengine/report/`, `simengine/docgen.py` | The HTML report; the generated reference page |
| `tests/` | 12 files, one per part |

## 17. What a result may be called

| Who answered | What it supports |
|---|---|
| Scripted personas | The engine recovers planted effects. Nothing about agents |
| Stand-in, surrogate of a scripted teacher, agents calibrated on a scripted target | The machinery changes nothing or works as designed. Nothing about agents |
| A real model, through prompts or through the sandbox, in a world of today | A lead about how that model decides, in an invented market (Lab) |
| A real model in a future world | "If this rule existed, then", never a forecast |
| Agents calibrated on a real agent's answers | A rehearsal on a fitted stand-in. Not a measurement of that agent |
| Real agents in their own apps | The only level that can confirm a rule for a product. Outside this engine |
