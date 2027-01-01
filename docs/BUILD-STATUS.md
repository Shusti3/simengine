# What is built and what is not

Version 0.2.0, 2027-01-01. Nothing planned was dropped silently: every item that is missing or only partly
built is listed here. The exact description of what is built, with its place in the code, is
[SPEC.md](SPEC.md).

## Built and checked

### The core (since 0.1.0)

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
| HTML report, command line | The report is built twice and compared; every command runs in the tests |

### Added in 0.2.0

| Part | How it was checked |
|---|---|
| **Sandbox**: one decision as a mock store (search with pages, product pages, checkout sessions) or an inbox, behind tools; a harness that opens the first K products; an agent that drives the tools; the same session over local HTTP | With every product opened, each member's life is identical event by event to the life without the sandbox, in all four worlds of today, through the harness and through the whole tool loop with the stand-in. A product never opened is never bought. B1; 32 tests |
| **Calibration**: probes, a fit by indirect inference, the range of plausible agents, a log-loss accuracy score on held-back probes, the `calibrated:` agent | Over 20 hidden personas the 95% range held the hidden weight 93% to 96% of the time; with 400 probes the fitted agent scored better than the unfitted default on held-back probes for all 20. K1; 15 tests |
| **Surrogate**: a recorder, a conditional-logit student per decision kind, a backend, routing of unsure decisions to the teacher, the prediction-powered estimate | The corrected interval contains the truth, also with a student spoiled on purpose; a good student narrows it. S1; 13 tests |
| **Playbook search**: the fence, seeded edits and crosses, an archive with one best per style, scoring against twins with charges for mutes and regretted purchases, finalists on unseen members and in another world | Every playbook that ran had passed the fence; the search never loses ground on its training members; every proposal is accounted for; the search is repeatable. V1; 17 tests |
| **Rivals that act**: a policy per rival through the same gate (club consent, referee, fee, gatekeeper, owner), one pool of owner patience, accounts per rival; payoff tables, exact Nash equilibria, how firmly each holds, fictitious play; an arms race with a guard against noise | A rival with a silent policy changes nothing event by event; a silent seller still adds exactly zero when rivals act; rival sales add up; the equilibrium code finds the known equilibria of textbook games. G1, G2; 19 tests |
| **Causal learning**: an honest effect tree, a policy tree with a two-standard-error guard, the holdout test bed with a pre-period adjustment, sample sizes | A planted difference between groups is found and a group without one is not split; the holdout estimate is unbiased and covers at the stated rate. M1, M2; 11 tests |
| 30 experiments in eight groups | All run in the tests and in CI with `--strict` |

## Built but not yet run for real

| Part | State |
|---|---|
| Client for OpenAI-style services (OpenRouter, OpenAI, xAI) | Tested against a local HTTP server only |
| Client for Claude, direct and in batches | Tested against a fake SDK only |
| Tool conversations in the sandbox, for Claude and for OpenAI-style services | Tested against a fake SDK and a local HTTP server only. No model has driven the tools |
| A language model as the proposer of playbooks | Tested against a fake model only |
| Calibration to a real agent's answers | The fit has only seen answers of a hidden scripted persona |
| A student of a real model | The student has only been trained on a scripted teacher |
| Cost figures | Estimates. No bill has been measured. A tool conversation costs several model turns per decision, and that is not in the estimate |

## Partly built

| Planned | What exists | What is missing |
|---|---|---|
| A sandbox that speaks the shopping protocols | Tools and documents **shaped after** the published protocol releases, and a local HTTP face | A conformant endpoint: capability negotiation, payment handlers, signatures, the protocols' own test suites |
| Real agent stacks in the sandbox | Any model through tool calls; any outside stack through local HTTP | A test inside a consumer app. That stays outside the engine |
| Calibration of the whole agent | The pick decision: ten weights | The gatekeeper's and the talk decision's weights; calibration after the fact of a model's stated chances |
| Results over the range of plausible agents | `calibrated:` spreads households over agents drawn from the range | A report that prints each result once per plausible agent, side by side |
| Rivals as full sellers | Approaches, requests to be saved, and bids for the paid slot | A rival's own shelf rules and member price (its shelf stays its public price list), and sponsor credits for a rival |
| Rivals that learn | Each side searches for a better playbook against the other's current one, in turns | Learning inside a life (a rival that adapts day by day), and more than two sides searching |
| Search over the rules of the market | Forks and future worlds move one dial by hand | A search over the whole dial vector; sensitivity indices over all 24 dials |
| Three fidelities with one valid interval | Two: a student and a teacher | A third level (for example a small model between the student and a large model) |
| Agents talk in free language and a reader codes the talk into moves | Agents answer in a fixed vocabulary of moves as JSON, with a short free-text reason; in the sandbox, in tool calls | Free-language talk, the reader, double coding with an agreement score |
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

| Planned or proposed | Why not yet |
|---|---|
| A trait vector per agent, learned from few answers, in place of named personas | Needs answers of several real models first |
| A fixed benchmark of situations measured on real agents and never used for tuning | Needs the real-agent measurements. K1 holds the method: a score on probes held back |
| Several samples, wordings and candidate orders per decision, for a full demand curve | Costs real-model calls; comes with the first paid run |
| Forks that freeze one intermediate state, to split a gain into the paths it took | Comes after the first real runs show which paths matter |
| A choice model in which waiting or holding is priced as an option | Comes after calibration shows the static model misfits |
| Sampled Shapley shares between interacting events | Comes after the first real runs show which events interact |
| Probes and steering vectors inside an open-weight model | Needs an open model and a GPU; hypotheses only, so it waits |
| New mechanisms found in agents' own free moves | Needs free-language talk first |
| A client for models hosted on a cloud provider's own service | No account is chosen yet |
| The validation ladder beyond its first step | The next step needs a real model and a budget: does an agent relay or act on a seller's message at all |
| Tests in the real agents' own apps | Outside the engine by design. It is the last step before any rule reaches a product |

## Known limits of what is built

- The scripted personas are three invented decision rules. Their numbers show that the engine measures
  correctly, not how agents behave. Every addition of 0.2.0 was checked on them, so each check says "the
  method works where the truth is known", not "this is how agents are".
- A search on scripted agents finds what beats those scripted agents. V1 and G2 are tests of the search, and
  what they find is not advice.
- The crowd effect behind the rivals experiments rests on two assumptions: the owner has one pool of patience
  for all senders, and the scripted agent counts other brands' messages towards muting.
- An equilibrium reported by G1 is an equilibrium of the strategies in its table, not of a market.
- How far a deployed agent looks before it decides is not known. In the sandbox it is a setting (`open_first`)
  or whatever the model does.
- The member counts that M2 prints belong to the scripted world. They illustrate the method and do not size a
  real test.
- One brand under test, one product category and one need per run. Baskets and several needs at once are not
  modelled.
- The platform is a set of dials, not an actor with its own aims. It does not react to what sellers do.
- The paid slot takes fixed bids from the rivals unless a rival's policy bids.
- A member's club data is what the seller's policy may read under the dial `seller_knows`. Nothing about consent
  law is modelled.
