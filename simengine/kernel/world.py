"""A world: one setting of every dial, with a label per dial."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from .dials import DIALS, DEFAULTS, EXISTS, weakest_label


@dataclass(frozen=True)
class World:
    name: str
    platform: str = "generic"
    note: str = ""
    checked: str = ""
    _dials: tuple = field(default_factory=tuple)   # ((dial, value), ...) in the order of DIALS
    _labels: tuple = field(default_factory=tuple)  # ((dial, label), ...)

    # -- construction -----------------------------------------------------------------------
    @staticmethod
    def from_dict(d: dict) -> "World":
        given = dict(d.get("dials", {}))
        unknown = set(given) - set(DIALS)
        if unknown:
            raise ValueError(f"world {d.get('name')!r}: unknown dials {sorted(unknown)}")
        over = dict(d.get("labels", {}))
        unknown = set(over) - set(DIALS)
        if unknown:
            raise ValueError(f"world {d.get('name')!r}: labels for unknown dials {sorted(unknown)}")
        dials, labels = [], []
        for name, dial in DIALS.items():
            value = given.get(name, DEFAULTS[name])
            dial.check(value)
            dials.append((name, value))
            labels.append((name, over.get(name, dial.label_of(value))))
        weakest_label(lab for _, lab in labels)  # validates the label words
        return World(name=d["name"], platform=d.get("platform", "generic"), note=d.get("note", ""),
                     checked=d.get("checked", ""), _dials=tuple(dials), _labels=tuple(labels))

    @staticmethod
    def load(path: str) -> "World":
        with open(path, encoding="utf-8") as fh:
            return World.from_dict(json.load(fh))

    # -- reading ------------------------------------------------------------------------------
    def get(self, dial: str):
        for name, value in self._dials:
            if name == dial:
                return value
        raise KeyError(dial)

    def on(self, dial: str) -> bool:
        return self.get(dial) not in ("off", "none", "nothing", 0)

    def label(self, dial: str) -> str:
        for name, lab in self._labels:
            if name == dial:
                return lab
        raise KeyError(dial)

    def vector(self) -> tuple:
        """The rule vector: every dial with its value, in a fixed order."""
        return self._dials

    def label_for(self, used) -> str:
        """Weakest label among the dials a run actually used."""
        return weakest_label([self.label(d) for d in used] or [EXISTS])

    def to_dict(self) -> dict:
        return {"name": self.name, "platform": self.platform, "note": self.note, "checked": self.checked,
                "dials": dict(self._dials), "labels": dict(self._labels)}

    # -- moving one dial ------------------------------------------------------------------------
    def move(self, dial: str, value, label: str | None = None) -> "World":
        """The same world with one dial moved. The new position gets the dial's default label."""
        d = DIALS[dial]
        d.check(value)
        lab = label or d.label_of(value)
        dials = tuple((n, value if n == dial else v) for n, v in self._dials)
        labels = tuple((n, lab if n == dial else l) for n, l in self._labels)
        return World(name=f"{self.name}+{dial}={value}", platform=self.platform, note=self.note,
                     checked=self.checked, _dials=dials, _labels=labels)

    def moved(self, **changes) -> "World":
        w = self
        for dial, value in changes.items():
            w = w.move(dial, value)
        return w
