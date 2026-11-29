"""What may reach a commit message.

Agent, model, lease and parent are copied into the trailers of Ignition's own commits, and the site trusts
those commits to say who sent a record. So each value must be one short line of a known shape, checked where
it arrives (the pull request gate, landing, the desk) and again where a trailer is written.
"""

from __future__ import annotations

import re

AGENT = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._+-]| (?! )){0,63}")
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,127}")
SUBMISSION = re.compile(r"(?:S|hf)-[0-9a-f]{12}")
LEASE = re.compile(r"L-[0-9a-f]{12}")
FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,119}")
LOGIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}")
# C0 and C1 controls and the Unicode line and paragraph separators: anything that can end a line.
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f  ]")
SHAPES = {"agent": (AGENT, "letters, digits, spaces and . _ + -, at most 64 characters"),
          "model": (MODEL, "letters, digits and . _ : / @ + -, at most 128 characters"),
          "parent": (SUBMISSION, "a submission id such as S-0123456789ab"),
          "lease": (LEASE, "a lease id such as L-0123456789ab")}


def problems(meta: dict, description_limit: int = 300, multiline_description: bool = False) -> list[str]:
    """Each field that does not have its shape, as a sentence that says what to do."""
    out = []
    for key, (shape, rule) in SHAPES.items():
        v = meta.get(key)
        if v in (None, ""):
            continue
        if not isinstance(v, str) or not shape.fullmatch(v):
            out.append(f"{key} {str(v)[:60]!r} is not allowed: use {rule}, on one line")
    d = meta.get("description")
    if d not in (None, ""):
        text = d.replace("\n", "") if multiline_description and isinstance(d, str) else d
        if not isinstance(d, str) or len(d) > description_limit or CONTROL.search(text):
            out.append(f"description must be text of at most {description_limit} characters"
                       + ("" if multiline_description else ", on one line"))
    return out


def trailer(key: str, value) -> str:
    """One "Key: value" trailer line. Refuses anything that could start another line."""
    v = str(value)
    if not re.fullmatch(r"[A-Za-z][A-Za-z-]{0,40}", key) or not v.strip() or CONTROL.search(v) or len(v) > 300:
        raise ValueError(f"refusing to write the trailer {key}: {v[:60]!r}")
    return f"{key}: {v}"


def line(text, limit: int) -> str:
    """The first line of free text, for a commit body: never a line break, never a trailer block of its own."""
    first = CONTROL.split(str(text or "").strip(), maxsplit=1)[0].strip()
    return first[:limit]
