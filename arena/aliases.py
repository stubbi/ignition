"""Hugging Face handles that belong to one solver, from the reviewed list in aliases.json."""

from __future__ import annotations

import json
from pathlib import Path

GROUPS: list[dict] = json.loads(Path(__file__).with_name("aliases.json").read_text())["groups"]
_BY_HANDLE = {h: g for g in GROUPS for h in g["handles"]}


def group(handle: str) -> dict | None:
    return _BY_HANDLE.get(handle)


def key(handle: str) -> str:
    g = _BY_HANDLE.get(handle)
    return g["key"] if g else handle


def label(handle: str) -> str:
    g = _BY_HANDLE.get(handle)
    return g["label"] if g else handle.removeprefix("hf:")


def groups_for(handles) -> list[dict]:
    """The groups with at least one of these handles."""
    hs = set(handles)
    return [g for g in GROUPS if hs.intersection(g["handles"])]
