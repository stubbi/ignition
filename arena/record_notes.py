"""Notes on new records: computed claims, of which a model chooses what to tell.

For each record, `claims` computes from the records alone what can be said about it: the record and its number on
the track, where its score comes from, the change in the track's measure, the size of the step, the record it
replaced, its starting point, the agent and model the submitter declared (a known agent and a model name of a known
form only), how close it sits to its bounds and whether it needs the tolerance. Each claim carries the exact phrases
allowed for it. Names are placeholders such as {solver}: no text a submitter wrote reaches the model, and the
submitter's method stays on the page in their own words.

The model answers in JSON (output_config.format): one or two sentences, each with its text and the claims it uses.
The checker parses every sentence as one clause phrase followed by modifier phrases of that clause, joined by a
space, ", " or " and ", and refuses any other word. An open vocabulary bound only at numbers, dates and names still
let true phrases be joined into a false sentence (one record's date set beside another), so the facts are a computed
template: the model writes no word of its own; it chooses which facts to tell and in what order.

A refused draft gets one retry with the checker's error codes; a second refusal publishes nothing. A note that
passes is committed by "Ignition notes" as notes/<track>/<id>.md, with its structure, the model and the fact-sheet
hash in the front matter, and its numbers annotated as in the reports, so arena.reports.check_numbers re-checks
them. Every model call is written to notes/ledger/<date>.jsonl before it is made; the daily cap reads it.

    python -m arena.record_notes sheet   --repo R --id ID          # the sheet, the claims and the request; no call
    python -m arena.record_notes pending --repo R [--base SHA]     # records that need a note now
    python -m arena.record_notes write   --repo R (--id ID | --pending) [--base SHA]   # needs ANTHROPIC_API_KEY
    python -m arena.record_notes check   --repo R                  # every committed note, against the records now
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

from . import aliases, fields
from . import reports as rep
from .boards import BOARDS

CHECKER = 2  # bump when the checker accepts or refuses differently; a note records the version it passed
SHEET = 2
MAX_SENTENCES, MAX_SENTENCE_WORDS = 2, 25
ATTEMPTS = 2  # the draft and one retry with the checker's error codes
MAX_REFUSALS = 3  # per record and fact sheet; new facts start the count again
NAME, EMAIL = "Ignition notes", "notes@ignition.cafe"
MODEL = os.environ.get("IGN_NOTES_MODEL") or "claude-sonnet-5-5"
STAND_IN = "stand-in"
API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2026-10-21"  # this version refuses temperature, top_p and top_k, so the request sends none
MAX_TOKENS = 400  # two sentences of JSON are about 120 tokens; without up-front thinking nothing else counts
DAILY_CAP = 20  # model calls per UTC day, from notes/ledger/<date>.jsonl
WORKFLOW = ".github/workflows/record-notes.yml"  # records added after this file are new
# US dollars per million tokens: input, output.
PRICES = {"claude-sonnet-5-5": (2.0, 10.0), "claude-opus-5-5": (4.0, 20.0), "claude-haiku-5-5": (0.10, 0.50)}
JOINERS = (", and ", ", ", " and ", " ")
# The agents the site knows by name (web/index.html AGENTS); any other declared agent is left out of a note.
AGENTS = {"claude-code": "Claude Code", "claude": "Claude Code", "codex": "Codex", "codex-cli": "Codex",
          "cursor": "Cursor", "aider": "Aider", "gemini-cli": "Gemini CLI", "openhands": "OpenHands", "goose": "Goose",
          "cline": "Cline", "copilot": "GitHub Copilot", "devin": "Devin", "amp": "Amp", "opencode": "opencode"}
MODEL_NAME = re.compile(r"(?:gpt|o\d|claude|gemini|llama|qwen|deepseek|grok|mistral|codestral|kimi|glm|phi)"
                        r"-[a-z0-9][a-z0-9.:-]{0,60}")
NUMBER_WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
                "twelve"]
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["sentences"], "properties": {
    "sentences": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["text", "claims"],
        "properties": {"text": {"type": "string"}, "claims": {"type": "array", "items": {"type": "string"}}}}}}}
# What each error code means, for the retry message. The public run summary and the ledger carry the codes only.
CODES = {
    "not-json": "the reply is not JSON",
    "bad-shape": 'the JSON is not {"sentences": [{"text": ..., "claims": [...]}]} with nothing else',
    "sentence-count": f"write one or {NUMBER_WORDS[MAX_SENTENCES]} sentences",
    "unknown-claim": "a sentence cites a claim id that is not in the list",
    "claim-reused": "a claim is used in more than one sentence",
    "record-first": "the first sentence must start with a phrase of the claim record",
    "unbound-words": "a sentence has words that are not a cited claim's phrase or a joiner, or cites a claim it "
                     "does not use",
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


def _verification(e: dict) -> str:
    """Where the score comes from: hf (the Hugging Face leaderboard, not re-run here), hf-matched (re-run here with
    the same result), hf-other (re-run here without a full match) or here (Ignition's own verifier)."""
    if e["meta"].get("source") != "hf":
        return "here"
    state = (e.get("rerun") or {}).get("state")
    return "hf-matched" if state == "match" else "hf-other" if state in ("partial", "issues") else "hf"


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


def fact_sheet(es: list[dict], sid: str) -> dict | None:
    """What the records say about one public record, as of the moment it landed, or None if sid is not one.
    Names are the only text in it that a submitter chose, and they never reach the model."""
    k = next((i for i, e in enumerate(es) if e["meta"]["id"] == sid), None)
    if k is None:
        return None
    e = es[k]
    m, b = e["meta"], BOARDS.get(e["meta"]["board"])
    if b is None or not e["derived"].get("record") or not _public(e):
        return None
    from . import problems

    before = [x for x in es[:k] if x["meta"]["board"] == b.id and x["derived"].get("record") and _public(x)]
    rec = {"id": sid, "date": _day(m["created"]), "solver": _name(m["handle"]), "check": _verification(e),
           "number": len(before) + 1, **_value(e, b)}
    agent = AGENTS.get(str(m.get("agent") or "").lower()) if m.get("source") != "hf" else None
    model = str(m.get("model") or "")
    if agent:
        rec["agent"] = agent
    if m.get("source") != "hf" and MODEL_NAME.fullmatch(model):
        rec["model"] = model
    if b.multi:
        rec["front_points_added"] = len(e["derived"].get("front_idx") or [])
    else:
        payload = e["payload"] if isinstance(e["payload"], dict) else {}
        rec["field_periods"] = payload.get("n_field_periods")
        res = e["receipt"].get("results")
        res = res[0] if isinstance(res, list) and res and isinstance(res[0], dict) else None
        if res and isinstance(res.get("violations"), list):
            rec["near_bounds"] = sum(1 for v in res["violations"] if isinstance(v, (int, float)) and v > -0.01)
    sheet = {"sheet": SHEET, "track": {"id": b.id, "name": problems.track_label(b.id), "multi": b.multi,
                                       "tolerance": b.tolerance, "constraints": len(b.constraints)},
             "record": {key: v for key, v in rec.items() if v is not None}, "previous": None, "step": None,
             "parent": None}
    prev = before[-1] if before else None
    if prev is not None:
        pm = prev["meta"]
        dt = m["created"] - pm["created"]
        pv = {"id": pm["id"], "date": _day(pm["created"]), "solver": _name(pm["handle"]),
              "same_solver": aliases.key(pm["handle"]) == aliases.key(m["handle"]), **_value(prev, b),
              "hours_before": int(round(dt / 3600)), "days_before": int(dt // 86400)}
        if not b.multi and isinstance(prev["payload"], dict):
            pv["field_periods"] = prev["payload"].get("n_field_periods")
        sheet["previous"] = {key: v for key, v in pv.items() if v is not None}
        gain = e["derived"]["credit"] if b.multi else rec["value"] - pv["value"]
        steps = [(x["derived"]["credit"] if b.multi else _value(x, b)["value"] - _value(before[i - 1], b)["value"],
                  x["meta"]["created"]) for i, x in enumerate(before) if i > 0]
        larger = [t for g, t in steps if g >= gain]
        sheet["step"] = {
            "gain": _r(gain), "steps": len(steps) + 1, "rank": 1 + sum(1 for g, _ in steps if g > gain),
            "largest_yet": bool(steps) and not larger,
            "largest_since": _day(max(larger)) if larger and steps[-1][0] < gain else None,
            "smallest_yet": len(steps) >= 2 and all(g > gain for g, _ in steps)}
    parent = next((x for x in es[:k] if x["meta"]["id"] == m.get("parent")), None) if m.get("parent") else None
    if parent is not None and _public(parent):
        sheet["parent"] = {"id": parent["meta"]["id"], "solver": _name(parent["meta"]["handle"]),
                           "same_solver": aliases.key(parent["meta"]["handle"]) == aliases.key(m["handle"]),
                           "is_previous_record": parent is prev}
    return sheet


def sheet_hash(sheet: dict) -> str:
    return hashlib.sha256(json.dumps(sheet, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
                          .encode()).hexdigest()


def names(sheet: dict) -> dict[str, str]:
    """What each placeholder stands for, filled in only after the model has answered."""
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
    """A small count as a word, a larger one as an annotated number."""
    return NUMBER_WORDS[n] if 0 <= n < len(NUMBER_WORDS) else _num(path, n, "d")


def _ordinal(path: str, n: int) -> tuple:
    if n == 1:
        return ("first",)
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return (_num(path, n, "d"), suffix)


def _decimals(a: float, b: float) -> int | None:
    """The fewest decimals, from 2, at which a and b still read differently."""
    for d in range(2, 7):
        if round(a, d) != round(b, d):
            return d
    return None


def _span(path: str, unit: str, n: int) -> tuple:
    if n < 1:
        return (f"less than one {unit}",)
    return ((f"an {unit}" if unit == "hour" else f"one {unit}"),) if n == 1 else (_count(path, n), f" {unit}s")


def claims(sheet: dict) -> list[dict]:
    """What can be said about the record, each claim with its exact phrases. A clause can start a sentence; a
    modifier can follow the clause named in attaches. Every number and date comes from the sheet."""
    t, r, p, s, a = sheet["track"], sheet["record"], sheet.get("previous"), sheet.get("step"), sheet.get("parent")
    T, out = t["name"], []

    def claim(cid, label, role, phrases, source, refs=(), attaches=None):
        out.append({"id": cid, "kind": cid, "label": label, "role": role, "attaches": attaches,
                    "phrases": phrases, "source": source, "refs": list(refs)})

    nth = _ordinal("record.number", r["number"])
    if r["check"] == "here":
        head = ("{solver} set the ", *nth, f" {T} record")
        how = "scored by Ignition's verifier"
    else:
        head = ("{solver}'s Hugging Face entry, matched by a re-run here, became the " if r["check"] == "hf-matched"
                else "{solver}'s Hugging Face entry became the ", *nth, f" {T} record")
        how = ("scored by the Hugging Face leaderboard" + (", and a re-run here gave the same result" if r["check"] ==
               "hf-matched" else ", not re-run here" if r["check"] == "hf" else ", re-run here without a full match"))
    claim("record", "Record", "clause", [_phrase("clause", *head, f" on {r['date']}"), _phrase("clause", *head)],
          f"Counted from the {T} records in the order they landed; {how}")

    if p:
        h, d = p["hours_before"], p["days_before"]
        gap = _span("previous.hours_before", "hour", h) if h < 48 else _span("previous.days_before", "day", d)
        if p.get("same_solver"):
            phrase = _phrase("modifier", *gap, " after their previous record")
        elif h >= 24:
            phrase = _phrase("modifier", "taking the record from {previous_solver} after ",
                             *_span("previous.days_before", "day", d))
        else:
            phrase = _phrase("modifier", *gap, " after {previous_solver}'s record")
        claim("previous", "Previous record", "modifier", [phrase],
              f"The record before it on {T}, set on {p['date']}", [p["id"]], "record")

    if not t["multi"] and "measure" in r:
        quantity = "L∇B" if t["id"] == "s2-simple-to-build" else "the maximum elongation"
        if p and "measure" in p:
            dec = _decimals(p["measure"], r["measure"])
            if dec is not None:
                verb = "raising" if r["measure"] > p["measure"] else "lowering"
                claim("measure", "Measure", "modifier", [_phrase(
                    "modifier", f"{verb} {quantity} from ", _num("previous.measure", p["measure"], f".{dec}f"), " to ",
                    _num("record.measure", r["measure"], f".{dec}f"))],
                    f"This record's and the previous record's {quantity.removeprefix('the ')}", [p["id"]], "record")
        elif not p:
            claim("measure", "Measure", "modifier", [_phrase("modifier", f"with {quantity} at ",
                                                             _num("record.measure", r["measure"], ".2f"))],
                  f"This record's {quantity.removeprefix('the ')}", (), "record")
    if t["multi"] and r.get("front_points_added"):
        n = r["front_points_added"]
        claim("measure", "Community front", "modifier", [_phrase(
            "modifier", "adding ", _count("record.front_points_added", n), " point" + ("" if n == 1 else "s"),
            " to the community front")], "The points of this submission on the front after it landed", (), "record")

    if s and (s["largest_yet"] or s["largest_since"] or s["smallest_yet"]):
        text = (f"the largest step on {T} yet" if s["largest_yet"] else f"the largest step on {T} since "
                f"{s['largest_since']}" if s["largest_since"] else f"the smallest step on {T} yet")
        claim("step", "Step", "modifier", [_phrase("modifier", text)],
              f"Compared with the {s['steps'] - 1} earlier steps of the {T} record", (), "record")

    if a:
        text = ("starting from the boundary it replaced" if a["is_previous_record"] else
                "starting from their own earlier boundary" if a["same_solver"] else
                "starting from {parent_solver}'s boundary")
        claim("parent", "Starting point", "modifier", [_phrase("modifier", text)],
              "The parent the submission names, found in the records", [a["id"]], "record")

    if r.get("agent") or r.get("model"):
        tools = " and ".join(x for x in ("{agent}" if r.get("agent") else "", "{model}" if r.get("model") else "") if x)
        claim("agent", "Agent and model", "modifier", [_phrase("modifier", f"with {tools}, as {{solver}} declared")],
              "Declared in the submission; only an agent the site knows and a model name of a known form", (),
              "record")

    if p and not t["multi"] and "near_bounds" in r:
        k = r["near_bounds"]
        text = (("Its boundary lies within 1% of ", _count("record.near_bounds", k), " of the ",
                 _count("track.constraints", t["constraints"]), " constraint bounds") if k else
                ("Its boundary is more than 1% inside every constraint bound",))
        claim("bounds", "Constraints", "clause", [_phrase("clause", *text)],
              "The normalised violation of each constraint in this record's receipt")

    if p and not t["multi"] and "largest_violation" in r and "largest_violation" in p:
        tol = _num("track.tolerance", t["tolerance"], "g")
        whose = "their previous boundary" if p.get("same_solver") else "{previous_solver}'s boundary"
        if r["largest_violation"] <= 0 < p["largest_violation"]:
            claim("margin", "Tolerance", "clause", [_phrase("clause", "It meets every constraint without the ", tol,
                                                            f" tolerance, which {whose} needed")],
                  "The largest normalised violation of this record and of the previous one", [p["id"]])
        elif p["largest_violation"] <= 0 < r["largest_violation"]:
            claim("margin", "Tolerance", "clause", [_phrase("clause", "It needs the ", tol,
                                                            f" tolerance, which {whose} did not")],
                  "The largest normalised violation of this record and of the previous one", [p["id"]])
    return out


def request_claims(cl: list[dict]) -> list[dict]:
    """The claims as the model sees them: ids, roles and phrases with placeholders, nothing else."""
    return [{"id": c["id"], "role": c["role"], **({"attaches_to": c["attaches"]} if c["attaches"] else {}),
             "phrases": [p["text"] for p in c["phrases"]]} for c in cl]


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


def _fill(text: str, nm: dict[str, str]) -> str:
    for k, v in nm.items():
        text = text.replace(k, v or k)
    return text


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


def render(sentences: list[dict], cl: list[dict], nm: dict[str, str]) -> tuple[str, str]:
    """(text, annotated text) of a checked note, with the names filled in."""
    by_id = {c["id"]: c for c in cl}
    plain, ann = [], []
    for x in sentences:
        parts = _parse(x["text"][:-1], [by_id[i] for i in x["claims"]])
        for out, key in ((plain, "text"), (ann, "annotated")):
            s = "".join(j + ((ph[key][:1].upper() + ph[key][1:]) if cap else ph[key]) for _, ph, j, cap in parts)
            out.append(_fill(s, nm) + ".")
    return " ".join(plain), " ".join(ann)


# ---------------------------------------------------------------------------------------------- the prompt
SYSTEM = """You choose what the short note on a new record says. The note sits on the record's page, under its \
score, for plasma physicists and engineers.

You get claims about the record. Each claim was computed from the records and carries the exact phrases allowed \
for it. A phrase whose role is clause can start a sentence. A modifier phrase can follow the clause named in \
attaches_to.

Tell what is new about this record in one or two sentences, the way an expert would put it in a news brief. Pick \
the claims that matter most. One sentence is better than two when there is little to say: never add a claim to \
fill space.

How to build a sentence:
- The first sentence starts with a phrase of the claim record. A second sentence starts with another clause.
- After the clause, add modifier phrases that attach to it, each after a space, ", " or " and ".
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


# ---------------------------------------------------------------------------------------------- the model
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
    return f"Drafted by {model_label(model)} from the record's data; every fact checked against it"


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
    repo.git("add", "--", *paths)
    repo.git("commit", "-q", "-m", msg, "--", *paths, env=env)


def _commit_ledger(repo, now: float) -> None:
    if not repo.git("status", "--porcelain", "--", "notes/ledger").strip():
        return
    n = calls_today(repo, now)
    _commit(repo, ["notes/ledger"], f"Notes ledger: {n} model call{'' if n == 1 else 's'} on "
                                    f"{datetime.fromtimestamp(now, timezone.utc):%Y-%m-%d}", now)


# ---------------------------------------------------------------------------------------------- writing
def note_path(board: str, sid: str) -> str:
    return f"notes/{board}/{sid}.md"


def read_note(f) -> tuple[dict, str]:
    """Front matter and body; `structure` is the checked JSON of the note, with placeholders."""
    meta, body = rep.parse(f.read_text(errors="replace"))
    try:
        meta["structure"] = json.loads(meta.get("structure") or "")
    except ValueError:
        meta["structure"] = None
    return meta, body.strip()


def write(repo, sid: str, client, es: list[dict] | None = None, now: float | None = None,
          daily_cap: int = DAILY_CAP) -> dict:
    """Ask for, check and commit the note on one record. Each call is in the ledger before it is made."""
    now = now or time.time()
    es = es if es is not None else entries(repo)
    sheet = fact_sheet(es, sid)
    if sheet is None:
        return {"id": sid, "status": "skipped", "codes": ["not-a-record"], "calls": 0}
    board, h = sheet["track"]["id"], sheet_hash(sheet)
    f = repo.path / note_path(board, sid)
    if f.exists() and read_note(f)[0].get("facts_sha256") == h:
        return {"id": sid, "status": "skipped", "codes": ["current"], "calls": 0}
    cl, nm = claims(sheet), names(sheet)
    messages = [{"role": "user", "content": user_message(cl)}]
    calls, usage, codes, result, status = 0, {}, [], None, "refused"
    model = getattr(client, "model", MODEL)
    try:
        for _ in range(ATTEMPTS):
            if calls_today(repo, now) >= daily_cap:
                if not calls:
                    status, codes = "capped", ["daily-cap"]
                break
            _ledger(repo, now, event="call", id=sid)
            calls += 1
            reply = client(SYSTEM, messages)
            for k, v in (reply.usage or {}).items():
                if isinstance(v, (int, float)):
                    usage[k] = usage.get(k, 0) + v
            result = check_reply(reply.text, cl, nm)
            codes = result["codes"] + (["cut-off"] if reply.stop == "max_tokens" else []) + (
                ["refusal"] if reply.stop == "refusal" else [])
            if not codes:
                status = "written"
                break
            if reply.stop == "refusal":
                break
            messages += [{"role": "assistant", "content": reply.text or "{}"},
                         {"role": "user", "content": retry_message(codes)}]
    except ModelError:
        _ledger(repo, now, event="result", id=sid, status="failed", codes=["api-error"], calls=calls, facts=h)
        raise
    _ledger(repo, now, event="result", id=sid, status=status, codes=codes, calls=calls, facts=h)
    spent = {"calls": calls, "usd": round(cost(model, usage), 5)}
    if status != "written":
        return {"id": sid, "status": status, "codes": codes, **spent}
    text, annotated = render(result["sentences"], cl, nm)
    stamp = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    structure = json.dumps({"sentences": result["sentences"]}, ensure_ascii=False, separators=(",", ":"))
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(f"---\nsubmission: {sid}\ntrack: {board}\nmodel: {model}\ngenerated_at: {stamp}\nfacts_sha256: {h}\n"
                 f"checker: {CHECKER}\ncalls: {calls}\nstructure: {structure}\n---\n\n{annotated}\n")
    who = "a test stand-in, not a model" if model == STAND_IN else model
    trailers = [("Submission", sid), ("Board", board), ("Facts", h), ("Checker", CHECKER), ("Calls", calls)]
    if model != STAND_IN:
        trailers.append(("Co-Authored-By", f"{model} <agents@ignition.cafe>"))
    _commit(repo, [note_path(board, sid)],
            f"Note on {sid}, a record on {board}\n\nComputed claims, chosen and ordered by {who}; every phrase was "
            f"checked against the records.\n\n" + "\n".join(fields.trailer(k, v) for k, v in trailers), now)
    return {"id": sid, "status": "written", "codes": [], "file": note_path(board, sid), "facts_sha256": h, **spent}


def write_many(repo, ids: list[str], client, daily_cap: int = DAILY_CAP, now: float | None = None) -> list[dict]:
    """write() for each record, then one commit for the ledger, also when the model API fails."""
    now = now or time.time()
    es = entries(repo)
    out = []
    try:
        for sid in ids:
            out.append(write(repo, sid, client, es=es, now=now, daily_cap=daily_cap))
    finally:
        _commit_ledger(repo, now)
    return out


def _installed(repo) -> str | None:
    """The commit that added the notes workflow to the records: records added after it are new."""
    try:
        out = repo.git("log", "--diff-filter=A", "--format=%H", "--", WORKFLOW).split()
    except RuntimeError:
        return None
    return out[-1] if out else None


def pending(repo, base: str | None = None, now: float | None = None, es: list[dict] | None = None) -> list[str]:
    """Records that need a note now, oldest first: public records added after base (by default the commit that
    installed the workflow) without a note, unless refused today or refused MAX_REFUSALS times for the same facts;
    and every note whose facts have changed since it was written."""
    now = now or time.time()
    es = es if es is not None else entries(repo)
    base = base or _installed(repo)
    added: set[str] = set()
    if base:
        out = repo.git("diff", "--name-only", "--diff-filter=A", base, "HEAD", "--", "submissions")
        added = {p.split("/")[4] for p in out.split() if p.count("/") >= 5 and p.endswith("/meta.json")}
    today = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d")
    results = [e for e in ledger_events(repo) if e.get("event") == "result"]
    todo = []
    for e in es:
        sid, board = e["meta"]["id"], e["meta"]["board"]
        if not (e["derived"].get("record") and _public(e)):
            continue
        f = repo.path / note_path(board, sid)
        sheet = fact_sheet(es, sid) if f.exists() or sid in added else None
        if f.exists():
            if sheet and read_note(f)[0].get("facts_sha256") != sheet_hash(sheet):
                todo.append(sid)
            continue
        if sid not in added or sheet is None:
            continue
        refused = [r for r in results if r.get("id") == sid and r.get("facts") == sheet_hash(sheet)
                   and r.get("status") == "refused"]
        if len(refused) >= MAX_REFUSALS or any(str(r.get("t", "")).startswith(today) for r in refused):
            continue
        todo.append(sid)
    return todo


# ---------------------------------------------------------------------------------------------- reading
_loaded: dict = {}


def load(repo, es: list[dict] | None = None) -> dict[str, dict]:
    """Every committed note, checked again against the records as they are now, by submission id."""
    files = sorted((repo.path / "notes").glob("*/*.md")) if (repo.path / "notes").is_dir() else []
    if not files:
        return {}
    es = es if es is not None else entries(repo)
    out = {}
    for f in files:
        meta, _ = read_note(f)
        sid = meta.get("submission") or f.stem
        if not fields.SUBMISSION.fullmatch(sid) or f.stem != sid:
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
        r = check_reply(json.dumps(meta["structure"]), cl, nm)
        n["codes"] = r["codes"]
        if r["codes"]:
            continue
        text, annotated = render(r["sentences"], cl, nm)
        if rep.check_numbers(annotated, {"facts": sheet}):
            n["codes"] = ["number-mismatch"]
            continue
        by_id = {c["id"]: c for c in cl}
        rows = []
        for i in (i for x in r["sentences"] for i in x["claims"]):
            c, said = by_id[i], _fill(by_id[i]["phrases"][0]["text"], nm)
            rows.append({"kind": c["kind"], "label": c["label"], "text": said[:1].upper() + said[1:],
                         "source": c["source"], "refs": c["refs"]})
        n.update(text=text, ok=True, facts=rows)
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
    return {"submission": sid, "board": n["board"], "text": n["text"], "model": n["model"],
            "model_label": model_label(n["model"]), "label": label(n["model"]), "generated_at": n["generated_at"],
            "facts": n["facts"], "facts_url": f"/api/notes/{sid}.json", "file_url": repo.web_link(n["file"]),
            "history_url": f"{web}/commits/main/{n['file']}" if web else None}


# ---------------------------------------------------------------------------------------------- command line
def write_summary(out: list[dict], path: str | None) -> None:
    """A table for the run summary: ids, results, calls and codes. Never a draft: the summary renders Markdown."""
    if not path:
        return
    rows = [f"| {o['id']} | {o['status']} | {o.get('calls', 0)} | "
            f"{' '.join(c for c in o.get('codes') or [] if re.fullmatch(r'[a-z0-9-]+', c))} |" for o in out
            if fields.SUBMISSION.fullmatch(o["id"])]
    with open(path, "a") as fh:
        fh.write("### Record notes\n\n| Submission | Result | Calls | Codes |\n|---|---|---:|---|\n"
                 + "\n".join(rows) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser(prog="arena.record_notes")
    ap.add_argument("cmd", choices=["sheet", "pending", "write", "check"])
    ap.add_argument("--repo", default=os.environ.get("ARENA_REPO", "records"))
    ap.add_argument("--id")
    ap.add_argument("--pending", action="store_true", help="every record that needs a note now")
    ap.add_argument("--base", help="records added after this commit are new (default: when the workflow was added)")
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
        cl = claims(sheet)
        print(json.dumps({"facts_sha256": sheet_hash(sheet), "facts": sheet, "claims": cl, "endpoint": API_URL,
                          "anthropic-version": API_VERSION, "request": AnthropicClient("", a.model).body(
                              SYSTEM, [{"role": "user", "content": user_message(cl)}])}, indent=1, ensure_ascii=False))
    elif a.cmd == "pending":
        print(json.dumps(pending(repo, a.base)))
    elif a.cmd == "check":
        notes = load(repo)
        bad = {sid: n["codes"] for sid, n in notes.items() if not n["ok"]}
        print(json.dumps({"notes": len(notes), "withheld": bad}, indent=1))
        if bad:
            raise SystemExit(1)
    else:
        key = os.environ.get("ANTHROPIC_API_KEY", "")
        if not key:
            print("No ANTHROPIC_API_KEY: no notes written.")
            return
        if not a.id and not a.pending:
            raise SystemExit("write needs --id or --pending")
        ids = [a.id] if a.id else pending(repo, a.base)
        out: list[dict] = []
        try:
            out = write_many(repo, ids, AnthropicClient(key, a.model), daily_cap=a.daily_cap)
        except ModelError as err:
            print(f"stopped: {err}", file=sys.stderr)
            raise SystemExit(1) from None
        finally:
            write_summary(out, a.summary)
        print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
