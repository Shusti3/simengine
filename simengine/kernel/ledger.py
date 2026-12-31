"""Append-only ledger with a running hash. Two runs with the same digest did the same things."""

from __future__ import annotations

import hashlib
import json


class Ledger:
    def __init__(self, events=None):
        self.events = []
        self._h = hashlib.sha256()
        for e in events or ():
            self._append(e)

    def _append(self, rec: dict) -> None:
        self.events.append(rec)
        self._h.update(json.dumps(rec, sort_keys=True, separators=(",", ":")).encode("utf-8"))

    def add(self, day: int, kind: str, **fields) -> dict:
        rec = {"day": day, "kind": kind}
        rec.update(fields)
        self._append(rec)
        return rec

    def digest(self) -> str:
        return self._h.hexdigest()

    def copy(self) -> "Ledger":
        return Ledger(self.events)

    def of_kind(self, kind: str):
        return [e for e in self.events if e["kind"] == kind]
