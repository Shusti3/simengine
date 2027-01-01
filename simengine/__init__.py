"""simengine: a simulation and inference engine for proactive commerce.

The unit of simulation is a relationship over time between an invented
household, its buyer agent and the brands around it. A referee in plain code
holds the rules (the dials of a world file), the clock and the ledger. Every
random value is a seeded draw and every model answer is stored under the hash
of its request, so a run is a pure function of its inputs.

Where things are (the full map is in docs/SPEC.md):

    kernel/, money.py, rng.py    the referee, whole-number money, seeded draws
    world/, worldlib.py          the invented world and the world files
    engine.py, driver.py         a member's life day by day; twins and forks
    actors/                      scripted agents and seller policies
    llm/                         the path to real models
    infer/                       measurement, patterns, causal learning
    experiments/                 the experiments and their checks

Added in 0.2.0:

    sandbox/                     a mock store and inbox an agent uses by tools
    calibrate/                   fit the scripted agents to observed answers
    surrogate/                   a cheap student of a dear agent
    evolve/                      a search that writes playbooks
    game.py                      rivals that act: payoff tables and equilibria
    infer/causal.py, infer/ppi.py
"""

__version__ = "0.2.0"
