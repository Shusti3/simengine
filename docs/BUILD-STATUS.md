# What is built and what is not

Version 0.1.0, 2027-01-01. Nothing planned was dropped silently: every item that is missing or only partly
built is listed here.

## Built and checked

| Part | How it was checked |
|---|---|
| Referee: whole-number money, floor price, allowed perks and terms, doors, caps, fees, quotes | Unit tests; C1 runs every experiment's offers through it |
| 24 dials with labels, 4 worlds of today, 9 future worlds, dials moved on the fly | Unit tests; `docs/REFERENCE.md` is generated from them |
| Invented households, brand with a club, two kinds of rival, a sponsor, moving prices, 6 categories | Unit tests for repeatability |
| A member's life day by day with all five doors, gatekeeping, talk, pick, owner approval, returns | Unit tests; `life` prints it day by day |
| Marketing layer: brand state, proof, payload per agent, paid slot, saved default, member price, sponsor credit, menus, option terms, firm quote | One experiment each (E1 to E9) with planted values recovered |
| Seller policies: silent, shelf only, reminder, blast, and playbook files | P experiments |
| Twins | A silent seller against its twin gives exactly zero, on every run |
| Forks from day k: another world, another policy, another household fact, fresh answers | F1, F2, F3; unit tests show the part before day k is identical |
| Model path: prompts, parsing, one repair, answer store, replay, resume, spend cap, several models at once | A stand-in behind the path gives the same results hash as the scripted path; replay sends nothing |
| Inference: paired differences, price equivalents, flip point, k-means, linear SVM, decision list, variance shares | Each reads back a planted answer in unit tests |
| 22 experiments, HTML report, command line | All run in the tests; the report is built twice and compared |

## Built but not yet run for real

| Part | State |
|---|---|
| Client for OpenAI-style services (OpenRouter, OpenAI, xAI) | Tested against a local HTTP server only |
| Client for Claude, direct and in batches | Tested against a fake SDK only |
| Cost figures | Estimates. No bill has been measured |

## Partly built

| Planned | What exists | What is missing |
|---|---|---|
| Agents talk in free language and a reader codes the talk into moves | Agents answer in a fixed vocabulary of moves as JSON, with a short free-text reason | Free-language talk, the reader, double coding with an agreement score |
| A full sales conversation inside a purchase | Up to `talk_turns` questions on five topics, and a counter-offer in the open-talk world | Multi-exchange free talk; wording of the seller written by a model |
| The owner as a voice | The owner is code: a hidden truth, a chance to answer, a yes or no | An owner who writes to the agent in words |
| Households shaped by public data sets | Invented shapes, written as assumptions in the code | A fit to public purchase data |
| An event queue that skips empty time | A loop over days | Not needed at the current scale |
| A snapshot at every event | A fork re-runs from the start and replays the unchanged part from the store | Same results; a stored snapshot would be faster |
| Branches on "one sentence of the seller" | Message kinds and wording variants can be forked through the policy | A fork on a single free sentence |
| Sequence kernel | Counts of moves and of ordered pairs of moves | Longer sequences |
| Variance split with pooling | Plain shares of variance | Partial pooling |
| Numerical libraries at scale | Standard library only, checked up to tens of thousands of rows | numpy, scikit-learn or FAISS for millions of rows |
| A golden log replayed in CI | CI holds a known results hash of a fixed run | A stored log of model answers, once a real run exists |

## Not built

| Planned | Why not yet |
|---|---|
| Sampled Shapley shares between interacting events | Comes after the first real runs show which events interact |
| Probes and steering vectors inside an open-weight model | Needs an open model and a GPU; hypotheses only, so it waits |
| New mechanisms found in agents' own free moves | Needs free-language talk first |
| A client for models hosted on a cloud provider's own service | No account is chosen yet |
| The validation ladder beyond its first step | The next step needs a real model and a budget: does an agent relay or act on a seller's message at all |
| Tests in the real agents' own apps | Outside the engine by design. It is the last step before any rule reaches a product |

## Known limits of what is built

- The scripted personas are three invented decision rules. Their numbers show that the engine measures
  correctly, not how agents behave.
- One brand, one product category and one need per run. Baskets and several needs at once are not modelled.
- The platform is a set of dials, not an actor with its own aims. It does not react to what sellers do.
- The paid slot has one competing bidder drawn from a fixed rule.
- A member's club data is what the seller's policy may read under the dial `seller_knows`. Nothing about consent
  law is modelled.
