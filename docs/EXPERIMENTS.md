# How to read the experiments

The list of experiments and the question each one answers is in [REFERENCE.md](REFERENCE.md). This page says
how to read what they print.

## Eight groups

| Group | Keys | What one unit is | What it costs in decisions |
|---|---|---|---|
| One decision | E1, E2, E3, E4, E6, E8 | One pick by the agent between our brand and rivals, with one thing varied | Few. The cheapest place to start with a real model |
| Relationship over time | P1 to P7, E5, E6b, E7, E9 | A member's 180 days next to its twin | About 10 to 20 decisions per member and arm |
| Forks | F1, F2, F3 | A member's life replayed from day k with one change | The same, times the number of branch days |
| Inference | I1 | Patterns over many relationships, then a fork to test one | As a relationship experiment |
| Learning | K1, M1, M2, S1, V1 | A method that learns from the engine's own runs, tested on a case where the truth is known | K1: one-decision probes. M1, M2, S1: a few relationship arms. V1: one arm per playbook the search tries |
| Rivals | G1, G2 | The same members under every pair of (our strategy, the rival's strategy) | A relationship arm per pair. G2 adds two small searches per round |
| Sandbox | B1 | A member's life in which the agent has to look things up through tools | As a relationship experiment. With a model that drives the tools, several model turns per decision |
| Engine checks | C1 | Properties the engine must hold | About as much as one relationship experiment. With a real model its repeat runs replay from the store at no cost |

## Columns of a relationship experiment

| Column | Meaning |
|---|---|
| arm | The policy, the world or the setting that this row ran |
| added profit per member | Mean profit of the member minus mean profit of its twin, in currency. The main outcome |
| 95% interval | Interval of that mean paired difference. An interval that contains zero means "no effect seen" |
| our sales per 100 members | Sales to our brand over the whole period, per 100 members |
| twin's sales per 100 | The same for the twins. Sales we would have had with a silent seller |
| approaches per member | Messages the seller sent |
| shown to owner | Share of approaches that the agent passed on or acted on |
| muted per 100 members | Members whose agent or owner muted the brand |
| discount on sales the twin made too | Discount money given on sales that would have happened anyway: wasted discount |

A policy can raise sales and still lose money. Read the first two columns first.

## Columns of a one-decision experiment

These experiments vary the price gap between us and the nearest rival and turn one lever on or off.

| Term | Meaning |
|---|---|
| price gap | How much dearer (or cheaper) we are than the rival, in percent of the list price |
| price equivalent | How many percent dearer we can be with the lever on and still be picked as often as without it. A badge worth 3% means the badge does the work of a 3% discount |
| flip point | The price gap at which the agent picks us half the time |
| planted | The value written into the scripted persona. Shown only for scripted agents |
| recovered | Whether the measured value is within three standard errors of the planted one, plus a quarter of a percent |

A lever whose price equivalent is larger than what it costs the seller is a cheaper lever than a discount.

## Reading the learning experiments

Each of these tests a method on a case where the truth is known, because it was planted or because the twins
give it. The tables say whether the method found the truth. They say nothing yet about real agents.

| Experiment | Read first | Terms |
|---|---|---|
| K1 calibration | The accuracy table: the fitted agent next to the unfitted default and "always the usual answer" | **Typical chance given to the observed answer**: the plain reading of the log loss. 100% would be a perfect prediction. **Range**: the 95% range of a fitted weight over the plausible agents. **Inside the range**: whether the hidden weight fell in it |
| M1 whom to approach | The leaves of the tree, then the policy table | **Leaf**: a group of members described by one rule. Its effect is estimated on members the tree never saw. **One playbook for all**: the baseline a policy tree has to beat on unseen members |
| M2 holdout | Bias, then coverage, then members needed | **Coverage**: how often the 95% interval of a holdout test contains the true effect. It should be near 95%. **Power**: how often the test sees an effect that is there. **Members needed**: for 80% power. The counts belong to the scripted world |
| S1 surrogate | Agreement on unseen answers, then the three intervals | **Agreement**: share of unseen decisions where the student chose as the teacher did, next to the usual answer. **Corrected**: the student's estimate after the correction by a few teacher lives. **Worth in members**: how many more teacher lives would give the same width |
| V1 playbook search | The unseen-members column, then the other world | **Score**: added profit per member, less charges for mutes and regretted purchases. **Drop**: training score minus the score on unseen members. A large drop is an overfit |

## Reading the rivals experiments

| Term | Meaning |
|---|---|
| payoff table | One cell per pair (our strategy, the rival's strategy): our added profit per member and the rival's, on the same members |
| kept | Our gain against an acting rival as a share of our gain against a silent one |
| equilibrium | A cell that neither side gains by leaving. **Of the strategies in the table**, not of a market |
| settled | Whether the smallest gain either side gives up by moving is at least two standard errors. A cell that is not settled may be an accident of the sample |
| exploitability | What the better of the two sides could still gain by moving. Zero at an equilibrium |
| round (G2) | One turn of the race: the rival searches against our playbook, then we search against theirs |
| moved | Whether a side took the playbook its search found. It moves only when the gain on its training members is clear of noise |

The crowd effect that drives these tables (an owner with one pool of patience for all senders, and an agent
that counts other brands' messages) is an assumption of the scripted world. With a real model the tables
measure whether that model behaves so.

## Reading the sandbox experiment

| Term | Meaning |
|---|---|
| handed the whole table | The agent as in every other experiment: every offer in front of it |
| opens all | The agent behind tools, opening every product. Must equal the row above exactly |
| opens the first K | The agent opens only the first K products of the catalog before it decides |
| listed, opened, bought | The funnel of our product: how often it appeared in a search, was opened, was bought |
| bought unopened | Purchases of a product the agent never opened. Must be zero |

How far a deployed agent looks is not known here. `open_first` is a setting, and the rows show what depends
on it.

## Checks

Each experiment states what must hold and whether it did. `run --strict` exits with an error when one fails.

- With scripted agents the checks ask "was the planted value found again". They test the engine.
- With a real model there is no planted value. The planted-value checks are then left out, and what remains are
  the engine checks: a silent seller adds exactly zero, a run is repeatable from the store, the referee held the
  brand's floor, every amount is a whole number, no prompt holds a hidden fact, the label is the weakest used.

## Reading a future world

P3, P5, F3 and part of E5, E6b, E7 and E9 run in worlds that do not exist. Each row shows its label. Read a
future-world row as: "if the platforms opened this rule, and agents behaved as these agents do, the same
playbook would add this much". It is never a forecast, and it is never evidence for a product decision.

## When a value cannot be measured

A price equivalent is a ratio: the lever's effect divided by the price's effect. When the price made no
difference to the picks in the rows at hand, that ratio does not exist. The row then reads "not measurable"
instead of a number, and with scripted agents its check fails. An experiment that cannot be computed at all is
marked so, fails its own check, and the run goes on with the others.

## Sample size

`--n` is the number of households per arm. The default of 600 gives intervals narrow enough to see the planted
effects. G2 caps its members at 300 and V1 uses a share of them, because each runs a search. With a real model, start with the one-decision experiments at a small `--n`, read the intervals, and
only then pay for relationships.
