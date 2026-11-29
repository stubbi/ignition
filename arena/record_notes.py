"""Notes on new records, computed from the records.

For each record, `claims` computes what the records support about it, each claim with its exact phrases: the record
and its number on the track; the change in the track's measure, in per cent and to a precision that shows the step
(L∇B, the maximum elongation, or the new points on the S3 community front and the growth of its hypervolume); the
record it followed and how long after; where the step ranks among the track's steps, when that is worth saying; the
agent and model the submitter declared (a known agent and a known model id only); the starting point the submitter
named; and whether it needs the tolerance its predecessor did not, or the reverse. Where the score comes from is
the page's pill, so no note says it.

The fixed rule (`compose`) writes one sentence: the record, the record it followed, the change, the step's rank and
the declared agent, in that order, dropping the agent, then the rank, then the predecessor while the sentence is
longer than 25 words; and a second sentence when the tolerance changed. The note is labelled "Computed from the
records". It needs no key.

A model can choose the claims instead (`--chooser model`, off by default). It sees only the claims, with names as
placeholders, and answers in JSON (output_config.format); the checker accepts a sentence only if it is a clause
phrase followed by modifier phrases of that clause joined by ", ", so the model writes no word of its own. Its notes
are labelled "Claims chosen by <model>; every word computed from the records". Every model call is written to
notes/ledger/<date>.jsonl before it is made; the daily cap and the refusal limit read it.

Notes are committed by "Ignition notes" to notes/<track>/<id>.md, with their structure, chooser and fact-sheet hash,
and numbers annotated as in the reports, so arena.reports.check_numbers re-checks them. The site shows a note only
while it still parses against the claims computed now; `pending` rewrites it when its facts change and removes it
when its submission is no longer a record.

    python -m arena.record_notes sheet   --repo R --id ID                    # sheet, claims, note and model request
    python -m arena.record_notes pending --repo R [--base SHA] [--all]
    python -m arena.record_notes write   --repo R (--id ID | --pending | --all) [--chooser computed|model]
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
import sys
import time
from datetime import datetime, timezone
from typing import NamedTuple

from . import aliases, fields, pareto
from . import reports as rep
from .boards import BOARDS

CHECKER = 3  # bump when the checker accepts or refuses differently; a note records the version it passed
SHEET = 3
MAX_SENTENCES, MAX_SENTENCE_WORDS = 2, 25
ATTEMPTS = 2  # a model's draft and one retry with the checker's error codes
MAX_REFUSALS = 3  # model refusals per record and fact sheet; new facts start the count again
NAME, EMAIL = "Ignition notes", "notes@ignition.cafe"
COMPUTED, STAND_IN = "computed", "stand-in"
MODEL = os.environ.get("IGN_NOTES_MODEL") or "claude-sonnet-5-5"
API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2026-10-21"  # this version refuses temperature, top_p and top_k, so the request sends none
MAX_TOKENS = 400  # two sentences of JSON are about 120 tokens; without up-front thinking nothing else counts
DAILY_CAP = 20  # model calls per UTC day, from notes/ledger/<date>.jsonl
WORKFLOW = ".github/workflows/record-notes.yml"  # records added after this file are new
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
    "sentence-too-long": f"a sentence has more than {MAX_SENTENCE_WORDS} words",
    "cut-off": "the reply was cut off at the token limit",
    "refusal": "the model declined",
}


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


def _name(handle: str) -> str:
    return fields.line(aliases.label(handle), 60) or "an unnamed solver"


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


def _tied(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-9 * max(abs(a), abs(b), 1e-12)


def fact_sheet(es: list[dict], sid: str) -> dict | None:
    """What the records say about one public record, as of the moment it landed, or None if sid is not one.
    Names are the only text in it that a submitter chose, and they never reach a model."""
    k = next((i for i, e in enumerate(es) if e["meta"]["id"] == sid), None)
    if k is None:
        return None
    e = es[k]
    m, b = e["meta"], BOARDS.get(e["meta"]["board"])
    if b is None or not e["derived"].get("record") or not _public(e):
        return None
    from . import problems

    before = [x for x in es[:k] if x["meta"]["board"] == b.id and x["derived"].get("record") and _public(x)]
    rec = {"id": sid, "date": _day(m["created"]), "solver": _name(m["handle"]), "number": len(before) + 1,
           **_value(e, b)}
    if m.get("source") != "hf":
        rec["agent"] = AGENTS.get(str(m.get("agent") or "").lower())
        rec["model"] = m.get("model") if m.get("model") in MODELS else None
    if b.multi:
        rec["front_new"] = e["derived"].get("front_new", 0)
    elif isinstance(e["payload"], dict):
        rec["field_periods"] = e["payload"].get("n_field_periods")
    sheet = {"sheet": SHEET, "track": {"id": b.id, "name": problems.track_label(b.id), "multi": b.multi,
                                       "tolerance": b.tolerance},
             "record": rec, "previous": None, "step": None, "parent": None}
    prev = before[-1] if before else None
    if prev is not None:
        pm = prev["meta"]
        dt = m["created"] - pm["created"]
        pv = {"id": pm["id"], "date": _day(pm["created"]), "solver": _name(pm["handle"]),
              "same_solver": aliases.key(pm["handle"]) == aliases.key(m["handle"]), **_value(prev, b)}
        if dt < 36 * 3600:
            pv["hours_before"] = int(round(dt / 3600))
        else:
            pv["days_before"] = int(round(dt / 86400))
        sheet["previous"] = pv
        if b.multi:
            gain = e["derived"]["credit"]
            rec["change_percent"] = _r(100 * gain / pv["value"]) if pv.get("value") else None
        else:
            gain = rec["value"] - pv["value"]
            if rec.get("measure") is not None and pv.get("measure"):
                rec["change_percent"] = _r(100 * abs(rec["measure"] - pv["measure"]) / abs(pv["measure"]))
        earlier = [(x["derived"]["credit"] if b.multi else _value(x, b)["value"] - _value(before[i - 1], b)["value"])
                   for i, x in enumerate(before) if i > 0]
        sheet["step"] = {"gain": _r(gain), "steps": len(earlier) + 1, "rank": 1 + sum(g > gain and not _tied(g, gain)
                                                                                  for g in earlier),
                         "tied": any(_tied(g, gain) for g in earlier)}
    parent = next((x for x in es[:k] if x["meta"]["id"] == m.get("parent")), None) if m.get("parent") else None
    if parent is not None and _public(parent):
        sheet["parent"] = {"id": parent["meta"]["id"], "solver": _name(parent["meta"]["handle"]),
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


# ---------------------------------------------------------------------------------------------- claims
def _num(path: str, value, fmt: str) -> tuple:
    return (path, value, fmt)


def _phrase(role: str, *parts) -> dict:
    text = "".join(p if isinstance(p, str) else format(p[1], p[2]) for p in parts)
    ann = "".join(p if isinstance(p, str) else f"{format(p[1], p[2])}<!--=facts.{p[0]}:{p[2]}-->" for p in parts)
    return {"role": role, "text": text, "annotated": ann}


def _count(path: str, n: int):
    """A count up to twelve as a word, a larger one as an annotated number."""
    return NUMBER_WORDS[n] if 0 <= n < len(NUMBER_WORDS) else _num(path, n, "d")


def _ordinal(path: str, n: int) -> tuple:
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


def claims(sheet: dict) -> list[dict]:
    """What can be said about the record, each claim with its exact phrases. A clause can start a sentence; a
    modifier can follow the clause named in attaches. Every number comes from the sheet."""
    t, r, p, s, a = sheet["track"], sheet["record"], sheet.get("previous"), sheet.get("step"), sheet.get("parent")
    T, out = t["name"], []

    def claim(cid, label, role, phrases, source, refs=(), attaches=None):
        out.append({"id": cid, "kind": cid, "label": label, "role": role, "attaches": attaches,
                    "phrases": phrases, "source": source, "refs": list(refs)})

    claim("record", "Record", "clause",
          [_phrase("clause", "{solver} set the ", *_ordinal("record.number", r["number"]), f" {T} record")],
          f"Counted from the {T} records in the order they landed")

    if p:
        if "hours_before" in p:
            h = p["hours_before"]
            gap = ("less than an hour",) if h < 1 else ("an hour",) if h == 1 else (
                _count("previous.hours_before", h), " hours")
        else:
            gap = (_count("previous.days_before", p["days_before"]), " days")
        what = "step" if t["multi"] else "record"
        whose = f" after their previous {what}" if p["same_solver"] else f" after {{previous_solver}}'s {what}"
        claim("previous", "Previous record", "modifier", [_phrase("modifier", *gap, whose)],
              f"The {T} record before it, set on {p['date']}", [p["id"]], "record")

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
                    f"This record's {quantity.removeprefix('the ')} against the previous record's", [p["id"]], "record")
        elif not p:
            what = "with L∇B at " if quantity == "L∇B" else "with a maximum elongation of "
            claim("measure", "Measure", "modifier", [_phrase("modifier", what,
                                                             _num("record.measure", r["measure"], f".{d0}f"))],
                  f"This record's {quantity.removeprefix('the ')}", (), "record")
    if t["multi"] and r.get("front_new"):
        n = r["front_new"]
        pts = (_count("record.front_new", n), " new point" + ("" if n == 1 else "s"))
        if p and pct:
            phrase = _phrase("modifier", "adding ", *pts, " to the community front, which grew by ",
                             _percent("record.change_percent", pct), "%")
        else:
            phrase = _phrase("modifier", "putting ", *pts, " on the community front")
        claim("measure", "Change", "modifier", [phrase],
              "This submission's points on the community front, against the front before it landed", (), "record")

    if s and not s["tied"]:
        n, rank = s["steps"], s["rank"]
        if n >= 3 and rank == 1:
            text = ("the largest of the ", _count("step.steps", n), f" steps on {T}")
        elif n >= 3 and rank == n:
            text = ("the smallest of the ", _count("step.steps", n), f" steps on {T}")
        elif n >= 5 and rank in (2, 3):
            text = ("the ", *_ordinal("step.rank", rank), "-largest of the ", _count("step.steps", n), f" steps on {T}")
        else:
            text = None
        if text:
            claim("step", "Rank of the step", "modifier", [_phrase("modifier", *text)],
                  f"This step against every earlier step of the {T} record", (), "record")

    if r.get("agent"):
        tools = "{agent} and {model}" if r.get("model") else "{agent}"
        claim("agent", "Agent and model", "modifier", [_phrase("modifier", f"with {tools}, as {{solver}} declared")],
              "Declared in the submission: an agent the site knows and a published model id", (), "record")

    if a:
        text = ("naming the record it replaced as its starting point" if a["is_previous_record"] else
                "naming their own earlier boundary as its starting point" if a["same_solver"] else
                "naming {parent_solver}'s boundary as its starting point")
        claim("parent", "Starting point", "modifier", [_phrase("modifier", text)],
              "The parent the submission names", [a["id"]], "record")

    if p and not t["multi"] and "largest_violation" in r and "largest_violation" in p:
        tol = _num("track.tolerance", t["tolerance"], "g")
        whose = "their previous boundary" if p["same_solver"] else "{previous_solver}'s boundary"
        if r["largest_violation"] <= 0 < p["largest_violation"]:
            text = ("It meets every constraint without the ", tol, f" tolerance, which {whose} needed")
        elif p["largest_violation"] <= 0 < r["largest_violation"]:
            text = ("It needs the ", tol, f" tolerance, which {whose} did not")
        else:
            text = None
        if text:
            claim("margin", "Tolerance", "clause", [_phrase("clause", *text)],
                  "The largest normalised violation of this record and of the previous one", [p["id"]])
    return out


def request_claims(cl: list[dict]) -> list[dict]:
    """The claims as a model sees them: ids, roles and phrases with placeholders, nothing else."""
    return [{"id": c["id"], "role": c["role"], **({"attaches_to": c["attaches"]} if c["attaches"] else {}),
             "phrases": [p["text"] for p in c["phrases"]]} for c in cl]


def _fill(text: str, nm: dict[str, str]) -> str:
    for k, v in nm.items():
        text = text.replace(k, v or k)
    return text


def compose(cl: list[dict], nm: dict[str, str] | None = None) -> dict:
    """The fixed rule: the record, the record it followed, the change, the step's rank and the declared agent, in
    that order, dropping the agent, then the rank, then the predecessor while the sentence has more than 25 words;
    then the tolerance, when it changed, as a second sentence."""
    by = {c["id"]: c for c in cl}
    ids = [k for k in ("record", "previous", "measure", "step", "agent") if k in by]

    def text(ks):
        return ", ".join(by[k]["phrases"][0]["text"] for k in ks) + "."

    for drop in ("agent", "step", "previous"):
        if len(_fill(text(ids), nm or {}).split()) <= MAX_SENTENCE_WORDS:
            break
        ids = [k for k in ids if k != drop]
    sentences = [{"text": text(ids), "claims": ids}]
    if "margin" in by:
        sentences.append({"text": text(["margin"]), "claims": ["margin"]})
    return {"sentences": sentences}


# ---------------------------------------------------------------------------------------------- the checker
def _parse(body: str, cited: list[dict], strict: bool = True) -> list[tuple] | None:
    """body as one clause phrase and modifier phrases joined by JOINERS, using every cited claim exactly once.
    Returns [(claim, phrase, joiner, capitalised)] or None. Without strict, roles and attachments are not checked."""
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
                               ph["role"] != "modifier" or c["attaches"] != seq[0][0]["id"]):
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


def check_reply(raw: str, cl: list[dict], nm: dict[str, str] | None = None) -> dict:
    """The checker. Returns {"codes": [...], "sentences": [{"text", "claims"}]}: no codes means the note may be
    published. Each sentence must be built from the phrases of the claims it cites and nothing else."""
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
        if len(_fill(text, nm or {}).split()) > MAX_SENTENCE_WORDS:
            codes.append("sentence-too-long")
    return {"codes": list(dict.fromkeys(codes)), "sentences": sents}


def render(structure: dict | list, cl: list[dict], nm: dict[str, str]) -> tuple[str, str]:
    """(text, annotated text) of a checked note, with the names filled in."""
    sentences = structure["sentences"] if isinstance(structure, dict) else structure
    by_id = {c["id"]: c for c in cl}
    plain, ann = [], []
    for x in sentences:
        parts = _parse(x["text"][:-1], [by_id[i] for i in x["claims"]])
        for out, key in ((plain, "text"), (ann, "annotated")):
            s = "".join(j + ((ph[key][:1].upper() + ph[key][1:]) if cap else ph[key]) for _, ph, j, cap in parts)
            out.append(_fill(s, nm) + ".")
    return " ".join(plain), " ".join(ann)


def _used(structure: dict, cl: list[dict], nm: dict[str, str]) -> list[dict]:
    """Each phrase of a checked note as written, with its claim's source: the facts behind the note."""
    by_id = {c["id"]: c for c in cl}
    rows = []
    for x in structure["sentences"]:
        for c, ph, _, _ in _parse(x["text"][:-1], [by_id[i] for i in x["claims"]]):
            rows.append({"kind": c["kind"], "label": c["label"], "text": _fill(ph["text"], nm), "source": c["source"],
                         "refs": c["refs"]})
    return rows


# ---------------------------------------------------------------------------------------------- the optional model
SYSTEM = """You choose what the short note on a new record says. The note sits on the record's page, under its \
score, for plasma physicists and engineers.

You get claims about the record. Each claim was computed from the records and carries the exact phrases allowed \
for it. A phrase whose role is clause can start a sentence. A modifier phrase can follow the clause named in \
attaches_to.

Tell what is new about this record in one or two sentences, the way an expert would put it in a news brief. Pick \
the claims that matter most. One sentence is better than two when there is little to say: never add a claim to \
fill space.

How to build a sentence:
- The first sentence starts with the phrase of the claim record. A second sentence starts with another clause.
- After the clause, add modifier phrases that attach to it, each after ", ".
- Copy every phrase exactly, placeholders such as {solver} included. Add no other word.
- End each sentence with a full stop. At most 25 words in a sentence, counting a placeholder as one word.
- List in claims every claim the sentence uses. Use a claim once in the whole note.

A program checks every rule and publishes nothing that breaks one. Answer with JSON only: \
{"sentences": [{"text": "...", "claims": ["record", "..."]}]}"""


def user_message(cl: list[dict]) -> str:
    return "Claims:\n\n```json\n" + json.dumps(request_claims(cl), indent=1, ensure_ascii=False) + "\n```"


def retry_message(codes: list[str]) -> str:
    return ("The checker refused this answer:\n" + "\n".join(f"- {c}: {CODES.get(c, c)}" for c in codes)
            + "\n\nAnswer again, keeping to every rule.")


class Reply(NamedTuple):
    text: str
    stop: str | None
    usage: dict


class ModelError(RuntimeError):
    pass


class AnthropicClient:
    """One Messages API call per draft, answered as JSON in SCHEMA. Retries an overloaded or rate-limited answer up
    to twice, as the API's retry guidance says. Errors name the status and the API's message, never the key."""

    def __init__(self, key: str, model: str | None = None, url: str = API_URL, transport=None,
                 max_tokens: int = MAX_TOKENS, effort: str = "medium", thinking: str | None = None):
        self._key, self.model, self.url, self.transport = key, model or MODEL, url, transport
        self.max_tokens, self.effort = max_tokens, effort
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
                    raise ModelError(f"could not reach the model API ({type(err).__name__})") from None
                time.sleep(2 ** attempt)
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
                time.sleep(min(float(wait) if wait and wait.replace(".", "", 1).isdigit() else 2 ** attempt, 30))
                continue
            raise ModelError(f"the model API answered {r.status_code} {err.get('type', '')}: "
                             f"{str(err.get('message', ''))[:200]}")
        raise ModelError("the model API did not answer")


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
    return f"Claims chosen by {model_label(model)}; every word computed from the records"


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
    """A model's choice of claims, through the ledger and the cap: (status, codes, structure, calls)."""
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
            reply = client(SYSTEM, messages)
            result = check_reply(reply.text, cl, nm)
            codes = result["codes"] + (["cut-off"] if reply.stop == "max_tokens" else []) + (
                ["refusal"] if reply.stop == "refusal" else [])
            if not codes:
                status, structure = "written", {"sentences": result["sentences"]}
                break
            if reply.stop == "refusal":
                break
            messages += [{"role": "assistant", "content": reply.text or "{}"},
                         {"role": "user", "content": retry_message(codes)}]
    except ModelError:
        _ledger(repo, now, event="result", id=sid, status="failed", codes=["api-error"], calls=calls, facts=h)
        raise
    _ledger(repo, now, event="result", id=sid, status=status, codes=codes, calls=calls, facts=h)
    return status, codes, structure, calls


def write(repo, sid: str, client=None, es: list[dict] | None = None, now: float | None = None,
          daily_cap: int = DAILY_CAP) -> dict:
    """Write, rewrite or remove the note on one record, without committing. Without a client the fixed rule
    chooses the claims; with one, the model does."""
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
    if client is None:
        model, calls, structure = COMPUTED, 0, compose(cl, nm)
        codes = check_reply(json.dumps(structure), cl, nm)["codes"]
        status = "refused" if codes else "written"
    else:
        model = getattr(client, "model", MODEL)
        status, codes, structure, calls = _ask(repo, sid, client, cl, nm, h, now, daily_cap)
    if status != "written":
        return {"id": sid, "status": status, "codes": codes, "calls": calls}
    _, annotated = render(structure, cl, nm)
    stamp = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    f = repo.path / note_path(board, sid)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(f"---\nsubmission: {sid}\ntrack: {board}\nmodel: {model}\ngenerated_at: {stamp}\nfacts_sha256: {h}\n"
                 f"checker: {CHECKER}\ncalls: {calls}\nstructure: "
                 f"{json.dumps(structure, ensure_ascii=False, separators=(',', ':'))}\n---\n\n{annotated}\n")
    return {"id": sid, "status": "written", "codes": [], "calls": calls, "model": model,
            "file": note_path(board, sid), "facts_sha256": h}


def write_many(repo, ids: list[str], client=None, daily_cap: int = DAILY_CAP, now: float | None = None) -> list[dict]:
    """write() for each record, then one commit for the notes and, when a model chose, one for its ledger; the
    ledger is committed even when the model API fails."""
    now = now or time.time()
    es = entries(repo)
    out: list[dict] = []
    try:
        for sid in ids:
            out.append(write(repo, sid, client, es=es, now=now, daily_cap=daily_cap))
    finally:
        done = [o for o in out if o["status"] in ("written", "removed")]
        if done:
            models = sorted({o.get("model") for o in done if o.get("model") not in (None, COMPUTED, STAND_IN)})
            chooser = getattr(client, "model", MODEL) if client is not None else COMPUTED
            who = {COMPUTED: "the fixed rule", STAND_IN: "a test stand-in, not a model"}.get(chooser, chooser)
            n_w, n_r = sum(o["status"] == "written" for o in done), sum(o["status"] == "removed" for o in done)
            title = "Notes: " + ", ".join(x for x in (f"{n_w} written" if n_w else "", f"{n_r} removed" if n_r else "")
                                          if x)
            body = (f"Claims computed from the records, chosen by {who}.\n\n" + "\n".join(
                f"{o['status'].title()}: {o['id']}" for o in done))
            trailers = [("Checker", CHECKER)] + [("Co-Authored-By", f"{m} <agents@ignition.cafe>") for m in models]
            _commit(repo, [o["file"] for o in done], f"{title}\n\n{body}\n\n"
                    + "\n".join(fields.trailer(k, v) for k, v in trailers), now)
        if repo.git("status", "--porcelain", "--", "notes/ledger").strip():
            n = calls_today(repo, now)
            _commit(repo, ["notes/ledger"], f"Notes ledger: {n} model call{'' if n == 1 else 's'} on "
                                            f"{datetime.fromtimestamp(now, timezone.utc):%Y-%m-%d}", now)
    return out


def _installed(repo) -> str | None:
    """The commit that added the notes workflow to the records: records added after it are new."""
    try:
        out = repo.git("log", "--diff-filter=A", "--format=%H", "--", WORKFLOW).split()
    except RuntimeError:
        return None
    return out[-1] if out else None


def pending(repo, base: str | None = None, now: float | None = None, es: list[dict] | None = None,
            every: bool = False, model: bool = False) -> list[str]:
    """What a run should do, oldest first: public records added after base (by default the commit that installed the
    workflow; with every, all records) without a note, every note whose facts changed, and every note whose
    submission is no longer a record. For a model, records it refused today, or MAX_REFUSALS times for the same
    facts, wait."""
    now = now or time.time()
    es = es if es is not None else entries(repo)
    base = None if every else (base or _installed(repo))
    added: set[str] = set()
    if base:
        diff = repo.git("diff", "--name-only", "--diff-filter=A", base, "HEAD", "--", "submissions")
        added = {p.split("/")[4] for p in diff.split() if p.count("/") >= 5 and p.endswith("/meta.json")}
    notes = _note_files(repo)
    today = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d")
    refusals = [e for e in ledger_events(repo) if e.get("event") == "result" and e.get("status") == "refused"]
    todo, gone = [], [sid for sid in notes if fact_sheet(es, sid) is None]
    for e in es:
        sid = e["meta"]["id"]
        if not (e["derived"].get("record") and _public(e)) or not (every or sid in added or sid in notes):
            continue
        sheet = fact_sheet(es, sid)
        if sheet is None:
            continue
        h = sheet_hash(sheet)
        if sid in notes and read_note(notes[sid])[0].get("facts_sha256") == h:
            continue
        mine = [r for r in refusals if r.get("id") == sid and r.get("facts") == h]
        if model and (len(mine) >= MAX_REFUSALS or any(str(r.get("t", "")).startswith(today) for r in mine)):
            continue
        todo.append(sid)
    return todo + gone


# ---------------------------------------------------------------------------------------------- reading
_loaded: dict = {}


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
        n = {"submission": sid, "board": f.parent.name, "model": meta.get("model", ""),
             "file": str(f.relative_to(repo.path)), "generated_at": meta.get("generated_at"),
             "facts_sha256": meta.get("facts_sha256"), "checker": meta.get("checker"), "ok": False, "codes": [],
             "text": "", "facts": [], "sheet": sheet,
             "facts_current": bool(sheet) and sheet_hash(sheet) == meta.get("facts_sha256")}
        out[sid] = n
        if sheet is None or not isinstance(meta["structure"], dict):
            n["codes"] = ["not-a-record" if sheet is None else "bad-shape"]
            continue
        cl, nm = claims(sheet), names(sheet)
        n["codes"] = check_reply(json.dumps(meta["structure"]), cl, nm)["codes"]
        if n["codes"]:
            continue
        text, annotated = render(meta["structure"], cl, nm)
        if rep.check_numbers(annotated, {"facts": sheet}):
            n["codes"] = ["number-mismatch"]
            continue
        n.update(text=text, ok=True, facts=_used(meta["structure"], cl, nm))
    return out


def load_cached(repo) -> dict[str, dict]:
    """load(), computed again when the records' HEAD moves, at most every 30 seconds."""
    now = time.time()
    if now - _loaded.get("t", 0) > 30 or _loaded.get("path") != str(repo.path):
        try:
            head = repo.git("rev-parse", "HEAD").strip()
        except RuntimeError:
            head = ""
        if head != _loaded.get("head") or _loaded.get("path") != str(repo.path):
            _loaded.update(notes=load(repo), head=head, path=str(repo.path))
        _loaded["t"] = now
    return _loaded.get("notes") or {}


def public_note(repo, sid: str) -> dict | None:
    """The fields a page shows for a note that passes the check now, or None."""
    n = load_cached(repo).get(sid)
    if not n or not n["ok"]:
        return None
    web = repo.web_url
    return {"submission": sid, "board": n["board"], "text": n["text"], "model": n["model"], "label": label(n["model"]),
            "generated_at": n["generated_at"], "facts": n["facts"], "facts_url": f"/api/notes/{sid}.json",
            "file_url": repo.web_link(n["file"]), "history_url": f"{web}/commits/main/{n['file']}" if web else None}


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


def audit(repo) -> dict:
    """Every public record's computed note, checked against facts worked out again a second way: the new S3 points
    from the fronts themselves, the shown change against the true one, the step's rank against every earlier step."""
    es = entries(repo)
    problems: list[str] = []
    fronts: dict[str, list] = {}
    n = 0
    for k, e in enumerate(es):
        b = BOARDS.get(e["meta"]["board"])
        if b and b.multi and e["receipt"].get("status") == "accepted":
            base = fronts.get(b.id, [])
            pts = set(_front_points(e, b))
            merged = pareto.front(base + list(pts))
            new_points = len({p for p in pts if p in set(merged) and p not in set(base)})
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
        if any(len(s.split()) > MAX_SENTENCE_WORDS for s in re.split(r"(?<=\.)\s+(?=[A-Z])", text)):
            problems.append(f"{sid}: a sentence has more than {MAX_SENTENCE_WORDS} words")
        r, p, s = sheet["record"], sheet["previous"], sheet["step"]
        if b.multi and r.get("front_new", 0) != new_points:
            problems.append(f"{sid}: {r.get('front_new')} new front points, the fronts give {new_points}")
        if "measure" in by and p and not b.multi:
            m = re.search(r"by ([\d.]+)% to ([\d.]+)$", by["measure"]["phrases"][0]["text"])
            d = len(m.group(2).split(".")[1])
            true = r["measure"] - p["measure"]
            if abs((round(r["measure"], d) - round(p["measure"], d)) - true) > 0.1 * abs(true):
                problems.append(f"{sid}: the shown change is more than 10% off the true one")
            if abs(float(m.group(1)) - 100 * abs(true) / abs(p["measure"])) > 0.06 * 100 * abs(true) / abs(p["measure"]):
                problems.append(f"{sid}: the per cent is more than 6% off")
        if "step" in by:
            before = [x for x in es[:k] if x["meta"]["board"] == b.id and x["derived"].get("record") and _public(x)]
            vals = [_value(x, b)["value"] for x in before] + [r["value"]]
            steps = [vals[i] - vals[i - 1] for i in range(1, len(vals))] if not b.multi else \
                [x["derived"]["credit"] for x in before[1:]] + [e["derived"]["credit"]]
            last, rank = steps[-1], 1 + sum(g > steps[-1] for g in steps[:-1])
            phrase = by["step"]["phrases"][0]["text"]
            ok = (("largest of" in phrase and rank == 1) or ("smallest of" in phrase and rank == len(steps))
                  or (f"{rank}nd-largest" in phrase or f"{rank}rd-largest" in phrase))
            if not ok or any(_tied(g, last) for g in steps[:-1]):
                problems.append(f"{sid}: '{phrase}' does not match rank {rank} of {len(steps)}")
        if "previous" in by and b.multi != ("step" in by["previous"]["phrases"][0]["text"].split()[-1]):
            problems.append(f"{sid}: the predecessor is not named in the track's terms")
        if r.get("model") and r["model"] not in MODELS:
            problems.append(f"{sid}: model {r['model']!r} is not a published id")
    return {"records": n, "problems": problems}


# ---------------------------------------------------------------------------------------------- command line
def write_summary(out: list[dict], path: str | None) -> None:
    """A table for the run summary: ids, results, calls and codes. Never a draft: the summary renders Markdown."""
    if not path:
        return
    rows = [f"| {o['id']} | {o['status']} | {o.get('calls', 0)} | "
            f"{' '.join(c for c in o.get('codes') or [] if re.fullmatch(r'[a-z0-9-]+', c))} |" for o in out
            if fields.SUBMISSION.fullmatch(o["id"])]
    with open(path, "a") as fh:
        fh.write("### Record notes\n\n| Submission | Result | Model calls | Codes |\n|---|---|---:|---|\n"
                 + "\n".join(rows) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser(prog="arena.record_notes")
    ap.add_argument("cmd", choices=["sheet", "pending", "write", "check", "audit"])
    ap.add_argument("--repo", default=os.environ.get("ARENA_REPO", "records"))
    ap.add_argument("--id")
    ap.add_argument("--pending", action="store_true", help="new records, changed facts and former records")
    ap.add_argument("--all", action="store_true", help="every record without a current note")
    ap.add_argument("--base", help="records added after this commit are new (default: when the workflow was added)")
    ap.add_argument("--chooser", choices=[COMPUTED, "model"], default=os.environ.get("IGN_NOTES_CHOOSER") or COMPUTED)
    ap.add_argument("--model", default=MODEL)
    ap.add_argument("--daily-cap", type=int, default=int(os.environ.get("IGN_NOTES_DAILY_CAP") or DAILY_CAP))
    ap.add_argument("--summary", help="append a table of results and error codes to this file")
    a = ap.parse_args()
    from .repo import RecordsRepo

    if a.id and not fields.SUBMISSION.fullmatch(a.id):
        raise SystemExit(f"not a submission id: {a.id!r}; use one such as S-0123456789ab or hf-0123456789ab")
    if a.base and not re.fullmatch(r"[0-9a-f]{7,40}", a.base):
        raise SystemExit(f"not a commit: {a.base!r}")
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
                          "request": AnthropicClient("", a.model).body(SYSTEM, [{"role": "user", "content":
                                                                                 user_message(cl)}])},
                         indent=1, ensure_ascii=False))
    elif a.cmd == "pending":
        print(json.dumps(pending(repo, a.base, every=a.all, model=a.chooser == "model")))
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
        if not (a.id or a.pending or a.all):
            raise SystemExit("write needs --id, --pending or --all")
        client = None
        if a.chooser == "model":
            key = os.environ.get("ANTHROPIC_API_KEY", "")
            if key:
                client = AnthropicClient(key, a.model)
            else:
                print("No ANTHROPIC_API_KEY: the fixed rule chooses the claims.", file=sys.stderr)
        ids = [a.id] if a.id else pending(repo, a.base, every=a.all, model=client is not None)
        out: list[dict] = []
        try:
            out = write_many(repo, ids, client, daily_cap=a.daily_cap)
        except ModelError as err:
            print(f"stopped: {err}", file=sys.stderr)
            raise SystemExit(1) from None
        finally:
            write_summary(out, a.summary)
        print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
