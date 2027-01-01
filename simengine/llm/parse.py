"""Tolerant reading of a model's answer: find the first JSON object (or array) in the text."""

from __future__ import annotations

import json


def extract_json(text: str):
    """The first JSON object in `text`, or None. Accepts code fences and prose around it."""
    if not text:
        return None
    dec = json.JSONDecoder()
    i = text.find("{")
    while i != -1:
        try:
            obj, _ = dec.raw_decode(text[i:])
        except ValueError:
            i = text.find("{", i + 1)
            continue
        if isinstance(obj, dict):
            return obj
        i = text.find("{", i + 1)
    return None


def extract_json_array(text: str):
    """The first JSON array in `text`, or None. Accepts code fences and prose around it."""
    if not text:
        return None
    dec = json.JSONDecoder()
    i = text.find("[")
    while i != -1:
        try:
            obj, _ = dec.raw_decode(text[i:])
        except ValueError:
            i = text.find("[", i + 1)
            continue
        if isinstance(obj, list):
            return obj
        i = text.find("[", i + 1)
    return None
