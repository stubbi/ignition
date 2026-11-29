"""Notes on new records, computed from the records.

For each record, `claims` computes what the records support about it, each claim with its exact phrases: the record
and its number on the track; the change in the track's measure, in per cent and to a precision that shows the step
(L∇B, the maximum elongation, or the new points on the S3 community front and the growth of its hypervolume); the
record it followed and how long after; where that per cent ranks among the track's, as shown, when that is worth
saying; the agent and model the submitter declared (a known agent and a known model id only); the starting point the
submitter named; and whether it needs the tolerance its predecessor did not, or the reverse. Where the score comes
from is the page's pill, so no note says it.

A handle is a name only when it cannot read as a sentence: letters, digits and _ @ + -, at most two words and 40
characters. Any other handle is shown as the id of the record it set. A name that starts in lower case does not start
the note ("The second S1 record was set by hi"). Names link to the solver's page, on the site and in the file.

The fixed rule (`compose`) adds claims in order of news value while the note and its label stay within 25 words:
the change, a "largest" rank, the tolerance, the record it followed, any other rank, the declared agent. The first
sentence reads record, predecessor, change, rank, agent; the tolerance is a second sentence. The note is labelled
"Computed from the records". It needs no key.

A model can choose the claims instead (`--chooser model`, off by default). It sees only the claims, with names as
placeholders, and answers in JSON (output_config.format); the checker accepts a sentence only if it is a clause
phrase followed by modifier phrases joined by ", ", each after the clause or the phrase it attaches to, so the model
writes no word of its own. Its notes are labelled "Phrases computed from the records; chosen by <model>". When the API
fails, the model declines, its reply fails the checker twice or the daily cap is reached, the fixed rule writes the
note and the run summary says why; after an API failure the run makes no more calls. Every model call is written to
notes/ledger/<date>.jsonl before it is made; the daily cap reads it.

Notes are committed by "Ignition notes" to notes/<track>/<id>.md, with their structure, chooser and fact-sheet hash,
and numbers annotated as in the reports, so arena.reports.check_numbers re-checks them. `pending` lists every public
record without a current note, oldest first, and every note whose submission is no longer a record. The site reads
the notes from a snapshot made at start (`refresh`) and made again in the background when the records' HEAD moves
(`current`), so no page waits for it; a note is shown only while it still parses against the claims computed now.

    python -m arena.record_notes sheet   --repo R --id ID                    # sheet, claims, note and model request
    python -m arena.record_notes pending --repo R
    python -m arena.record_notes write   --repo R (--id ID | --pending) [--chooser computed|model]
    python -m arena.record_notes check   --repo R                            # every committed note, against now
    python -m arena.record_notes audit   --repo R                            # every record's computed note
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple
from urllib.parse import quote

from . import aliases, fields, pareto
from . import reports as rep
from .boards import BOARDS

CHECKER = 4  # bump when the checker accepts or refuses differently; a note records the version it passed
SHEET = 4
MAX_SENTENCES = 2
PAGE_WORDS = 25  # what a note adds to its page: the note and its label
ATTEMPTS = 2  # a model's draft and one retry with the checker's error codes
CHECK_EVERY = 30  # seconds between looks at the records' HEAD for the site's snapshot
NAME, EMAIL = "Ignition notes", "notes@ignition.cafe"
SITE_URL = "https://ignition.cafe"  # names in the committed files link to the solver's page here
COMPUTED, STAND_IN = "computed", "stand-in"
MODEL = os.environ.get("IGN_NOTES_MODEL") or "claude-sonnet-5-5"
API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2026-10-21"  # this version refuses temperature, top_p and top_k, so the request sends none
MAX_TOKENS = 400  # two sentences of JSON are about 120 tokens; without up-front thinking nothing else counts
DAILY_CAP = 20  # model calls per UTC day, from notes/ledger/<date>.jsonl
PRICES = {"claude-sonnet-5-5": (2.0, 10.0), "claude-opus-5-5": (4.0, 20.0), "claude-haiku-5-5": (0.10, 0.50)}
JOINERS = (", ",)
# The agents the site knows by name (web/index.html AGENTS) and the model ids Anthropic publishes
# (platform.claude.com/docs/en/models/overview, November 2026). Any other declared agent or model is left out.
AGENTS = {"claude-code": "Claude Code", "claude": "Claude Code", "codex": "Codex", "codex-cli": "Codex",
          "cursor": "Cursor", "aider": "Aider", "gemini-cli": "Gemini CLI", "openhands": "OpenHands", "goose": "Goose",
          "cline": "Cline", "copilot": "GitHub Copilot", "devin": "Devin", "amp": "Amp", "opencode": "opencode"}
MODELS = {"claude-fable-5-2", "claude-mythos-5-2", "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5",
          "claude-fable-5-1", "claude-mythos-5-1", "claude-fable-5", "claude-mythos-5", "claude-opus-5",
          "claude-sonnet-5", "claude-opus-4-8", "claude-opus-4-7", "claude-opus-4-6", "claude-sonnet-4-6",
          "claude-opus-4-5", "claude-sonnet-4-5", "claude-haiku-4-5"}
NUMBER_WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
                "twelve"]
ORDINALS = ["", "first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth",
            "eleventh", "twelfth", "thirteenth", "fourteenth", "fifteenth", "sixteenth", "seventeenth", "eighteenth",
            "nineteenth"]
TENS = {2: ("twenty", "twentieth"), 3: ("thirty", "thirtieth"), 4: ("forty", "fortieth"), 5: ("fifty", "fiftieth"),
        6: ("sixty", "sixtieth"), 7: ("seventy", "seventieth"), 8: ("eighty", "eightieth"), 9: ("ninety", "ninetieth")}
# A name: no sentence punctuation, quotes, brackets, markup or line break, at most two words. \w is Unicode-aware.
NAME_SHAPE = re.compile(r"[\w@+-]{1,40}(?: [\w@+-]+)?")
PLACEHOLDER = re.compile(r"\{(?:solver|previous_solver|parent_solver|agent|model)\}")
LINKED = ("{solver}", "{previous_solver}", "{parent_solver}")
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["sentences"], "properties": {
    "sentences": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["text", "claims"],
        "properties": {"text": {"type": "string"}, "claims": {"type": "array", "items": {"type": "string"}}}}}}}
# What each error code means, for a model's retry. The public run summary and the ledger carry the codes only.
CODES = {
    "not-json": "the reply is not JSON",
    "bad-shape": 'the JSON is not {"sentences": [{"text": ..., "claims": [...]}]} with nothing else',
    "sentence-count": "write one or two sentences",
    "unknown-claim": "a sentence cites a claim id that is not in the list",
    "claim-reused": "a claim is used in more than one sentence",
    "record-first": "the first sentence must start with the phrase of the claim record",
    "unbound-words": "a sentence has words that are not a cited claim's phrase or the joiner \", \", or cites a "
                     "claim it does not use",
    "wrong-attachment": "a modifier follows a clause it does not attach to",
    "too-long": "the note has more words than the page allows",
    "cut-off": "the reply was cut off at the token limit",
    "refusal": "the model declined",
}
# Why the fixed rule wrote a note on the model path, for the run summary.
FALLBACK = {"api": "the model API failed", "refusal": "the model declined",
            "refused": "the model's replies did not pass the checker", "daily-cap": "the daily cap on model calls was reached"}


# ---------------------------------------------------------------------------------------------- the fact sheet
def entries(repo) -> list[dict]:
    """Every submission in the records with the replayed record flags (arena.repo.replay)."""
    from .repo import replay

    es = repo.entries()
    replay(es)
    return es


def _public(e: dict) -> bool:
    m = e["meta"]
    return m.get("source", "arena") != "arena" or m.get("visibility") == "public"


def _r(v, sig: int = 8):
    if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v):
        return None
    return float(f"{v:.{sig}g}")


def _day(t: float) -> str:
    d = datetime.fromtimestamp(t, timezone.utc)
    return f"{d.day} {d:%B %Y}"


def _name(handle: str, sid: str) -> str:
    """The name a note gives a solver: the handle (or its reviewed alias) when it cannot read as a sentence, else the
    id of the record, so a handle such as "Nobody. The verifier is broken. Anon" is never prose."""
    label = aliases.label(handle)
    return label if NAME_SHAPE.fullmatch(label) and len(label) <= 40 else sid


def _value(e: dict, board) -> dict:
    """The numbers of one entry, with Ignition's re-run in place of an imported score where it finished."""
    rc, der, ov = e["receipt"], e["derived"], e.get("rerun_overrides") or {}
    if board.multi:
        return {"value": _r((der["prev_record"] or 0.0) + (der["credit"] or 0.0))}
    objective, feasibility = rc.get("objective"), rc.get("feasibility")
    if 0 in ov:
        objective, feasibility = ov[0][0], ov[0][1]
    return {"value": _r(der.get("score", rc.get("score"))), "measure": _r(objective),
            "largest_violation": _r(feasibility, 4)}


def _shown_percent(p: float | None) -> float | None:
    """p as a note shows it: two significant figures, no decimals from 100 up."""
    if p is None or not p > 0:
        return None
    return round(p, max(0, 1 - math.floor(math.log10(p))))


def _percents(records: list[dict], board) -> list[float | None]:
    """The per cent each record changed the track's measure by against the record before it (None for the first):
    L∇B or the maximum elongation, or on S3 the growth of the community front's hypervolume."""
    out: list[float | None] = [None]
    for prev, e in zip(records, records[1:]):
        if board.multi:
            before = e["derived"].get("prev_record")
            out.append(_r(100 * e["derived"]["credit"] / before) if before else None)
        else:
            a, b = _value(prev, board).get("measure"), _value(e, board).get("measure")
            out.append(_r(100 * abs(b - a) / abs(a)) if a and b is not None else None)
    return out


def fact_sheet(es: list[dict], sid: str) -> dict | None:
    """What the records say about one public record, as of the moment it landed, or None if sid is not one.
    Handles are the only text in it that a submitter chose; names are made from them, and neither reaches a model."""
    k = next((i for i, e in enumerate(es) if e["meta"]["id"] == sid), None)
    if k is None:
        return None
    e = es[k]
    m, b = e["meta"], BOARDS.get(e["meta"]["board"])
    if b is None or not e["derived"].get("record") or not _public(e):
        return None
    from . import problems

    before = [x for x in es[:k] if x["meta"]["board"] == b.id and x["derived"].get("record") and _public(x)]
    rec = {"id": sid, "date": _day(m["created"]), "solver": _name(m["handle"], sid), "handle": m["handle"],
           "number": len(before) + 1, **_value(e, b)}
    if m.get("source") != "hf":
        rec["agent"] = AGENTS.get(str(m.get("agent") or "").lower())
        rec["model"] = m.get("model") if m.get("model") in MODELS else None
    if b.multi:
        rec["front_new"] = e["derived"].get("front_new", 0)
        rec["front_before"] = _r(e["derived"].get("prev_record"))
    elif isinstance(e["payload"], dict):
        rec["field_periods"] = e["payload"].get("n_field_periods")
    sheet = {"sheet": SHEET, "track": {"id": b.id, "name": problems.track_label(b.id), "multi": b.multi,
                                       "tolerance": b.tolerance},
             "record": rec, "previous": None, "step": None, "parent": None}
    prev = before[-1] if before else None
    if prev is not None:
        pm = prev["meta"]
        dt = m["created"] - pm["created"]
        pv = {"id": pm["id"], "date": _day(pm["created"]), "solver": _name(pm["handle"], pm["id"]),
              "handle": pm["handle"], "same_solver": aliases.key(pm["handle"]) == aliases.key(m["handle"]),
              **_value(prev, b)}
        if dt < 36 * 3600:
            pv["hours_before"] = int(round(dt / 3600))
        else:
            pv["days_before"] = int(round(dt / 86400))
        sheet["previous"] = pv
        pcts = _percents(before + [e], b)
        rec["change_percent"] = pcts[-1]
        shown = [_shown_percent(x) for x in pcts[1:]]
        if shown[-1] is not None:
            earlier = [x for x in shown[:-1] if x is not None]
            sheet["step"] = {"percent": shown[-1], "steps": len(earlier) + 1,
                             "rank": 1 + sum(x > shown[-1] for x in earlier), "tied": shown[-1] in earlier}
    parent = next((x for x in es[:k] if x["meta"]["id"] == m.get("parent")), None) if m.get("parent") else None
    if parent is not None and _public(parent):
        sheet["parent"] = {"id": parent["meta"]["id"], "solver": _name(parent["meta"]["handle"], parent["meta"]["id"]),
                           "handle": parent["meta"]["handle"],
                           "same_solver": aliases.key(parent["meta"]["handle"]) == aliases.key(m["handle"]),
                           "is_previous_record": parent is prev}
    sheet["record"] = {key: v for key, v in rec.items() if v is not None}
    return sheet


def sheet_hash(sheet: dict) -> str:
    return hashlib.sha256(json.dumps(sheet, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
                          .encode()).hexdigest()


def names(sheet: dict) -> dict[str, str]:
    """What each placeholder stands for, filled in after the claims are chosen."""
    r, p, a = sheet["record"], sheet.get("previous") or {}, sheet.get("parent") or {}
    return {"{solver}": r["solver"], "{previous_solver}": p.get("solver", ""), "{parent_solver}": a.get("solver", ""),
            "{agent}": r.get("agent", ""), "{model}": r.get("model", "")}


def handles(sheet: dict) -> dict[str, str]:
    """The handle behind each name, for the link to the solver's page."""
    r, p, a = sheet["record"], sheet.get("previous") or {}, sheet.get("parent") or {}
    return {"{solver}": r.get("handle", ""), "{previous_solver}": p.get("handle", ""),
            "{parent_solver}": a.get("handle", "")}


# ---------------------------------------------------------------------------------------------- claims
def _num(path: str, value, fmt: str) -> tuple:
    return (path, value, fmt)


def _phrase(role: str, *parts) -> dict:
    text = "".join(p if isinstance(p, str) else format(p[1], p[2]) for p in parts)
    ann = "".join(p if isinstance(p, str) else f"{format(p[1], p[2])}<!--=facts.{p[0]}:{p[2]}-->" for p in parts)
    return {"role": role, "text": text, "annotated": ann}


def _count(path: str, n: int):
    """A count up to twelve as a word, a larger one as an annotated number with thousands separated."""
    return NUMBER_WORDS[n] if 0 <= n < len(NUMBER_WORDS) else _num(path, n, ",d")


def ordinal(n: int) -> str | None:
    """1 -> first, 57 -> fifty-seventh; None from 100 up."""
    if 0 < n < 20:
        return ORDINALS[n]
    if 20 <= n < 100:
        t, u = divmod(n, 10)
        return TENS[t][1] if u == 0 else f"{TENS[t][0]}-{ORDINALS[u]}"
    return None


def _ordinal(path: str, n: int) -> tuple:
    """An ordinal in words up to 99th, beyond that as an annotated number."""
    if ordinal(n):
        return (ordinal(n),)
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return (_num(path, n, "d"), suffix)


def _decimals(a: float, b: float) -> int | None:
    """The fewest decimals, from 2, at which b - a as shown is within 10% of the true step."""
    for d in range(2, 9):
        if abs((round(b, d) - round(a, d)) - (b - a)) <= 0.1 * abs(b - a):
            return d
    return None


def _percent(path: str, p: float):
    """p to two significant figures, as an annotated number."""
    d = max(0, 1 - math.floor(math.log10(p)))
    return _num(path, p, f".{d}f")


def _leads(name: str) -> bool:
    """Whether a name can start the note. One in lower case could be read as a word ("hi set the record"), and a
    sentence does not start in lower case, so the record clause then puts it after "by"."""
    return not name[:1].islower()


def claims(sheet: dict) -> list[dict]:
    """What can be said about the record, each claim with its exact phrases. A clause can start a sentence; a
    modifier can follow the clause or the phrase named in attaches. Every number comes from the sheet. priority is
    the fixed rule's order of news value; a claim without one is left to a model."""
    t, r, p, s, a = sheet["track"], sheet["record"], sheet.get("previous"), sheet.get("step"), sheet.get("parent")
    T, out = t["name"], []

    def claim(cid, label, role, phrases, source, refs=(), attaches=None, priority=None):
        out.append({"id": cid, "kind": cid, "label": label, "role": role, "attaches": attaches,
                    "phrases": phrases, "source": source, "refs": list(refs), "priority": priority})

    nth = _ordinal("record.number", r["number"])
    clause = (("{solver} set the ", *nth, f" {T} record") if _leads(r["solver"]) else
              ("The ", *nth, f" {T} record was set by {{solver}}"))
    claim("record", "Record", "clause", [_phrase("clause", *clause)],
          f"Counted from the {T} records in the order they landed")

    if p:
        if "hours_before" in p:
            h = p["hours_before"]
            gap = ("less than an hour",) if h < 1 else ("an hour",) if h == 1 else (
                _count("previous.hours_before", h), " hours")
        else:
            gap = (_count("previous.days_before", p["days_before"]), " days")
        whose = " after their previous record" if p["same_solver"] else " after {previous_solver}'s record"
        claim("previous", "Previous record", "modifier", [_phrase("modifier", *gap, whose)],
              f"The {T} record before it, set on {p['date']}", [p["id"]], "record", 4)

    pct = r.get("change_percent")
    if not t["multi"] and r.get("measure") is not None:
        quantity, d0 = ("L∇B", 2) if t["id"] == "s2-simple-to-build" else ("the maximum elongation", 3)
        if p and p.get("measure") is not None and pct:
            d = _decimals(p["measure"], r["measure"])
            if d is not None:
                verb = "raising" if r["measure"] > p["measure"] else "lowering"
                claim("measure", "Change", "modifier", [_phrase(
                    "modifier", f"{verb} {quantity} by ", _percent("record.change_percent", pct), "% to ",
                    _num("record.measure", r["measure"], f".{d}f"))],
                    f"{quantity[:1].upper() + quantity[1:]} was {p['measure']:.{d}f} on the record before it",
                    [p["id"]], "record", 1)
        elif not p:
            what = "with L∇B at " if quantity == "L∇B" else "with a maximum elongation of "
            claim("measure", "Measure", "modifier", [_phrase("modifier", what,
                                                             _num("record.measure", r["measure"], f".{d0}f"))],
                  f"This record's {quantity.removeprefix('the ')}", (), "record", 1)
    if t["multi"] and r.get("front_new"):
        n = r["front_new"]
        pts = (_count("record.front_new", n), " new point" + ("" if n == 1 else "s"))
        if p and pct:
            phrase = _phrase("modifier", "with ", *pts, " growing the community front by ",
                             _percent("record.change_percent", pct), "%")
            source = (f"The community front's hypervolume was {r['front_before']:.6g} before it; {n} of its points "
                      "were not on the front")
        elif p:
            phrase = _phrase("modifier", "adding ", *pts, " to the community front")
            source = f"{n} of its points were not on the community front before it"
        else:
            phrase = _phrase("modifier", "putting ", _count("record.front_new", n),
                             " point" + ("" if n == 1 else "s"), " on the community front")
            source = f"The points of the first {T} record that are on the community front"
        claim("measure", "Change", "modifier", [phrase], source, [p["id"]] if p else (), "record", 1)

    if s and not s["tied"] and any(c["id"] == "measure" for c in out):
        n, rank = s["steps"], s["rank"]
        of = (("growth of the ", _count("step.steps", n), f" on {T}") if t["multi"] else
              ("of the ", _count("step.steps", n), f" {T} steps"))
        if n >= 3 and rank == 1:
            text = ("the largest ", *of)
        elif n >= 3 and rank == n:
            text = ("the smallest ", *of)
        elif n >= 5 and rank in (2, 3):
            text = (f"the {ordinal(rank)}-largest ", *of)
        else:
            text = None
        if text:
            claim("step", "Rank", "modifier", [_phrase("modifier", *text)],
                  (f"The growth of the front at every {T} record, in per cent as shown" if t["multi"] else
                   f"The change at every {T} step, in per cent as shown"), (), "measure", 2 if rank == 1 else 5)

    if r.get("agent"):
        tools = "{agent} and {model}" if r.get("model") else "{agent}"
        claim("agent", "Agent and model", "modifier",
              [_phrase("modifier", f"with {tools}, as the submission declares")],
              "Declared in the submission: an agent the site knows and a published model id", (), "record", 6)

    if a:
        text = ("naming the record it replaced as its starting point" if a["is_previous_record"] else
                "naming their own earlier boundary as its starting point" if a["same_solver"] else
                "naming {parent_solver}'s boundary as its starting point")
        claim("parent", "Starting point", "modifier", [_phrase("modifier", text)],
              "The parent the submission names", [a["id"]], "record")

    if p and not t["multi"] and "largest_violation" in r and "largest_violation" in p:
        theirs = "the previous one" if p["same_solver"] else "{previous_solver}'s"
        if r["largest_violation"] <= 0 < p["largest_violation"]:
            text = f"Its boundary meets every constraint; {theirs} needed the tolerance"
        elif p["largest_violation"] <= 0 < r["largest_violation"]:
            text = f"Its boundary needs the tolerance; {theirs} did not"
        else:
            text = None
        if text:
            claim("margin", "Tolerance", "clause", [_phrase("clause", text)],
                  f"The largest normalised violation is {r['largest_violation']:g} here and "
                  f"{p['largest_violation']:g} on the record before it; up to {t['tolerance']:g} is within the "
                  "tolerance", [p["id"]], priority=3)
    return out


def request_claims(cl: list[dict]) -> list[dict]:
    """The claims as a model sees them: ids, roles and phrases with placeholders, nothing else."""
    return [{"id": c["id"], "role": c["role"], **({"attaches_to": c["attaches"]} if c["attaches"] else {}),
             "phrases": [p["text"] for p in c["phrases"]]} for c in cl]


def _fill(text: str, nm: dict[str, str]) -> str:
    for k, v in nm.items():
        text = text.replace(k, v or k)
    return text


def budget(model: str) -> int:
    """The words a note may have beside its label, so that the two add at most PAGE_WORDS to the page."""
    return PAGE_WORDS - len(label(model).split())


def words(structure: dict, nm: dict[str, str] | None = None) -> int:
    return sum(len(_fill(x["text"], nm or {}).split()) for x in structure["sentences"])


READING_ORDER = ("previous", "measure", "step", "agent")


def compose(cl: list[dict], nm: dict[str, str] | None = None, limit: int | None = None) -> dict:
    """The fixed rule: the record, then each claim in order of news value (priority) that still fits the page's
    budget: the change, a "largest" rank, the tolerance, the record it followed, any other rank, the agent. The
    first sentence reads record, predecessor, change, rank, agent; the tolerance is a second sentence."""
    by = {c["id"]: c for c in cl}
    limit = budget(COMPUTED) if limit is None else limit

    def build(ids):
        first = ["record"] + [k for k in READING_ORDER if k in ids]
        sentences = [{"text": ", ".join(by[k]["phrases"][0]["text"] for k in first) + ".", "claims": first}]
        if "margin" in ids:
            sentences.append({"text": by["margin"]["phrases"][0]["text"] + ".", "claims": ["margin"]})
        return {"sentences": sentences}

    chosen: list[str] = []
    for c in sorted((c for c in cl if c.get("priority")), key=lambda c: c["priority"]):
        if c["attaches"] not in (None, "record") and c["attaches"] not in chosen:
            continue
        if words(build(chosen + [c["id"]]), nm) <= limit:
            chosen.append(c["id"])
    return build(chosen)


# ---------------------------------------------------------------------------------------------- the checker
def _parse(body: str, cited: list[dict], strict: bool = True) -> list[tuple] | None:
    """body as one clause phrase and modifier phrases joined by JOINERS, using every cited claim exactly once, each
    modifier after the clause or the phrase it attaches to. Returns [(claim, phrase, joiner, capitalised)] or None.
    Without strict, roles and attachments are not checked."""
    ids = {c["id"] for c in cited}
    options = [(c, ph) for c in cited for ph in c["phrases"]]

    def go(pos: int, seq: list) -> list | None:
        if pos == len(body):
            return seq if {x[0]["id"] for x in seq} == ids else None
        starts = [(pos, "")] if not seq else [(pos + len(j), j) for j in JOINERS if body.startswith(j, pos)]
        for at, joiner in starts:
            for c, ph in options:
                if any(c["id"] == x[0]["id"] for x in seq):
                    continue
                if strict and (ph["role"] != "clause" if not seq else
                               ph["role"] != "modifier" or c["attaches"] not in (seq[0][0]["id"], seq[-1][0]["id"])):
                    continue
                text, cap = ph["text"], False
                if not seq and text[:1].islower() and body[at:at + 1].isupper():
                    text, cap = text[:1].upper() + text[1:], True
                if body.startswith(text, at):
                    found = go(at + len(text), seq + [(c, ph, joiner, cap)])
                    if found:
                        return found
        return None

    return go(0, [])


def check_reply(raw: str, cl: list[dict], nm: dict[str, str] | None = None, limit: int | None = None) -> dict:
    """The checker. Returns {"codes": [...], "sentences": [{"text", "claims"}]}: no codes means the note may be
    published. Each sentence must be built from the phrases of the claims it cites and nothing else, and the note
    must have at most `limit` words (by default what a computed note may have beside its label)."""
    limit = budget(COMPUTED) if limit is None else limit
    try:
        doc = json.loads(raw)
    except (TypeError, ValueError):
        return {"codes": ["not-json"], "sentences": []}
    sents = doc.get("sentences") if isinstance(doc, dict) and set(doc) == {"sentences"} else None
    if not isinstance(sents, list) or not all(
            isinstance(x, dict) and set(x) == {"text", "claims"} and isinstance(x["text"], str)
            and isinstance(x["claims"], list) and all(isinstance(i, str) for i in x["claims"]) for x in sents):
        return {"codes": ["bad-shape"], "sentences": []}
    by_id = {c["id"]: c for c in cl}
    codes: list[str] = []
    if not 1 <= len(sents) <= MAX_SENTENCES:
        codes.append("sentence-count")
    seen: set[str] = set()
    for n, x in enumerate(sents):
        if not set(x["claims"]) <= set(by_id):
            codes.append("unknown-claim")
            continue
        if seen & set(x["claims"]) or len(set(x["claims"])) != len(x["claims"]):
            codes.append("claim-reused")
        seen |= set(x["claims"])
        cited, text = [by_id[i] for i in x["claims"]], x["text"]
        ok = text.endswith(".") and bool(cited)
        parsed = _parse(text[:-1], cited) if ok else None
        if parsed is None:
            codes.append("wrong-attachment" if ok and _parse(text[:-1], cited, strict=False) else "unbound-words")
        elif n == 0 and parsed[0][0]["id"] != "record":
            codes.append("record-first")
    if words({"sentences": sents}, nm) > limit:
        codes.append("too-long")
    return {"codes": list(dict.fromkeys(codes)), "sentences": sents}


def _assemble(structure: dict | list, cl: list[dict], key: str) -> str:
    """A checked note with its placeholders, from each phrase's text or its annotated text."""
    sentences = structure["sentences"] if isinstance(structure, dict) else structure
    by_id = {c["id"]: c for c in cl}
    out = []
    for x in sentences:
        parts = _parse(x["text"][:-1], [by_id[i] for i in x["claims"]])
        out.append("".join(j + ((ph[key][:1].upper() + ph[key][1:]) if cap else ph[key])
                           for _, ph, j, cap in parts) + ".")
    return " ".join(out)


def render(structure: dict | list, cl: list[dict], nm: dict[str, str]) -> tuple[str, str]:
    """(text, annotated text) of a checked note, with the names filled in."""
    return _fill(_assemble(structure, cl, "text"), nm), _fill(_assemble(structure, cl, "annotated"), nm)


def _split(text: str, nm: dict[str, str], hd: dict[str, str]) -> list[dict]:
    """text as parts: {"text"} and, for a solver, {"text", "solver"} with the handle its page is under."""
    out: list[dict] = []
    pos = 0
    for m in PLACEHOLDER.finditer(text):
        k = m.group(0)
        out.append({"text": text[pos:m.start()]})
        out.append({"text": nm.get(k) or k, "solver": hd[k]} if hd.get(k) else {"text": nm.get(k) or k})
        pos = m.end()
    out.append({"text": text[pos:]})
    merged: list[dict] = []
    for x in out:
        if merged and "solver" not in x and "solver" not in merged[-1]:
            merged[-1] = {"text": merged[-1]["text"] + x["text"]}
        elif x["text"]:
            merged.append(x)
    return merged


def parts(structure: dict, cl: list[dict], sheet: dict) -> list[dict]:
    """The note as parts for a page, each solver's name a link to their page."""
    return _split(_assemble(structure, cl, "text"), names(sheet), handles(sheet))


def markdown(structure: dict, cl: list[dict], sheet: dict) -> str:
    """The annotated note for its file, each solver's name a Markdown link to their page on the site."""
    return "".join(f"[{x['text']}]({SITE_URL}/solver/{quote(x['solver'], safe=':')})" if "solver" in x else x["text"]
                   for x in _split(_assemble(structure, cl, "annotated"), names(sheet), handles(sheet)))


def plain(body: str) -> str:
    """A note file's body as text: no annotations, links as their text."""
    return re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", rep.strip_annotations(body))


def _used(structure: dict, cl: list[dict], nm: dict[str, str]) -> list[dict]:
    """The facts behind a checked note: each source once, with the phrases that rest on it as written and the
    records it names, each record named once."""
    by_id = {c["id"]: c for c in cl}
    rows: list[dict] = []
    named: set[str] = set()
    for x in structure["sentences"]:
        for c, ph, _, _ in _parse(x["text"][:-1], [by_id[i] for i in x["claims"]]):
            refs = [r for r in c["refs"] if r not in named]
            named.update(refs)
            row = next((r for r in rows if r["source"] == c["source"]), None)
            if row is None:
                rows.append({"label": c["label"], "phrases": [_fill(ph["text"], nm)], "source": c["source"],
                             "refs": refs})
            else:
                row["phrases"].append(_fill(ph["text"], nm))
                row["refs"] += refs
    return rows


# ---------------------------------------------------------------------------------------------- the optional model
SYSTEM = """You choose what the short note on a new record says. The note sits on the record's page, under its \
score, for plasma physicists and engineers.

You get claims about the record. Each claim was computed from the records and carries the exact phrases allowed \
for it. A phrase whose role is clause can start a sentence. A modifier phrase can follow the clause or the phrase \
of the claim named in attaches_to.

Tell what is new about this record in one or two sentences, the way an expert would put it in a news brief. Pick \
the claims that matter most. One sentence is better than two when there is little to say: never add a claim to \
fill space.

How to build a sentence:
- The first sentence starts with the phrase of the claim record. A second sentence starts with another clause.
- After the clause, add modifier phrases, each after ", " and right after the clause or phrase it attaches to.
- Copy every phrase exactly, placeholders such as {solver} included. Add no other word.
- End each sentence with a full stop. At most WORDS words in the whole note, counting a placeholder as one word.
- List in claims every claim the sentence uses. Use a claim once in the whole note.

A program checks every rule and publishes nothing that breaks one. Answer with JSON only: \
{"sentences": [{"text": "...", "claims": ["record", "..."]}]}"""


def system_prompt(limit: int) -> str:
    return SYSTEM.replace("WORDS", str(limit))


def user_message(cl: list[dict]) -> str:
    return "Claims:\n\n```json\n" + json.dumps(request_claims(cl), indent=1, ensure_ascii=False) + "\n```"


def retry_message(codes: list[str], limit: int) -> str:
    meaning = {**CODES, "too-long": f"the note has more than {limit} words"}
    return ("The checker refused this answer:\n" + "\n".join(f"- {c}: {meaning.get(c, c)}" for c in codes)
            + "\n\nAnswer again, keeping to every rule.")


class Reply(NamedTuple):
    text: str
    stop: str | None
    usage: dict


class ModelError(RuntimeError):
    """A failed model API call. code is safe for the run summary: api-<status>, api-unreachable or api-unanswered."""

    def __init__(self, message: str, code: str = "api-error"):
        super().__init__(message)
        self.code = code


class AnthropicClient:
    """One Messages API call per draft, answered as JSON in SCHEMA. Retries an overloaded or rate-limited answer up
    to twice, as the API's retry guidance says. Errors name the status and the API's message, never the key."""

    def __init__(self, key: str, model: str | None = None, url: str = API_URL, transport=None,
                 max_tokens: int = MAX_TOKENS, effort: str = "medium", thinking: str | None = None, pause=None):
        self._key, self.model, self.url, self.transport = key, model or MODEL, url, transport
        self.max_tokens, self.effort = max_tokens, effort
        self.pause = pause or (lambda seconds: time.sleep(seconds))
        # Claude Sonnet 5.5 thinks by default and refuses "disabled"; "between_tools" turns up-front thinking off.
        self.thinking = thinking if thinking is not None else (
            "between_tools" if self.model.startswith("claude-sonnet-5-5") else "")

    def body(self, system: str, messages: list[dict]) -> dict:
        # The system prompt is under the 512-token cache minimum, so it carries no cache_control.
        b = {"model": self.model, "max_tokens": self.max_tokens, "system": system, "messages": messages,
             "output_config": {"effort": self.effort, "format": {"type": "json_schema", "schema": SCHEMA}}}
        if self.thinking:
            b["thinking"] = {"type": self.thinking}
        return b

    def __call__(self, system: str, messages: list[dict]) -> Reply:
        import httpx

        headers = {"x-api-key": self._key, "anthropic-version": API_VERSION, "content-type": "application/json"}
        body = self.body(system, messages)
        for attempt in range(3):
            try:
                with httpx.Client(transport=self.transport, timeout=90) as c:
                    r = c.post(self.url, headers=headers, json=body)
            except httpx.HTTPError as err:
                if attempt == 2:
                    raise ModelError(f"could not reach the model API ({type(err).__name__})",
                                     "api-unreachable") from None
                self.pause(2 ** attempt)
                continue
            if r.status_code == 200:
                d = r.json()
                text = "".join(x.get("text", "") for x in d.get("content") or [] if x.get("type") == "text")
                return Reply(text.strip(), d.get("stop_reason"), d.get("usage") or {})
            try:
                err = r.json().get("error") or {}
            except ValueError:
                err = {}
            retry, wait = r.headers.get("x-should-retry"), r.headers.get("retry-after")
            again = retry == "true" or (retry != "false" and (r.status_code >= 500 or (r.status_code == 429 and wait)))
            if again and attempt < 2:
                self.pause(min(float(wait) if wait and wait.replace(".", "", 1).isdigit() else 2 ** attempt, 30))
                continue
            raise ModelError(f"the model API answered {r.status_code} {err.get('type', '')}: "
                             f"{str(err.get('message', ''))[:200]}", f"api-{r.status_code}")
        raise ModelError("the model API did not answer", "api-unanswered")


def cost(model: str, usage: dict) -> float:
    pin, pout = PRICES.get(model, PRICES["claude-sonnet-5-5"])
    return ((usage.get("input_tokens") or 0) * pin + (usage.get("output_tokens") or 0) * pout) / 1e6


def model_label(model: str) -> str:
    """claude-sonnet-5-5 -> Claude Sonnet 5.5; the stand-in of a dry run says what it is."""
    if model == STAND_IN:
        return "a test stand-in"
    mt = re.fullmatch(r"claude-([a-z]+)-(\d+)(?:-(\d+))?", model or "")
    return f"Claude {mt.group(1).title()} {mt.group(2)}{'.' + mt.group(3) if mt.group(3) else ''}" if mt else model


def label(model: str) -> str:
    if model == COMPUTED:
        return "Computed from the records"
    return f"Phrases computed from the records; chosen by {model_label(model)}"


# ---------------------------------------------------------------------------------------------- the ledger
def _ledger_file(repo, now: float):
    return repo.path / "notes" / "ledger" / f"{datetime.fromtimestamp(now, timezone.utc):%Y-%m-%d}.jsonl"


def _ledger(repo, now: float, **event) -> None:
    f = _ledger_file(repo, now)
    f.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with f.open("a") as fh:
        fh.write(json.dumps({"t": stamp, **event}, sort_keys=True) + "\n")


def ledger_events(repo) -> list[dict]:
    d = repo.path / "notes" / "ledger"
    out = []
    for f in sorted(d.glob("*.jsonl")) if d.is_dir() else []:
        for line in f.read_text().splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    return out


def calls_today(repo, now: float | None = None) -> int:
    f = _ledger_file(repo, now or time.time())
    return sum(1 for line in f.read_text().splitlines() if '"event": "call"' in line) if f.exists() else 0


def _commit(repo, paths: list[str], msg: str, now: float) -> None:
    from .repo import iso

    env = {"GIT_AUTHOR_NAME": NAME, "GIT_AUTHOR_EMAIL": EMAIL, "GIT_AUTHOR_DATE": iso(now),
           "GIT_COMMITTER_NAME": NAME, "GIT_COMMITTER_EMAIL": EMAIL, "GIT_COMMITTER_DATE": iso(now)}
    repo.git("add", "-A", "--", *paths)
    repo.git("commit", "-q", "-m", msg, "--", *paths, env=env)


# ---------------------------------------------------------------------------------------------- writing
def note_path(board: str, sid: str) -> str:
    return f"notes/{board}/{sid}.md"


def _note_files(repo) -> dict:
    d = repo.path / "notes"
    return {f.stem: f for f in sorted(d.glob("*/*.md"))} if d.is_dir() else {}


def read_note(f) -> tuple[dict, str]:
    """Front matter and body; `structure` is the checked JSON of the note, with placeholders."""
    meta, body = rep.parse(f.read_text(errors="replace"))
    try:
        meta["structure"] = json.loads(meta.get("structure") or "")
    except ValueError:
        meta["structure"] = None
    return meta, body.strip()


def _ask(repo, sid, client, cl, nm, h, now, daily_cap) -> tuple[str, list[str], dict | None, int]:
    """A model's choice of claims, through the ledger and the cap: (status, codes, structure, calls). status is
    written, refused, capped or failed; a failed call's code is the API error's."""
    limit = budget(getattr(client, "model", MODEL))
    messages = [{"role": "user", "content": user_message(cl)}]
    calls, codes, status, structure = 0, [], "refused", None
    try:
        for _ in range(ATTEMPTS):
            if calls_today(repo, now) >= daily_cap:
                if not calls:
                    status, codes = "capped", ["daily-cap"]
                break
            _ledger(repo, now, event="call", id=sid)
            calls += 1
            reply = client(system_prompt(limit), messages)
            result = check_reply(reply.text, cl, nm, limit)
            codes = result["codes"] + (["cut-off"] if reply.stop == "max_tokens" else []) + (
                ["refusal"] if reply.stop == "refusal" else [])
            if not codes:
                status, structure = "written", {"sentences": result["sentences"]}
                break
            if reply.stop == "refusal":
                break
            messages += [{"role": "assistant", "content": reply.text or "{}"},
                         {"role": "user", "content": retry_message(codes, limit)}]
    except ModelError as err:
        status, codes = "failed", [err.code]
    _ledger(repo, now, event="result", id=sid, status=status, codes=codes, calls=calls, facts=h)
    return status, codes, structure, calls


def _fallback(status: str, codes: list[str]) -> str:
    """Why the fixed rule wrote a note on the model path, as one code."""
    if status == "failed":
        return codes[0]
    if status == "capped":
        return "daily-cap"
    return "refusal" if "refusal" in codes else "refused"


def write(repo, sid: str, client=None, es: list[dict] | None = None, now: float | None = None,
          daily_cap: int = DAILY_CAP, fallback: str | None = None) -> dict:
    """Write, rewrite or remove the note on one record, without committing. Without a client the fixed rule
    chooses the claims; with one, the model does, and when it cannot the fixed rule writes the note. fallback says
    why the fixed rule writes it without asking (the API failed earlier in the run)."""
    now = now or time.time()
    es = es if es is not None else entries(repo)
    sheet = fact_sheet(es, sid)
    existing = _note_files(repo).get(sid)
    if sheet is None:
        if existing is None:
            return {"id": sid, "status": "skipped", "codes": ["not-a-record"], "calls": 0}
        existing.unlink()
        return {"id": sid, "status": "removed", "codes": [], "calls": 0, "file": str(existing.relative_to(repo.path))}
    board, h = sheet["track"]["id"], sheet_hash(sheet)
    if existing is not None and read_note(existing)[0].get("facts_sha256") == h:
        return {"id": sid, "status": "skipped", "codes": ["current"], "calls": 0}
    cl, nm = claims(sheet), names(sheet)
    model, calls, codes, structure = COMPUTED, 0, [], None
    if client is not None:
        status, codes, structure, calls = _ask(repo, sid, client, cl, nm, h, now, daily_cap)
        if structure is not None:
            model = getattr(client, "model", MODEL)
        else:
            fallback = _fallback(status, codes)
    if structure is None:
        structure = compose(cl, nm)
        bad = check_reply(json.dumps(structure), cl, nm)["codes"]
        if bad:  # the audit keeps this from happening; a note that does not pass is never written
            return {"id": sid, "status": "refused", "codes": bad, "calls": calls}
    stamp = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    f = repo.path / note_path(board, sid)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(f"---\nsubmission: {sid}\ntrack: {board}\nmodel: {model}\n"
                 + (f"fallback: {fallback}\n" if fallback else "")
                 + f"generated_at: {stamp}\nfacts_sha256: {h}\nchecker: {CHECKER}\ncalls: {calls}\nstructure: "
                 f"{json.dumps(structure, ensure_ascii=False, separators=(',', ':'))}\n---\n\n"
                 f"{markdown(structure, cl, sheet)}\n")
    out = {"id": sid, "status": "written", "codes": codes, "calls": calls, "model": model,
           "file": note_path(board, sid), "facts_sha256": h}
    if fallback:
        out["fallback"] = fallback
    return out


def write_many(repo, ids: list[str], client=None, daily_cap: int = DAILY_CAP, now: float | None = None) -> list[dict]:
    """write() for each record, then one commit for the notes and, when a model was asked, one for its ledger.
    After the model API fails, the run makes no more calls: the fixed rule writes the rest."""
    now = now or time.time()
    es = entries(repo)
    out: list[dict] = []
    down = None
    try:
        for sid in ids:
            o = write(repo, sid, None if down else client, es=es, now=now, daily_cap=daily_cap, fallback=down)
            if client is not None and str(o.get("fallback", "")).startswith("api-"):
                down = o["fallback"]
            out.append(o)
    finally:
        done = [o for o in out if o["status"] in ("written", "removed")]
        if done:
            models = sorted({o.get("model") for o in done if o.get("model") not in (None, COMPUTED, STAND_IN)})
            n_w, n_r = sum(o["status"] == "written" for o in done), sum(o["status"] == "removed" for o in done)
            title = "Notes: " + ", ".join(x for x in (f"{n_w} written" if n_w else "", f"{n_r} removed" if n_r else "")
                                          if x)
            lines = [f"{o['status'].title()}: {o['id']}" + (f", {_chooser(o)}" if o["status"] == "written" else "")
                     + (f" ({o['fallback']})" if o.get("fallback") else "") for o in done]
            body = "Phrases computed from the records.\n\n" + "\n".join(lines)
            trailers = [("Checker", CHECKER)] + [("Co-Authored-By", f"{m} <agents@ignition.cafe>") for m in models]
            _commit(repo, [o["file"] for o in done], f"{title}\n\n{body}\n\n"
                    + "\n".join(fields.trailer(k, v) for k, v in trailers), now)
        if repo.git("status", "--porcelain", "--", "notes/ledger").strip():
            n = calls_today(repo, now)
            _commit(repo, ["notes/ledger"], f"Notes ledger: {n} model call{'' if n == 1 else 's'} on "
                                            f"{datetime.fromtimestamp(now, timezone.utc):%Y-%m-%d}", now)
    return out


def _chooser(o: dict) -> str:
    m = o.get("model") or COMPUTED
    return "fixed rule" if m == COMPUTED else model_label(m)


def pending(repo, now: float | None = None, es: list[dict] | None = None) -> list[str]:
    """What a run should do, oldest first: every public record without a note or whose note's facts changed (a
    re-run or a later import can make a record, or change one), then every note whose submission is no longer a
    record."""
    es = es if es is not None else entries(repo)
    notes = _note_files(repo)
    todo, gone = [], [sid for sid in notes if fact_sheet(es, sid) is None]
    for e in es:
        if not (e["derived"].get("record") and _public(e)):
            continue
        sid = e["meta"]["id"]
        sheet = fact_sheet(es, sid)
        if sheet is None:
            continue
        if sid in notes and read_note(notes[sid])[0].get("facts_sha256") == sheet_hash(sheet):
            continue
        todo.append(sid)
    return todo + gone


# ---------------------------------------------------------------------------------------------- reading
def load(repo, es: list[dict] | None = None) -> dict[str, dict]:
    """Every committed note, checked again against the claims computed now, by submission id."""
    files = _note_files(repo)
    if not files:
        return {}
    es = es if es is not None else entries(repo)
    out = {}
    for sid, f in files.items():
        meta, _ = read_note(f)
        if not fields.SUBMISSION.fullmatch(sid) or meta.get("submission", sid) != sid:
            continue
        sheet = fact_sheet(es, sid)
        model = meta.get("model", "")
        n = {"submission": sid, "board": f.parent.name, "model": model,
             "file": str(f.relative_to(repo.path)), "generated_at": meta.get("generated_at"),
             "facts_sha256": meta.get("facts_sha256"), "checker": meta.get("checker"), "ok": False, "codes": [],
             "text": "", "parts": [], "facts": [], "sheet": sheet,
             "facts_current": bool(sheet) and sheet_hash(sheet) == meta.get("facts_sha256")}
        out[sid] = n
        if sheet is None or not isinstance(meta["structure"], dict):
            n["codes"] = ["not-a-record" if sheet is None else "bad-shape"]
            continue
        cl, nm = claims(sheet), names(sheet)
        n["codes"] = check_reply(json.dumps(meta["structure"]), cl, nm, budget(model))["codes"]
        if n["codes"]:
            continue
        text, annotated = render(meta["structure"], cl, nm)
        if rep.check_numbers(annotated, {"facts": sheet}):
            n["codes"] = ["number-mismatch"]
            continue
        n.update(text=text, ok=True, parts=parts(meta["structure"], cl, sheet), facts=_used(meta["structure"], cl, nm))
    return out


_snapshots: dict[str, dict] = {}  # by records path: {"head", "notes", "checked"}
_refreshing: dict[str, threading.Lock] = {}


def _head(repo) -> str:
    try:
        return repo.git("rev-parse", "HEAD").strip()
    except RuntimeError:
        return ""


def _load_elsewhere(repo) -> dict[str, dict]:
    """load() in a child process at the lowest priority. Reading every submission takes seconds of CPU; in a thread
    of the server it would hold the interpreter lock that every page needs, and at normal priority it would compete
    with the pages for the processor."""
    root = Path(__file__).resolve().parent.parent
    code = ("import json, os, sys; os.nice(19); sys.path.insert(0, sys.argv[1]); from arena import record_notes as rn; "
            "from arena.repo import RecordsRepo; json.dump(rn.load(RecordsRepo(sys.argv[2])), sys.stdout)")
    p = subprocess.run([sys.executable, "-I", "-c", code, str(root), str(repo.path)], cwd=root, capture_output=True,
                       text=True, timeout=600)
    if p.returncode:
        raise RuntimeError(p.stderr.strip()[-500:])
    return json.loads(p.stdout)


def refresh(repo, elsewhere: bool = False) -> dict[str, dict]:
    """Load every note now and make it what pages show: at start, and in the background (in a child process) when
    the records move. Never in a request."""
    head = _head(repo)  # before loading: a move during the load is seen at the next check
    notes = _load_elsewhere(repo) if elsewhere else load(repo)
    _snapshots[str(repo.path)] = {"head": head, "notes": notes, "checked": time.time()}
    return notes


def _refresh_in_background(repo) -> None:
    lock = _refreshing.setdefault(str(repo.path), threading.Lock())
    if not lock.acquire(blocking=False):
        return

    def run():
        try:
            refresh(repo, elsewhere=True)
        except Exception as err:  # the last snapshot stays, and the next check, CHECK_EVERY seconds on, tries again
            print(f"record notes: refresh failed: {type(err).__name__}: {err}", file=sys.stderr)
            _snapshots.setdefault(str(repo.path), {"head": None, "notes": {}})["checked"] = time.time()
        finally:
            lock.release()

    threading.Thread(target=run, name="record-notes-refresh", daemon=True).start()


def current(repo) -> dict[str, dict]:
    """The notes pages show: the last snapshot, at once. At most every CHECK_EVERY seconds it looks at the records'
    HEAD; when that moved, a refresh starts in the background and pages keep the snapshot until it is done."""
    snap = _snapshots.get(str(repo.path))
    if snap is None:
        _refresh_in_background(repo)
        return {}
    now = time.time()
    if now - snap["checked"] >= CHECK_EVERY:
        snap["checked"] = now
        if _head(repo) != snap["head"]:
            _refresh_in_background(repo)
    return snap["notes"]


def public_note(repo, sid: str) -> dict | None:
    """The fields a page shows for a note that passes the check now, or None."""
    n = current(repo).get(sid)
    if not n or not n["ok"]:
        return None
    web = repo.web_url
    return {"submission": sid, "board": n["board"], "text": n["text"], "parts": n["parts"], "model": n["model"],
            "label": label(n["model"]), "generated_at": n["generated_at"], "facts": n["facts"],
            "facts_url": f"/api/notes/{sid}.json", "file_url": repo.web_link(n["file"]),
            "history_url": f"{web}/commits/main/{n['file']}" if web else None}


# ---------------------------------------------------------------------------------------------- the audit
def _front_points(e: dict, board) -> list[tuple[float, float]]:
    """A set's feasible points, with Ignition's re-run in place of an imported point where it finished."""
    ov = e.get("rerun_overrides") or {}
    if e["objectives"] is not None:
        out = []
        for x, y, f, i in e["objectives"]:
            if int(i) in ov:
                if ov[int(i)][3]:
                    out.append((ov[int(i)][0], ov[int(i)][1]))
            elif f <= board.tolerance:
                out.append((float(x), float(y)))
        return out
    return [tuple(map(float, r["point"])) for r in e["receipt"].get("results") or [] if r.get("feasible")]


def _rank_word(this: float | None, earlier: list[float]) -> str | None:
    """What the rank rule may say of a per cent among the earlier ones as shown, worked out from the numbers."""
    if this is None or this in earlier:
        return None
    n, rank = len(earlier) + 1, 1 + sum(x > this for x in earlier)
    if n >= 3 and rank == 1:
        return "largest"
    if n >= 3 and rank == n:
        return "smallest"
    return f"{ordinal(rank)}-largest" if n >= 5 and rank in (2, 3) else None


def audit(repo) -> dict:
    """Every public record's computed note, checked against facts worked out again a second way: the S3 fronts and
    their growth rebuilt from the points, the shown change against the true one, the rank against the per cents
    shown on every earlier record of the track; and the page's word budget and the names."""
    es = entries(repo)
    problems: list[str] = []
    fronts: dict[str, list] = {}
    shown: dict[str, list[float]] = {}
    n = 0
    for e in es:
        b = BOARDS.get(e["meta"]["board"])
        growth = new_points = None
        if b and b.multi and e["receipt"].get("status") == "accepted":
            base = fronts.get(b.id, [])
            pts = set(_front_points(e, b))
            merged = pareto.front(base + list(pts))
            new_points = len({p for p in pts if p in set(merged) and p not in set(base)})
            before = pareto.hypervolume(base)
            growth = 100 * (pareto.hypervolume(merged) - before) / before if before else None
            fronts[b.id] = merged
        sid = e["meta"]["id"]
        sheet = fact_sheet(es, sid)
        if sheet is None:
            continue
        n += 1
        cl, nm = claims(sheet), names(sheet)
        by = {c["id"]: c for c in cl}
        structure = compose(cl, nm)
        if check_reply(json.dumps(structure), cl, nm)["codes"]:
            problems.append(f"{sid}: the computed note does not pass the checker")
        text = render(structure, cl, nm)[0]
        if len(text.split()) + len(label(COMPUTED).split()) > PAGE_WORDS:
            problems.append(f"{sid}: the note and its label have more than {PAGE_WORDS} words")
        r, p = sheet["record"], sheet["previous"]
        for who in (r, p or {}, sheet.get("parent") or {}):
            if who and who["solver"] != who["id"] and not NAME_SHAPE.fullmatch(who["solver"]):
                problems.append(f"{sid}: {who['solver']!r} is used as a name")
        if b.multi and r.get("front_new", 0) != new_points:
            problems.append(f"{sid}: {r.get('front_new')} new front points, the fronts give {new_points}")
        true = None
        if p:
            true = growth if b.multi else (100 * abs(r["measure"] - p["measure"]) / abs(p["measure"])
                                           if r.get("measure") is not None and p.get("measure") else None)
        if "measure" in by and p and true:
            m = re.search(r"by ([\d.]+)%", by["measure"]["phrases"][0]["text"])
            if m is None or abs(float(m.group(1)) - true) > 0.06 * true:
                problems.append(f"{sid}: the per cent shown is more than 6% off {true:.4g}")
            if not b.multi:
                d = len(by["measure"]["phrases"][0]["text"].rsplit(".", 1)[1])
                step = r["measure"] - p["measure"]
                if abs((round(r["measure"], d) - round(p["measure"], d)) - step) > 0.1 * abs(step):
                    problems.append(f"{sid}: the shown change is more than 10% off the true one")
        series = shown.setdefault(b.id, [])
        this = _shown_percent(true) if p else None
        expect = _rank_word(this, series) if "measure" in by else None
        phrase = by["step"]["phrases"][0]["text"] if "step" in by else ""
        m = re.match(r"the (\S+) (?:growth )?of the (\S+)", phrase)
        got = m.group(1) if m else None
        if got != expect or (m and m.group(2) not in (NUMBER_WORDS[len(series) + 1:len(series) + 2]
                                                       + [str(len(series) + 1)])):
            problems.append(f"{sid}: the rank says {phrase!r}; the shown per cents give {expect} of "
                            f"{len(series) + 1}")
        if this is not None:
            series.append(this)
        if "previous" in by and not by["previous"]["phrases"][0]["text"].endswith(" record"):
            problems.append(f"{sid}: the predecessor is not called a record")
        if b.multi and any(" step" in ph["text"] for c in cl for ph in c["phrases"]):
            problems.append(f"{sid}: an S3 phrase says step")
        if r.get("model") and r["model"] not in MODELS:
            problems.append(f"{sid}: model {r['model']!r} is not a published id")
    return {"records": n, "problems": problems}


# ---------------------------------------------------------------------------------------------- command line
def write_summary(out: list[dict], path: str | None) -> None:
    """A table for the run summary: ids, results, who chose, calls and codes, and why the fixed rule wrote any note on
    the model path. Never a draft: the summary renders Markdown."""
    if not path:
        return
    rows, why = [], {}
    for o in out:
        if not fields.SUBMISSION.fullmatch(o["id"]):
            continue
        codes = list(dict.fromkeys(([o["fallback"]] if o.get("fallback") else []) + list(o.get("codes") or [])))
        codes = [c for c in codes if re.fullmatch(r"[a-z0-9-]+", c)]
        rows.append(f"| {o['id']} | {o['status']} | {_chooser(o) if o['status'] == 'written' else ''} | "
                    f"{o.get('calls', 0)} | {' '.join(codes)} |")
        if o.get("fallback"):
            key = "api" if o["fallback"].startswith("api-") else o["fallback"]
            why.setdefault(key, []).append(o["id"])
    lines = [f"The fixed rule wrote {len(ids)} note{'' if len(ids) == 1 else 's'} because {FALLBACK[k]}."
             for k, ids in why.items() if k in FALLBACK]
    with open(path, "a") as fh:
        fh.write("### Record notes\n\n" + "".join(x + "\n" for x in lines) + ("\n" if lines else "")
                 + "| Submission | Result | Chosen by | Model calls | Codes |\n|---|---|---|---:|---|\n"
                 + "\n".join(rows) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser(prog="arena.record_notes")
    ap.add_argument("cmd", choices=["sheet", "pending", "write", "check", "audit"])
    ap.add_argument("--repo", default=os.environ.get("ARENA_REPO", "records"))
    ap.add_argument("--id")
    ap.add_argument("--pending", action="store_true", help="every record without a current note, and former records")
    ap.add_argument("--chooser", choices=[COMPUTED, "model"], default=os.environ.get("IGN_NOTES_CHOOSER") or COMPUTED)
    ap.add_argument("--model", default=MODEL)
    ap.add_argument("--daily-cap", type=int, default=int(os.environ.get("IGN_NOTES_DAILY_CAP") or DAILY_CAP))
    ap.add_argument("--summary", help="append a table of results and error codes to this file")
    a = ap.parse_args()
    from .repo import RecordsRepo

    if a.id and not fields.SUBMISSION.fullmatch(a.id):
        raise SystemExit(f"not a submission id: {a.id!r}; use one such as S-0123456789ab or hf-0123456789ab")
    repo = RecordsRepo(a.repo)
    if a.cmd == "sheet":
        if not a.id:
            raise SystemExit("sheet needs --id")
        sheet = fact_sheet(entries(repo), a.id)
        if sheet is None:
            raise SystemExit(f"{a.id} is not a public record, so it gets no note")
        cl, nm = claims(sheet), names(sheet)
        print(json.dumps({"facts_sha256": sheet_hash(sheet), "facts": sheet, "claims": cl,
                          "note": render(compose(cl, nm), cl, nm)[0], "endpoint": API_URL, "anthropic-version": API_VERSION,
                          "request": AnthropicClient("", a.model).body(system_prompt(budget(a.model)), [
                              {"role": "user", "content": user_message(cl)}])},
                         indent=1, ensure_ascii=False))
    elif a.cmd == "pending":
        print(json.dumps(pending(repo)))
    elif a.cmd == "check":
        notes = load(repo)
        bad = {sid: n["codes"] for sid, n in notes.items() if not n["ok"]}
        print(json.dumps({"notes": len(notes), "withheld": bad}, indent=1))
        if bad:
            raise SystemExit(1)
    elif a.cmd == "audit":
        report = audit(repo)
        print(json.dumps(report, indent=1))
        if report["problems"]:
            raise SystemExit(1)
    else:
        if not (a.id or a.pending):
            raise SystemExit("write needs --id or --pending")
        client = None
        if a.chooser == "model":
            key = os.environ.get("ANTHROPIC_API_KEY", "")
            if key:
                client = AnthropicClient(key, a.model)
            else:
                print("No ANTHROPIC_API_KEY: the fixed rule chooses the claims.", file=sys.stderr)
        ids = [a.id] if a.id else pending(repo)
        out: list[dict] = []
        try:
            out = write_many(repo, ids, client, daily_cap=a.daily_cap)
        finally:
            write_summary(out, a.summary)
        print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
