"""Short descriptions for meta and Open Graph tags."""

from __future__ import annotations

import re

_SENTENCE_END = re.compile(r"[.?!](?=\s)")


def clip(text: str, limit: int = 300) -> str:
    """`text` cut to at most `limit` characters at the end of a sentence, so a number is never cut in half.

    When the first sentence alone is too long, the cut falls between words and ends with an ellipsis.
    """
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    ends = [m.end() for m in _SENTENCE_END.finditer(text) if m.end() <= limit]
    if ends:
        return text[: ends[-1]]
    cut = text[: limit - 1].rsplit(" ", 1)[0].rstrip(",;:")
    return cut + "…"
