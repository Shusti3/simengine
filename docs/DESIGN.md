# How the engine works

This page describes the engine as it is built in this repository, and why it is built this way. The exact
specification, with the place of every part in the code, is [SPEC.md](SPEC.md). What is missing compared with
the plan is listed in [BUILD-STATUS.md](BUILD-STATUS.md).

Sections 1 to 9 describe the core that version 0.1.0 shipped. Sections 10 to 15 describe the six additions of
version 0.2.0. All six rest on one decision taken in 0.1.0: the engine never talks to an agent directly. It
hands a **decision** to a **backend** and gets a **move** back. So a new kind of agent is a new backend, and
the referee, the twins, the forks and every experiment keep working on top of it unchanged.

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

## 10. The sandbox: the agent has to look things up

**The weakness it answers.** In sections 4 and 8 the agent is handed a finished table: every seller, every
offer, every term. A deployed agent never gets that. It searches a catalog, opens some products, and checks
out. An offer it never opened cannot move it. A result measured on the finished table therefore assumes
perfect attention, which is the most favourable case for a seller's offer.

**The design.** One decision becomes a small world behind tools: a store (search, product pages, checkout
sessions) or an inbox (list, read, then one action). The agent gets a short briefing and has to fetch the
rest. The call that ends its turn is translated back into the same move vocabulary as everywhere else.

```mermaid
flowchart LR
    D[Decision from the engine] --> S[Session: store or inbox, built from that decision]
    S --> B[Briefing: the owner, the need, the agent's own notes]
    B --> A[Agent]
    A -- tool calls --> S
    S -- documents --> A
    A -- a call that ends the turn --> M[Move]
    M --> R[Referee]
    S --> F[Funnel: listed, opened, bought]
```

Three choices worth stating:

- **Looking and deciding are separated.** The `Browser` harness looks by a fixed rule (open the first K
  products) and lets any ordinary backend decide on what was opened. That isolates one cause: how far the
  agent looks. The `ToolAgent` lets a model do both, which is the realistic case and the one that costs
  money.
- **The sandbox must change nothing when it hides nothing.** With every product opened, a member's life
  through the sandbox is the same, event by event, as without it. This is tested in every world of today and
  is what gives a difference measured with `open_first=1` its meaning: the difference is the looking, not the
  machinery.
- **Shaped after the protocols, not an implementation of them.** Tool names and document shapes follow the
  public shopping protocols (a catalog that returns `products`, checkout sessions with `line_items`, `totals`
  and a `status`, a profile at `/.well-known/ucp`), so that an agent that knows those protocols finds its
  way. No capability negotiation, payment handler or signature is implemented and no conformance suite was
  run. The same session can be served over local HTTP for an outside agent stack.

## 11. Calibration: from personas written by hand to personas fitted to answers

**The weakness it answers.** Every number of 0.1.0 depends on three decision rules that were invented.

**The design.** Show an agent designed situations (**probes**) in which one lever at a time differs between
our brand and a rival, over a grid of price gaps. Then move the scripted agent's weights until it answers the
probes as the observed agent did.

The fit is by **indirect inference**: both sets of answers are summarised by the same simple auxiliary model,
and the weights are moved until the two summaries agree. The reason for this route: the scripted agent is
a program with thresholds and draws, so its likelihood cannot be written down, but it can always be run. An
earlier attempt to match raw answer shares directly did not recover hidden weights and was dropped.

Two outputs matter more than the fitted weights:

- **A range of plausible agents**, not one. Later results are then reported over that range, and a conclusion
  that flips inside the range is not a conclusion. A range is only worth printing if it holds the truth as
  often as it says. The first version of the range did not: it used slopes left over from the search and
  held a hidden weight 8 times in 10 instead of 19 in 20. The slopes are now measured at the solution, and
  over 20 hidden agents the 95% range held the truth 93% to 96% of the time.
- **An accuracy score on probes held back from the fit.** It is a log loss, which cannot be improved by
  being confidently wrong, and it is printed next to two baselines: the unfitted default and "always the usual
  answer". This is the number that says how much to trust the engine for a given agent.

Only price equivalents can be learned from choices (how much price gap a lever offsets), so the price weight
is fixed as the yardstick. Only the pick decision is calibrated today.

## 12. The surrogate: many cheap lives, a few dear ones, one honest interval

**The weakness it answers.** A relationship needs ten to twenty decisions. A real model on a million lives is
out of reach, and a cheap imitation alone is not evidence: its errors would be read as findings.

**The design.** Record a dear agent, train a small student on its answers, run most lives on the student, and
use a few lives run on both to **correct** the student's estimate (prediction-powered inference). The
interval that comes out is valid whatever the student's quality. A poor student costs width, not truth: the
estimate then leans on the few dear lives alone.

The student is a conditional logit over the alternatives of each decision, not a neural network. With
thousands of recorded decisions, not millions, a small model with readable weights is the right size, and the
correction step is what carries the statistical guarantee in either case.

## 13. Playbooks written by a search

**The weakness it answers.** The playbooks of 0.1.0 were written by hand.

**The design.** The engine can score any playbook against the twins, so it searches: propose a changed
playbook, check it, score it, keep the best of each style, repeat.

```mermaid
flowchart LR
    AR[Archive: best playbook per style] --> PR[Proposer]
    PR --> V{Fence: validate}
    V -- fails --> X[Rejected]
    V -- passes --> SC[Score against twins on training members]
    SC --> AR
    AR --> H[Finalists: once on unseen members, once in another world]
```

- **The fence comes first.** A search optimises whatever it is scored on, and will find every loophole. So a
  playbook is checked before it runs: limits on discount and terms, no pressure wording, no claim beyond the
  catalog, a cap on how often it may write. A language model's proposals go through the same fence as a
  random edit.
- **The score is not profit alone.** Mutes and purchases the owner regrets are charged, because profit alone
  over 180 days rewards burning the relationship.
- **One best per style** (how often it writes, how much it gives away), so the search keeps different ideas
  alive instead of polishing one.
- **Unseen members, and another world.** The finalists are measured once where the search could not tune.
  With scripted agents a found playbook beat the hand-written one on unseen members of its own world and did
  nothing in another world. That is the expected shape of an overfit, and the report shows it.

## 14. Rivals that act

**The weakness it answers.** Every result of 0.1.0 was measured against rivals that hold a price list and do
nothing else. A brand about to build on reaching out needs the other case: everyone reaches out.

**The design.** A rival may be handed a policy. It then goes through the same gate as our brand: consent (it
writes only to members of its own club), the same referee check and fee, the same gatekeeper decision by the
agent, the same owner.

Three choices carry the result, and two of them are assumptions:

- **One owner, one pool of patience** (Assumption). Messages the owner is shown from any brand draw on the
  same patience. This is what makes a rival's blast our problem.
- **The agent sees the crowd** (Assumption). The gatekeeper is shown how many messages came from other
  brands in 30 days, and the scripted agent counts them, at a weight, towards muting. A real agent may or may
  not behave this way. That is a question for a real-model run, not something this engine shows.
- **A rival's message must not disturb the twin.** The agent's answer to a rival's message has its own
  numbering, so that the same rival message gets the same answer whether or not our brand wrote that day.
  Without this a twin would drift from its treated run for reasons that are not our policy.

With no policy, a rival behaves exactly as in 0.1.0, and the fixed run in the tests holds the same hash.

On top of this the market can be read as a game (`simengine/game.py`). Every pair of strategies is run on
the same members, which gives two payoff tables. The Nash equilibria of the table are found exactly, and each
is reported with how firmly it holds: the smallest gain either side gives up by moving, in standard errors.
An equilibrium that rests on a difference smaller than the noise is reported as not settled. An **arms race**
lets each side in turn search for a better playbook against the other's current one (section 13), with a
guard: a side moves only when the gain is clear of noise on its training members. Without the guard, a small
search moves on luck and the race measures nothing.

An equilibrium here is an equilibrium of the strategies put in the table. It is not a prediction of a market.

## 15. Causal learning from the twins

**The weakness it answers.** A twin gives the effect of a playbook on every single member. 0.1.0 reported
the average and stopped.

**The design.** Three tools on the per-member effects:

- **For whom it works: an honest effect tree.** Half of the members choose the splits; the other half, which
  the tree never saw, estimate the effect in each leaf. A tree that estimates on the members it split on
  reports its own luck.
- **Which playbook for whom: a policy tree with a guard.** The tree starts from the best single playbook and
  switches a group to another only when the paired gain is at least two standard errors. Without the guard
  the tree carved noise and lost to "one playbook for all" on unseen members. It is always judged on members
  it was not built on.
- **What a brand can prove without twins: a holdout test bed.** In real life nobody has a twin. A brand can
  keep a random holdout group silent and compare. The engine knows the truth from the twins, so it replays
  that holdout test hundreds of times and reports whether the estimate is unbiased, whether its interval
  covers the truth as often as it claims, and how many members it needs. This matters for any pricing that
  is tied to added profit: the proof a brand can run has to be able to see the effect.

## 16. What a result is allowed to mean

| Source of the answers | What it supports |
|---|---|
| Scripted personas | The engine recovers planted effects. Nothing about agents |
| Stand-in behind the model path, a surrogate of a scripted teacher, agents calibrated on a scripted target | The machinery changes nothing, or works as designed. Nothing about agents |
| A real model, through prompts or through the sandbox, in a world of today | A lead about how that model decides, in an invented market |
| A real model, in a future world | "If this rule existed, then", never a forecast |
| Agents calibrated on a real agent's answers | A rehearsal on a fitted stand-in. Not a measurement of that agent |
| Real agents in their own apps | The only level that can confirm a rule for a product |
