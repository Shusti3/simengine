"""simengine: a simulation and inference engine for proactive commerce.

The unit of simulation is a relationship over time between an invented
household, its buyer agent and the brands around it. A referee in plain code
holds the rules (the dials of a world file), the clock and the ledger. Every
random value is a seeded draw and every model answer is stored under the hash
of its request, so a run is a pure function of its inputs.
"""

__version__ = "0.1.0"
