"""Turn a decision into a prompt. The same text goes to every model.

The prompt holds only what the agent may see (`Decision.obs`). Hidden truth of
the household never enters it. The files live in `simengine/prompts/`; changing
any of them changes `PROMPT_VERSION`, and with it every key in the answer
store, so an old answer is never reused for a new wording.
"""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from importlib import resources

KINDS = ("gatekeep", "pick", "talk")
MARK = "Situation:\n"


@lru_cache(maxsize=None)
def _text(name: str) -> str:
    return resources.files("simengine").joinpath("prompts", name + ".txt").read_text(encoding="utf-8")


def _version() -> str:
    h = hashlib.sha256()
    for name in ("system",) + KINDS:
        h.update(_text(name).encode())
    return h.hexdigest()[:10]


PROMPT_VERSION = _version()


def obs_json(obs: dict) -> str:
    return json.dumps(obs, sort_keys=True, ensure_ascii=False, separators=(",", ": "), indent=1)


def render(kind: str, obs: dict) -> tuple[str, str]:
    """(system text, user text) for one decision."""
    if kind not in KINDS:
        raise ValueError(kind)
    return _text("system").strip(), _text(kind).replace("{obs}", obs_json(obs)).strip()


def repair_note(user: str, why: str) -> str:
    return (user + "\n\nYour previous answer could not be used (" + why + "). "
            "Answer again with one valid JSON object of the shape shown above, and nothing else.")


def obs_from_prompt(user: str) -> dict:
    """Read the situation back out of a prompt (used by the stand-in model and by transcripts)."""
    start = user.index(MARK) + len(MARK)
    obj, _ = json.JSONDecoder().raw_decode(user[start:].lstrip())
    return obj
