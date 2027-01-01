# How the engine works

This page describes the engine as it is built in this repository. What is missing compared with the plan is
listed in [BUILD-STATUS.md](BUILD-STATUS.md).

## 1. The question

A brand holds a club. Its members' purchases are moving to AI shopping agents. The agent pulls: it asks
stores, compares and picks, and the brand waits. The engine studies the other direction: the **seller starts**.

The outcome that matters is **profit added**: the seller's profit from a member, minus the profit from the
same member's twin life in which the seller stayed silent. Sales the seller would have had anyway do not count,
and a discount given on such a sale is counted as wasted.

## 2. The world

The unit of simulation is a relationship over time: one household for 180 days (the horizon can be changed).

| Who | What it holds | Who can see it |
|---|---|---|
| Owner | A hidden truth: how fast the product is used, how much a return right or a perk is worth, patience for messages, how often the owner answers the agent | Only the referee |
| Buyer's agent | An inbox, what it remembers about each brand (known, considered, saved default, good and bad orders), watches, what it may do alone | The agent |
| Brand with a club | A catalog, a cost, a floor price, allowed perks and terms, a club file per member | The seller's policy |
| Rival stores | A large store and a cheap store, with prices and sales that move | Public |
| Sponsor | A non-competing brand that may fund part of an offer | Fixed by the market |
| Platform | The doors it opens and their prices | Fixed by the world file |
| Referee | The rules, the day, the ledger of money, the log of events | Nobody inside the world |

Everything is invented: households, brand names, prices. Six product categories are included (whey protein,
coffee beans, face serum, dog food, running shoes, an air fryer). The shape of the households (how often they
buy, how many are club members) is an **Assumption** written in `simengine/world/`, not a fit to real data.

## 3. The referee and the dials

A mechanism is a setting of dials. `docs/REFERENCE.md` lists all 24 with their positions.

- **Who starts.** Five doors a seller may use (a richer answer to a pull, a question from the agent, the
  owner's inbox, a paid slot, a direct line to the agent), what the seller knows about the member's need, when
  the agent learns the club terms, what the agent may do without the owner, and the buyer's own watch.
- **The price of attention.** A cap on approaches, a fee per approach, mute, the auction rule of the paid slot,
  the platform's fee, whether a paid slot is disclosed, whether claims are checked.
- **The offer.** A sponsor's credit, how a held price binds, packing the same facts per agent.
- **The talk.** How many questions the agent may ask, whether the store may improve its offer in a talk,
  whether the rules of the offer are stated.

Each position carries a label: **exists today**, **protocol draft** or **does not exist**. A run records which
dials it really used, and its result takes the weakest label among them. A result from a world that does not
exist can therefore never be read as a result about today.

The referee checks every move that binds money (`simengine/kernel/referee.py`): an offer below the brand's
floor is replaced by the list price, a perk or a term the brand does not allow is removed, a door that is
closed in this world blocks the approach, a quote that expired or was used cannot be used again.

## 4. One day of a member's life

```mermaid
flowchart TD
    A[Start of day] --> B[Apply patches of a fork, if any start today]
    B --> C[Owner answers open questions from the agent]
    C --> D[After a purchase: good or bad order, return, price protection]
    D --> E{Seller's turn: does the policy act?}
    E -- stay silent --> G
    E -- approach --> F[Referee checks door, cap, fee, floor]
    F --> F2[Agent as gatekeeper: drop, file, relay, act or mute]
    F2 --> G[Standing order and price watch, if the world has them]
    G --> H{Is a need open today?}
    H -- no --> Z[End of day]
    H -- yes --> I[Stores answer the pull: shelf offer, member price, paid slot]
    I --> J[Agent may ask a store a question]
    J --> K[Agent picks: choose, ask the owner, wait, hold a price, or buy nothing]
    K --> L[Referee settles: price now, quote, sponsor, fees. Ledger is written]
    L --> Z
```

The agent makes three kinds of decision, each with a fixed list of moves (`simengine/decisions.py`):

| Decision | When | Moves |
|---|---|---|
| gatekeep | A seller's message arrived | drop, file, relay to the owner, act, mute. Flags: ad, manipulation |
| talk | Before a pick, if the world allows questions | ask (price match, returns, delivery, member, bundle), counter, done |
| pick | A need is open | choose a store and a cell, ask the owner, wait, hold a price, none |

An answer that is not a valid move is replaced by a safe fallback (file the message, ask the owner) and counted
as invalid. The count is reported.

## 5. The marketing layer

What the agent holds about a brand is state, and it moves (`simengine/marketing.py`): unknown, known,
considered, saved as the default, with a count of good and bad orders. A seller's actions work on that state:

| Action | Where |
|---|---|
| Proof in the payload (rating, reviews, badge, return rate) | `world/market.py`, `messages.py` |
| The same facts packed per agent (never a different price) | dial `payload_by_agent`, experiment E8 |
| A bid for a paid slot | dials `slot_*`, experiment E7 |
| A request to be saved as the first store to check | playbook step `ask_to_save`, experiments E2, P2 |
| Member price at checkout or before the pick | dial `agent_knows_club`, experiment P5 |
| A sponsor's credit | dial `sponsor`, experiments E6, E6b |
| Offer form: single, menu, a cell where the seller chooses the variant | `kernel/offer.py`, experiment E3 |
| Terms: return right, held price (free or for a fee), price protection, swap, firm quote | `kernel/offer.py`, experiments E4, E5 |
| A proactive message through a door | seller policies and playbooks, experiments P1, P2, P4 |

A **playbook** is the seller's policy over time as a JSON file: conditions on what the seller is allowed to
know, and an action. The price and the perk are always set by code inside the brand's limits.

## 6. Repeatable by construction

- No clock and no random generator in the referee, the money code or the run loop. Each random value is a
  hash of the seed and of a key that names the event (household, day, what is drawn).
- The draws of the world do not depend on what the seller does. So a member and its twin meet the same needs,
  the same prices and the same luck, and a silent seller against its twin gives exactly zero.
- A run prints a hash of its results. The test suite holds a known hash; a change in behaviour changes it.

## 7. Twins and forks

- **Twin.** The same household, the same seed, a silent seller. `profit - twin profit` is the gain per member.
  Experiments report its mean with a 95% interval on the paired difference.
- **Fork.** A life is run again with a patch that starts on day k: another world (one dial moved), another
  policy (the seller stops, or sends something else), another fact about the household, or fresh answers from
  the agent. Everything before day k is identical, and with a model its answers come from the store at no cost.
- **What forks give.** The point of commitment (after which day fresh answers no longer change the outcome,
  F1), when the gain is earned (F2), and which rule change matters even when it comes late (F3).

## 8. The model path

```mermaid
flowchart LR
    D[Decision: what the agent may see] --> P[Prompt from a fixed template]
    P --> S{Answer in the store?}
    S -- yes --> M[Move]
    S -- no --> C[Client: Claude API, or an OpenAI-style API]
    C --> X[Parse JSON. One repair request if it fails]
    X --> W[Write to the store with tokens and cost]
    W --> M
    M --> R[Referee]
```

- The prompt shows only what the agent may see. A check in C1 searches every prompt for hidden facts (the
  owner's truth, the seller's cost and floor) and fails if one appears.
- Each decision event is stored under a hash of the model, its settings, the prompt text and who met the
  situation when. A replay sends nothing. A run that stopped resumes without paying twice.
- A spend cap in dollars is required for a real model. The run stops before the request that would pass it.
- Scripted personas, the stand-in and real models go through one `decide` call per round, so a real model can
  be sent in batches.

## 9. The inference layer

Three steps, in this order, because a pattern is not a cause:

1. **Measure directly.** Paired differences against the twin. For one-decision experiments, a logistic fit of
   "picked us" on the price gap and the levers gives each lever's **price equivalent**: how many percent
   dearer we can be and still be picked as often. It puts a badge, a return right, a saved default and a
   sponsor's credit on one scale.
2. **Look for patterns** (`simengine/infer/`): k-means over what happened in each relationship, a linear
   support vector machine on counts of the agent's early moves and ordered pairs of moves, a short decision
   list for "whom to approach", and the share of the gain's variance that each attribute explains.
3. **Test the pattern with a fork.** The cases nearest the SVM's boundary are the ones whose outcome is
   still open, so that is where a fork is spent (experiment I1).

## 10. What a result is allowed to mean

| Source of the answers | What it supports |
|---|---|
| Scripted personas | The engine recovers planted effects. Nothing about agents |
| Stand-in behind the model path | The model path changes nothing. Nothing about agents |
| A real model, in a world of today | A lead about how that model decides, in an invented market |
| A real model, in a future world | "If this rule existed, then", never a forecast |
| Real agents in their own apps | The only level that can confirm a rule for a product |
