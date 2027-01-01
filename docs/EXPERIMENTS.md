# How to read the experiments

The list of experiments and the question each one answers is in [REFERENCE.md](REFERENCE.md). This page says
how to read what they print.

## Five groups

| Group | Keys | What one unit is | What it costs in decisions |
|---|---|---|---|
| One decision | E1, E2, E3, E4, E6, E8 | One pick by the agent between our brand and rivals, with one thing varied | Few. The cheapest place to start with a real model |
| Relationship over time | P1 to P7, E5, E6b, E7, E9 | A member's 180 days next to its twin | About 10 to 20 decisions per member and arm |
| Forks | F1, F2, F3 | A member's life replayed from day k with one change | The same, times the number of branch days |
| Inference | I1 | Patterns over many relationships, then a fork to test one | As a relationship experiment |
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

## Sample size

`--n` is the number of households per arm. The default of 600 gives intervals narrow enough to see the planted
effects. With a real model, start with the one-decision experiments at a small `--n`, read the intervals, and
only then pay for relationships.
