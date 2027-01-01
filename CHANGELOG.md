# Changelog

Versions follow semantic versioning. While the version starts with 0, any release may change results.
A change in behaviour always changes the results hash held in `tests/test_repo.py`, and is listed here.

## 0.1.0 (2027-01-01)

First version: the engine end to end with scripted agents.

- Referee with 24 dials, labels per position, 4 worlds of today and 9 future worlds.
- Invented world: households, a brand with a club, rivals, a sponsor, 6 product categories.
- A member's life over time with five doors, gatekeeping, talk, pick, owner approval and returns.
- Marketing layer: brand state, proof, payload per agent, paid slot, saved default, member price, sponsor
  credit, menus, option terms and firm quotes.
- Seller policies and playbook files.
- Twins, and forks from any day.
- Model path with an answer store, replay, a spend cap, and clients for Claude and for OpenAI-style services.
  Not yet run against a live service.
- Inference: paired differences, price equivalents, clusters, a linear SVM, readable rules.
- 22 experiments, a single-page HTML report, a command line.
- 79 tests. The reference page is generated from the code, and a fixed run holds a known results hash.
