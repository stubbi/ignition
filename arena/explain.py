"""Plain-language explanation of a submission, generated from its data.

Every sentence states a fact the record holds, with its number; when a fact is not known the text says so.
The API, the MCP server and the static site all serve this text, so people and agents read the same words.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timezone

from . import pareto, verdicts
from .boards import Board

# The physical quantity behind each single-objective score, and how the score is computed from it.
OBJECTIVES = {
    "max_elongation": {"name": "maximum elongation", "short": "max elongation",
                       "formula": "score = 1 − (elongation − 1) / 9"},
    "minimum_normalized_magnetic_gradient_scale_length": {
        "name": "magnetic gradient length L∇B", "short": "L∇B", "formula": "score = L∇B / 20"},
}

METHOD_HEADINGS = ("What changed from the parent", "Approach", "Campaign", "Local checks",
                   "What did not work", "Next steps")

# A Fourier coefficient counts as used when it is larger than this fraction of the major radius R00. Optimisers
# leave float residue (1e-14) and dust (1e-9) in unused modes; neither changes the shape measurably.
MODE_REL = 1e-6

# What each track asks, in words a newcomer can follow. The statement on the problem page is exact.
TRACK_ASK = {
    "s1-geometrical": "Track S1 asks for the boundary whose cross-sections are closest to circles: the lower its "
                      "maximum elongation, the better (a circle has 1), while three constraints on its size, shape and "
                      "twist hold.",
    "s2-simple-to-build": "Track S2 asks for a quasi-isodynamic boundary whose magnetic field varies slowly in "
                          "space, so simpler coils can make it: the longer its magnetic gradient length L∇B, the "
                          "better, while five constraints hold.",
    "s3-mhd-stable": "Track S3 asks for sets of stable quasi-isodynamic boundaries that trade compactness (a low "
                     "aspect ratio) against simpler coils (a long L∇B). A set earns the area it adds to the community "
                     "front of every set sent so far.",
}

# Every term the explanation uses, defined once. The page shows the ones its track needs.
TERMS = {
    "elongation": ("Maximum elongation", "How stretched the most stretched cross-section is: the long axis of an "
                   "ellipse fitted to it, divided by the short axis, measured on the verifier's grid. A circle has 1."),
    "lgradb": ("L∇B", "The magnetic gradient length: the shortest distance, relative to the plasma's size, over "
               "which the field strength changes appreciably. Longer means a smoother field, which simpler coils "
               "can make."),
    "violation": ("Normalised violation", "How far a value lies past its bound, as a fraction of the bound. Up to "
                  "0.01 is tolerated; past that the entry is not feasible and scores 0."),
    "robust": ("Robust", "Every normalised violation is at most 0.008, below the 0.01 tolerance."),
    "periods": ("Field periods", "A stellarator repeats its shape this many times around the torus."),
    "modes": ("Fourier modes m, n", "The boundary is written as a sum of waves: m counts waves the short way round, "
              "n the long way round within one field period. Higher modes mean finer detail."),
    "aspect": ("Aspect ratio", "The major radius divided by the minor radius. Lower is more compact."),
    "hypervolume": ("Hypervolume", "The area a set of points covers in the plane of aspect ratio and L∇B, counted "
                    "from the reference point (aspect ratio 20, L∇B −1). More area means better trade-offs."),
    "front": ("Community front", "The best trade-offs anyone has sent: points that no other point beats on both "
              "aspect ratio and L∇B. A set earns credit for the area it adds to it."),
    "qi": ("Quasi-isodynamic", "A stellarator field shaped so that trapped particles drift neither in nor out on "
           "average; the design family of Wendelstein 7-X."),
    "record": ("Record", "An entry with a higher official score than every entry before it (on S3: one that added "
               "area to the community front)."),
}
BOARD_TERMS = {
    "s1-geometrical": ("elongation", "violation", "robust", "record", "aspect", "periods", "modes"),
    "s2-simple-to-build": ("lgradb", "qi", "violation", "robust", "record", "aspect", "periods", "modes"),
    "s3-mhd-stable": ("front", "hypervolume", "aspect", "lgradb", "qi", "violation", "robust", "record"),
}

TRACE_COLUMNS = ("step", "time", "fidelity", "objective", "score", "max_violation", "status", "note")


SUPERSCRIPT = str.maketrans("-0123456789", "⁻⁰¹²³⁴⁵⁶⁷⁸⁹")


def num(v: float | None, digits: int = 4) -> str:
    """A number as a reader expects it: fixed decimals, at least two significant digits, no exponent."""
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "unknown"
    if v == 0:
        return "0"
    a = abs(v)
    if a < 1e-6:  # float residue such as 8.9e-16: two digits, not sixteen zeros
        m, e = f"{v:.1e}".split("e")
        return f"{m.replace('-', '−')} × 10{str(int(e)).translate(SUPERSCRIPT)}"
    if a >= 100:
        s = f"{v:.2f}"
    elif a >= 1e-3:
        s = f"{v:.{digits}f}"
    else:
        s = f"{v:.{max(2, -math.floor(math.log10(a)) + 1)}f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s.replace("-", "−")


def num_pair(a: float, b: float, digits: int = 4) -> tuple[str, str]:
    """Two numbers with enough decimals that a change between them shows (285.2477 and 285.2709, not 285.25 twice)."""
    for d in range(digits, 10):
        x, y = f"{a:.{d}f}", f"{b:.{d}f}"
        if x != y or a == b:
            break
    return x.replace("-", "−"), y.replace("-", "−")


def num_near(v: float | None, marks=()) -> str:
    """num(v), with more digits when it would print as one of `marks` without being it: 0.008000009, not 0.008,
    beside a 0.008 robust margin."""
    s = num(v)
    if v is None or (isinstance(v, float) and math.isnan(v)) or abs(v) < 1e-6:
        return s
    for m in marks:
        if v != m and float(s.replace("−", "-")) == m:
            for d in range(5, 17):
                x = f"{v:.{d}f}".rstrip("0").rstrip(".")
                if float(x) != m:
                    return x.replace("-", "−")
    return s


def delta(v: float) -> str:
    """A small difference with three significant digits and no exponent: 0.0000536, 0.00198, 0.3653."""
    if v == 0:
        return "0"
    s = f"{abs(v):.{max(4, 2 - math.floor(math.log10(abs(v))))}f}"
    return s.rstrip("0").rstrip(".") if "." in s else s


def description(s: dict) -> str | None:
    """What the submitter said they tried, in their words; imports carry only their file name."""
    d = " ".join((s.get("description") or "").split())
    if not d or (s.get("source") == "hf" and d.startswith("Hugging Face submission ")):
        return None
    return d


def sig(v: float | None, n: int = 6) -> str:
    """n significant digits: 1.17304 and 13.9116, enough to tell neighbouring records apart."""
    if v is None:
        return "unknown"
    return f"{v:.{n}g}".replace("-", "−")


def track(board: Board) -> str:
    return board.title.split()[0]


def _fidelity_name(f: str) -> str:
    return {"official": "the verifier's fidelity", "high_fidelity": "the verifier's fidelity", "high": "the verifier's fidelity",
            "low_fidelity": "low fidelity", "low": "low fidelity", "very_low_fidelity": "very low fidelity",
            "very_low": "very low fidelity", "from_boundary_resolution": "boundary resolution"}.get(f, f or "an unstated fidelity")


def shape_of(boundary: dict | None) -> dict | None:
    """Field periods and the highest Fourier modes in use: coefficients larger than MODE_REL of the major radius."""
    if not boundary or "r_cos" not in boundary:
        return None
    rc, zs = boundary["r_cos"], boundary.get("z_sin") or boundary["r_cos"]
    n0 = (len(rc[0]) - 1) // 2
    r00 = abs(rc[0][n0]) or max(abs(x) for row in rc for x in row) or 1.0
    th = MODE_REL * r00
    used = [(m, abs(j - n0)) for m in range(len(rc)) for j in range(len(rc[0]))
            if abs(rc[m][j]) > th or (m < len(zs) and j < len(zs[m]) and abs(zs[m][j]) > th)]
    return {"n_field_periods": boundary.get("n_field_periods"),
            "max_m": max((m for m, _ in used), default=0), "max_n": max((n for _, n in used), default=0),
            "grid": [len(rc), len(rc[0])], "threshold": th}


def _metric_value(c, metrics: dict) -> float | None:
    if c.metric == "log10_qi":
        q = metrics.get("qi")
        return math.log10(q) if q else None
    v = metrics.get(c.metric)
    if v is None:
        return None
    return abs(v) if c.metric == "edge_rotational_transform_over_n_field_periods" else v


def checks(board: Board, result: dict | None) -> list[dict]:
    """One entry per constraint with the value, the bound, the room left and a sentence."""
    if not result or not result.get("metrics"):
        return []
    out = []
    viols = result.get("violations") or []
    for i, c in enumerate(board.constraints):
        v = _metric_value(c, result["metrics"])
        viol = viols[i] if i < len(viols) else None
        if v is None:
            continue
        nv = num_near(viol, (board.tolerance, board.robust_margin)) if viol is not None else "unknown"
        slack = (c.target - v) if c.sense == "<=" else (v - c.target)
        word = "at most" if c.sense == "<=" else "at least"
        if viol is not None and viol <= 0:
            state, verdict = "holds", f"holds, {num(slack)} to spare"
        elif viol is not None and viol <= board.tolerance:
            state = "within tolerance"
            verdict = f"over by {num(-slack)}, normalised violation {nv}, within the {num(board.tolerance)} tolerance"
        else:
            state = "broken"
            verdict = f"over by {num(-slack)}, normalised violation {nv}, above the {num(board.tolerance)} tolerance"
        out.append({"label": c.name, "metric": c.metric, "value": v, "bound": c.target, "sense": c.sense,
                    "slack": slack, "violation": viol, "state": state,
                    "sentence": f"{c.name[0].upper() + c.name[1:]} {num(v)}, must be {word} {num(c.target)}: "
                                f"{verdict}."})
    return out


def binding(cs: list[dict]) -> dict | None:
    """The constraint with the largest normalised violation, i.e. the least room left."""
    cs = [c for c in cs if c.get("violation") is not None]
    return max(cs, key=lambda c: c["violation"]) if cs else None


def feasible(s: dict, board: Board) -> bool | None:
    f = s.get("feasibility")
    return None if f is None else f <= board.tolerance


def _short_reason(reason: str) -> str:
    r = (reason or "").strip()
    r = re.sub(r"^(forward model failed|REJECTED \(schema\)):\s*", "", r)
    r = re.sub(r"^[A-Za-z]+Error:\s*", "", r)
    return (r[:90].rstrip(" .,;") + "…") if len(r) > 90 else r.rstrip(".")


def headline(s: dict, board: Board) -> str:
    """One line for titles and list rows; needs only the fields a list row carries."""
    t = track(board)
    status = s.get("status")
    if status in ("rejected", "fault"):
        return f"Rejected on {t}: {_short_reason(s.get('reason') or 'no reason given')}"
    if status in ("queued", "running"):
        return f"Waiting for the verifier on {t}"
    if board.multi:
        n = s.get("n_boundaries")
        what = f"{t} set of {n:,} boundar{'y' if n == 1 else 'ies'}" if n else f"{t} set"
        if (s.get("credit") or 0) > 0:
            return f"{what}; added {num(s['credit'])} to the front"
        return f"{what}; added no new area"
    o = OBJECTIVES.get(board.objective_metric)
    val = f"{o['short']} {sig(s.get('objective'))}" if o and s.get("objective") is not None else \
        f"score {sig(s.get('score'))}"
    if feasible(s, board) is False or (s.get("score") == 0 and (s.get("feasibility") or 0) > board.tolerance):
        return f"{t} entry, not feasible: largest violation {num_near(s.get('feasibility'), (board.tolerance,))}"
    if s.get("record"):
        if not s.get("prev_record"):
            return f"First {t} record: {val}"
        return f"New {t} record: {val}"
    return f"{t} entry: {val}"


# reverify.status from the re-run of the imported history; absent means not re-run yet.
RERUN = {
    "matched": ("reran-matched", "It was imported from the Hugging Face leaderboard and checked here: the pinned "
                                 "verifier re-ran it and matched the imported result."),
    "differs": ("reran-differs", "It was imported from the Hugging Face leaderboard and re-run here with the pinned "
                                 "verifier; the results differ"),
    "failed": ("reran-failed", "It was imported from the Hugging Face leaderboard; the re-run here failed, so the "
                               "imported result stands unchecked"),
    "unstable": ("reran-unstable", "It was imported from the Hugging Face leaderboard; the re-run here gave "
                                   "different results on two runs, so it is not settled"),
    "unfinished": ("reran-partial", "It was imported from the Hugging Face leaderboard; the re-run here has not "
                                    "finished"),
    "partial": ("reran-partial", "It was imported from the Hugging Face leaderboard; the re-run here has not "
                                 "finished"),
}


def evidence(s: dict) -> dict:
    """Where the verdict comes from: checked here (verified, or re-run and matched) or scored elsewhere."""
    rv = s.get("reverify") or {}
    if s.get("source") == "hf":
        status = rv.get("status") or rv.get("state")
        status = {"differed": "differs"}.get(status, status)
        if status in RERUN:
            st, text = RERUN[status]
            if status == "differs" and rv.get("delta") is not None:
                text += f" by up to {sig(rv['delta'], 3)}"
            if st == "reran-partial" and rv.get("total"):
                text += f": {rv.get('done', 0):,} of {rv['total']:,} boundaries checked so far"
            return {"state": st, "text": text + ("" if text.endswith(".") else ".")}
        if verdicts.own_receipt(s):
            return {"state": "verified", "text": "It was imported from the Hugging Face leaderboard and checked here: "
                                                 "the pinned verifier re-ran it and wrote its own receipt."}
        return {"state": "imported",
                "text": "It was scored on the Hugging Face leaderboard and imported; it has not been checked here yet."}
    rc = s.get("receipt") or {}
    if s.get("status") in ("queued", "running"):
        return {"state": "pending", "text": "The verifier has not finished yet."}
    second = (rc.get("second_run") or {}).get("match")
    return {"state": "verified",
            "text": "Checked here: the pinned verifier scored it" + (", twice, with identical results." if second
                                                                    else ".")}


def _value(board: Board, rec: dict | None) -> str:
    """A record as its physical quantity with the score beside it: "L∇B 13.9116 (score 0.69558)"."""
    if not rec:
        return "unknown"
    o = OBJECTIVES.get(board.objective_metric)
    if o and rec.get("objective") is not None:
        return f"{o['short']} {sig(rec['objective'])} (score {sig(rec['value'])})"
    return sig(rec.get("value"))


def summary(s: dict, board: Board, ctx: dict | None = None) -> list[str]:
    """What the track asks, what this entry achieved, whether it counts, how it compares, then its shape."""
    ctx = ctx or {}
    out: list[str] = [TRACK_ASK.get(board.id) or board.summary or board.title]
    t = track(board)
    status = s.get("status")
    shp = ctx.get("shape")
    if status in ("rejected", "fault"):
        out.append(f"This entry was not counted: {_short_reason(s.get('reason') or 'the verifier gave no reason')}.")
        out.append(evidence(s)["text"])
        return out
    if status in ("queued", "running"):
        return out + ["The verifier has not finished with this submission yet."]

    if board.multi:
        n = s.get("n_boundaries") or 0
        nc, nf, nout = ctx.get("n_counting"), ctx.get("n_feasible"), ctx.get("n_outside_box")
        sets = f"This entry is a set of {n:,} boundar{'y' if n == 1 else 'ies'}"
        if nc is None:
            out.append(sets + ".")
        else:
            count = ("all of them count" if nc == n else "none of them count" if nc == 0 else
                     f"{nc:,} of them count")
            out.append(f"{sets}, and {count}.")
            out.append(f"A boundary counts when its aspect ratio is below {num(pareto.REFERENCE_POINT[1])} "
                       "and its constraints hold within the tolerance.")
            if nout:
                out.append(f"{nout:,} {'has' if nout == 1 else 'have'} an aspect ratio of "
                           f"{num(pareto.REFERENCE_POINT[1])} or more.")
            if nf is not None and nf < n:
                out.append(f"{n - nf:,} {'breaks' if n - nf == 1 else 'break'} a constraint.")
        out.append(f"On their own they cover a hypervolume of {num(s.get('score'))}.")
        credit, before = s.get("credit") or 0, s.get("prev_record")
        if credit > 0:
            if before:
                x, y = num_pair(before, before + credit)
                grown = f", which grew from {x} to {y}"
            else:
                grown = ""
            out.append(f"When it landed it added {num(credit)} of new area to the community front{grown}.")
        else:
            out.append("It added no new area: the community front already covered every point in it.")
        then, now = ctx.get("points_on_front_then"), ctx.get("points_on_front_now")
        had = ctx.get("points_already_on_front") or 0
        copies = (f"{had:,} of its points {'was a copy' if had == 1 else 'were copies'} of points already on the "
                  "front, sent earlier, so they added nothing.")
        if then is not None and now is not None:
            if then == 0:
                out.append("None of its points joined the community front when it landed.")
                if had:
                    out.append(copies)
            else:
                if then == 1:
                    still = "it still is today" if now else "it is not on it today"
                else:
                    still = ("none are today" if now == 0 else "all still are" if now == then else
                             f"{now:,} still {'is' if now == 1 else 'are'} today")
                out.append(f"When it landed, {then:,} of its points joined the community front; {still}.")
                if had:
                    out.append("Another " + copies)
        elif now is not None:
            out.append("None of its points are on the community front today." if now == 0 else
                       f"{now:,} of its points {'is' if now == 1 else 'are'} on the community front today.")
        if s.get("robust") and nc:
            out.append(f"The {nc:,} that count are robust: every normalised violation among them is at most "
                       f"{num(board.robust_margin)}.")
        out.append(evidence(s)["text"])
        return out

    o = OBJECTIVES.get(board.objective_metric)
    fv, cs = s.get("feasibility"), ctx.get("checks") or []
    nfv = num_near(fv, (board.tolerance, board.robust_margin))
    infeasible = fv is not None and fv > board.tolerance
    if o and s.get("objective") is not None:
        out.append(f"This entry's {o['name']} is {sig(s['objective'])}." if infeasible else
                   f"This entry's {o['name']} is {sig(s['objective'])}, which gives a score of {sig(s.get('score'))} "
                   f"({o['formula']}).")
    if infeasible:
        broken = [c["label"] for c in cs if c["state"] == "broken"]
        which = (f"the constraint{'s' if len(broken) > 1 else ''} on {_and(broken)}" if broken else "a constraint")
        out.append(f"It breaks {which}: the "
                   f"largest normalised violation is {nfv} and at most {num(board.tolerance)} is allowed, "
                   "so it scores 0.")
    elif cs:
        b = binding(cs)
        if b and b["violation"] > 0:
            out.append(f"All {len(cs)} constraints are within the tolerance; {b['label']} is furthest past its bound.")
        else:
            out.append(f"All {len(cs)} constraints hold" + (f"; the closest to its bound is {b['label']}." if b else "."))
    elif fv is not None:
        out.append(f"Its largest normalised constraint violation is {nfv}; up to {num(board.tolerance)} is "
                   "allowed, so it counts.")
    if s.get("robust") and not infeasible:
        out.append(f"It is robust: every normalised violation is at most {num(board.robust_margin)}.")

    par = ctx.get("parent")
    before, today = ctx.get("record_before"), ctx.get("record_today")
    pval = (_value(board, {"objective": par.get("objective"), "value": par["score"]})
            if par and par.get("score") is not None else None)
    held = bool(pval and before and par["id"] == before["id"] and not s.get("record") and not infeasible
                and before["value"] > (s.get("score") or 0))
    if held:
        still = today and today.get("id") == par["id"]
        out.append(f"It did not set a record: its parent, {pval} by {_name(par.get('handle'))} ({par['id']}), was the "
                   f"record when this was sent{' and still is' if still else ''}, and scores "
                   f"{delta(par['score'] - (s.get('score') or 0))} more.")
        before = None
        if still:
            today = None
    elif pval and s.get("score") is not None:
        d = (s.get("score") or 0) - par["score"]
        how = "the same score as" if d == 0 else f"a score {delta(d)} {'above' if d > 0 else 'below'}"
        out.append(f"It has {how} its parent, {pval} by {_name(par.get('handle'))} ({par['id']}).")

    if s.get("record"):
        if not s.get("prev_record"):
            out.append(f"It was the first feasible entry on {t}, so it set the first record.")
        else:
            by = f" by {_name(before['handle'])}" if before and before.get("handle") else ""
            out.append(f"It set a record: its score is {delta(s.get('credit') or 0)} above the record before it, "
                       f"{_value(board, before) if before else sig(s['prev_record'])}{by}.")
    elif not infeasible and before:
        gap = before["value"] - (s.get("score") or 0)
        if gap == 0:
            out.append(f"It tied the record when it was sent ({_value(board, before)}); a tie goes to the earlier "
                       "entry, so this one is not a record.")
        elif gap < 0:
            out.append(f"Its score is {delta(-gap)} above the record when it was sent ({_value(board, before)}), but it "
                       "is not a record: records are decided in the order entries landed.")
        elif today and today.get("id") == before.get("id"):
            out.append(f"It did not set a record: the record, {_value(board, before)} by "
                       f"{_name(before.get('handle'))}, scores {delta(gap)} more, and it already held the record when "
                       "this was sent.")
        else:
            out.append(f"It did not set a record: the record when it was sent, {_value(board, before)}, scored "
                       f"{delta(gap)} more.")
    if today and not (before and not s.get("record") and today.get("id") == before.get("id")):
        if today.get("id") == s.get("id"):
            out.append("It is still the record.")
        elif not infeasible or s.get("record"):
            gap = today["value"] - (s.get("score") or 0)
            out.append(f"The record today is {_value(board, today)} by {_name(today.get('handle'))}, "
                       f"{delta(abs(gap))} {'above' if gap >= 0 else 'below'} this entry's score.")
    if shp:
        out.append(f"Shape: {shp['n_field_periods']} field periods, Fourier modes up to m = {shp['max_m']}, "
                   f"n = {shp['max_n']}.")
    out.append(evidence(s)["text"])
    return out


def terms(board: Board) -> list[dict]:
    return [{"term": TERMS[k][0], "meaning": TERMS[k][1]} for k in BOARD_TERMS.get(board.id, ()) if k in TERMS]


def _and(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _name(h: str | None) -> str:
    return (h or "unknown").removeprefix("hf:")


def method_sections(text: str | None) -> dict:
    """Split a METHOD.md into its headed sections; report which of the fixed headings are present."""
    text = re.sub(r"<!--.*?-->", "", text or "", flags=re.S)
    if not text.strip():
        return {"sections": [], "structured": False, "missing": list(METHOD_HEADINGS)}
    sections, cur, buf = [], None, []
    for line in text.splitlines():
        m = re.match(r"^#{1,3}\s+(.*?)\s*$", line)
        if m:
            if cur is not None or "".join(buf).strip():
                sections.append({"title": cur or "Notes", "text": "\n".join(buf).strip()})
            cur, buf = m.group(1).strip(), []
        else:
            buf.append(line)
    if cur is not None or "".join(buf).strip():
        sections.append({"title": cur or "Notes", "text": "\n".join(buf).strip()})
    known = {h.lower(): h for h in METHOD_HEADINGS}
    found = {known[s["title"].lower()] for s in sections if s["title"].lower() in known and s["text"]}
    return {"sections": sections, "structured": bool(found),
            "missing": [h for h in METHOD_HEADINGS if h not in found]}


def _ts(v: str) -> float | None:
    try:
        return float(v)
    except ValueError:
        try:
            return datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None


OFFICIAL_FIDELITY = {"official", "high_fidelity", "high"}
YES, NO = {"yes", "true", "1", "y"}, {"no", "false", "0", "n"}


def _row_feasible(r: dict, tolerance: float | None) -> bool | None:
    st = (r.get("status") or "").lower()
    if st in ("feasible", "ok"):
        return True
    if st in ("infeasible", "crash", "fault", "error"):
        return False
    f = (r.get("feasible") or "").strip().lower()
    if f in YES:
        return True
    if f in NO:
        return False
    try:
        return float(r.get("max_violation", "")) <= tolerance if tolerance is not None else None
    except ValueError:
        return None


def _same(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-9 * max(1.0, abs(b))


def _row_name(r: dict, i: int) -> str:
    return r.get("step") or " ".join(x for x in (r.get("environment"), r.get("variant")) if x) or str(i + 1)


def trace_summary(tsv: str | None, higher_is_better: bool = True, tolerance: float | None = None,
                  verified: float | None = None) -> dict | None:
    """Read the submitter's log (v1 columns or an older layout). "Best so far" counts only feasible runs at the
    verifier's fidelity, and only changes that show at six significant digits; other fidelities are reported
    apart, since their scores do not compare with a verdict. With `verified`, it also finds the run whose score
    is the verified one, which is the submitted design when the log contains it."""
    if not tsv or not tsv.strip():
        return None
    lines = [ln.split("\t") for ln in tsv.strip().splitlines() if ln.strip() and not ln.startswith("#")]
    if len(lines) < 2:
        return None
    head = [h.strip().lower() for h in lines[0]]
    rows = [dict(zip(head, (x.strip() for x in r))) for r in lines[1:]]
    col = next((c for c in ("score", "merit", "objective", "value") if c in head), None)
    out: dict = {"n": len(rows), "columns": head, "v1": all(c in head for c in TRACE_COLUMNS[:7]),
                 "by_fidelity": {}, "crashes": 0, "improvements": [], "duration_s": None, "metric": col,
                 "n_official_feasible": 0, "best": None, "best_other": None, "verdict_run": None,
                 "self_reported": True}
    for r in rows:
        f = r.get("fidelity") or ""
        if f:
            out["by_fidelity"][f] = out["by_fidelity"].get(f, 0) + 1
        if (r.get("status") or "").lower() in ("crash", "fault", "error"):
            out["crashes"] += 1
    if "time" in head:
        ts = [t for t in (_ts(r.get("time", "")) for r in rows) if t is not None]
        if len(ts) >= 2:
            out["duration_s"] = max(ts) - min(ts)
    if col:
        better = (lambda v, b: v > b) if higher_is_better else (lambda v, b: v < b)
        best = None
        for i, r in enumerate(rows):
            try:
                v = float(r.get(col, ""))
            except ValueError:
                continue
            if not _row_feasible(r, tolerance):
                continue
            if (r.get("fidelity") or "").lower() in OFFICIAL_FIDELITY:
                out["n_official_feasible"] += 1
                if verified is not None and out["verdict_run"] is None and _same(v, verified):
                    out["verdict_run"] = {"step": _row_name(r, i), "value": v}
                if best is None or better(v, best):
                    best = v
                    if not out["improvements"] or sig(v) != sig(out["improvements"][-1]["value"]):
                        out["improvements"].append({"step": _row_name(r, i), "value": v, "note": r.get("note", "")})
            else:
                o = out["best_other"]
                if o is None or better(v, o["value"]):
                    out["best_other"] = {"value": v, "fidelity": r.get("fidelity") or "unstated"}
        out["best"] = best
    out["sentence"] = _trace_sentence(out)
    return out


def _duration(sec: float) -> str:
    if sec < 90:
        return f"{round(sec)} s"
    if sec < 5400:
        return f"{round(sec / 60)} min"
    h, m = divmod(round(sec / 60), 60)
    return f"{h} h {m} min" if m else f"{h} h"


def _trace_sentence(t: dict) -> str:
    parts = [f"The submitter's own log lists {t['n']:,} evaluation{'s' if t['n'] != 1 else ''}"
             + (f" over {_duration(t['duration_s'])}" if t.get("duration_s") else "")]
    if len(t["by_fidelity"]) == 1 and sum(t["by_fidelity"].values()) == t["n"]:
        parts[0] += f", all at {_fidelity_name(next(iter(t['by_fidelity'])))}"
    elif t["by_fidelity"]:
        parts[0] += ": " + ", ".join(f"{n:,} at {_fidelity_name(f)}" for f, n in
                                     sorted(t["by_fidelity"].items(), key=lambda kv: -kv[1]))
    out = parts[0] + "."
    imp, m, n = t["improvements"], t["metric"] or "value", t["n_official_feasible"]
    if n == 0:
        out += " None of its runs is a feasible run at the verifier's fidelity."
    elif n == 1:
        out += f" Its one feasible run at the verifier's fidelity has a {m} of {sig(imp[0]['value'])}."
    elif len(imp) > 1:
        out += (f" Among its {n:,} feasible runs at the verifier's fidelity, the best {m} improved {len(imp) - 1} "
                f"time{'s' if len(imp) != 2 else ''}, from {sig(imp[0]['value'])} to {sig(imp[-1]['value'])}.")
    else:
        out += f" The best {m} among its {n:,} feasible runs at the verifier's fidelity is {sig(t['best'])}."
    v = t.get("verdict_run")
    if v:
        where = f"at step {v['step']}" if v["step"].isdigit() else v["step"]
        out += f" Its run {where} has the same {m} as the verifier, {sig(v['value'])}."
    if t.get("best_other"):
        o = t["best_other"]
        out += (f" At {_fidelity_name(o['fidelity'])} its best feasible {m} was {num(o['value'])}; scores at other "
                "fidelities do not compare with the verified one.")
    if t["crashes"]:
        out += f" {t['crashes']:,} run{'s' if t['crashes'] != 1 else ''} crashed."
    return out


def trace_check(t: dict | None, s: dict, board: Board) -> str | None:
    """How the log's claims sit against the verdict; None when they agree or there is nothing to compare."""
    if not t or s.get("status") != "accepted" or board.multi or t.get("metric") != "score":
        return None
    verified = s.get("score")
    if verified is None:
        return None
    if (s.get("feasibility") or 0) > board.tolerance:
        if t["improvements"] or t.get("best_other"):
            return ("The verifier found the submitted design not feasible (it scores 0), although the log reports "
                    "feasible runs. The log is the submitter's own record and was not checked.")
        return None
    if t.get("best") is not None and not t.get("verdict_run") and not _same(t["best"], verified):
        return (f"The verifier scored the submitted design {sig(verified)}. No feasible run in the log at the "
                f"verifier's fidelity has that score; its best is {sig(t['best'])}. The log is the submitter's own "
                "record and was not checked.")
    return None


def _bib(text: str) -> str:
    """Text safe inside a BibTeX field under plain LaTeX: no unescaped specials, maths in maths mode."""
    text = text.replace("\\", " ").replace("{", "(").replace("}", ")")
    for a, b in (("&", "\\&"), ("%", "\\%"), ("#", "\\#"), ("_", "\\_"), ("$", "\\$"),
                 ("L∇B", "L$\\nabla$B"), ("∇", "$\\nabla$"), ("−", "-")):
        text = text.replace(a, b)
    return text


def citation(s: dict, board: Board, base_url: str, head: str | None = None) -> dict:
    """BibTeX and plain text naming the commit, the receipt hash and the attestation when they exist. Imported
    entries cite the Hugging Face leaderboard where they appeared, with Ignition as the place they were found."""
    sid = s["id"]
    url = f"{base_url.rstrip('/')}/s/{sid}"
    created = datetime.fromtimestamp(s.get("created") or 0, timezone.utc)
    commit = ((s.get("repo") or {}).get("commit") or {}).get("sha")
    rc = s.get("receipt") or {}
    ph = s.get("payload_hash") or ""
    rhash = rc.get("results_sha256") or rc.get("payload_sha256") or (ph if re.fullmatch(r"[0-9a-f]{64}", ph) else None)
    rv = s.get("reverify") or {}
    att = rc.get("attestation_url") or rv.get("attestation_url") or next(iter(rv.get("attestations") or []), None)
    person = _name(s.get("handle"))
    agent = s.get("agent") or ""
    if s.get("model"):
        agent = f"{agent} ({s['model']})" if agent else s["model"]
    title = head or headline(s, board)
    imported = s.get("source") == "hf"
    notes = [f"Track {track(board)} ({board.id}), submission {sid}"]
    if imported and s.get("source_url"):
        notes.append(f"original result {s['source_url']}")
    if commit:
        notes.append(f"records commit {commit}")
    if rhash:
        notes.append(f"{'results' if rc.get('results_sha256') else 'payload'} sha256 {rhash}")
    if att:
        notes.append(f"attestation {att}")
    if agent:
        notes.append(f"agent {agent}")
    imp = ((s.get("repo") or {}).get("imported") or {}) if imported else {}
    when_imported = None
    if imp.get("not_before"):
        a = datetime.fromisoformat(imp["not_before"]).strftime("%d %b %Y")
        b = datetime.fromisoformat(imp["not_after"]).strftime("%d %b %Y") if imp.get("not_after") else None
        when_imported = f"on {a}" if b in (None, a) else f"between {a} and {b}"
        notes.insert(1, f"submitted to Hugging Face {created.strftime('%d %b %Y')}, imported into Ignition "
                        f"{when_imported}")
    where = ("ConStellaration leaderboard on Hugging Face, as recorded by Ignition" if imported else "Ignition")
    key = re.sub(r"[^A-Za-z0-9]+", "", person)[:20] + created.strftime("%Y") + "_" + re.sub(r"[^A-Za-z0-9]", "", sid)
    bib = ("@misc{" + key + ",\n"
           f"  author = {{{{{_bib(person)}}}}},\n"
           f"  title = {{{{{_bib(title)}}}}},\n"
           f"  howpublished = {{{_bib(where)}, \\url{{{url}}}}},\n"
           f"  year = {{{created.year}}},\n"
           f"  month = {created.strftime('%b').lower()},\n"
           f"  note = {{{_bib('; '.join(notes))}}}\n"
           "}")
    said = [n for n in notes[1:] if not n.startswith("agent ")]
    said = [n for n in said if not n.startswith("submitted to Hugging Face ")]
    if imported:
        place = (f"Scored on the ConStellaration leaderboard on Hugging Face, {created.strftime('%d %b %Y')}"
                 + (f"; imported into Ignition {when_imported}" if when_imported else "; recorded by Ignition"))
    else:
        place = f"Ignition, {created.strftime('%d %b %Y')}"
    text = (f"{person}{' with ' + agent if agent else ''} ({created.year}). {title}. {place}. {url}. "
            + "; ".join(said) + ("." if said else ""))
    return {"bibtex": bib, "text": text.replace(" .", "."), "url": url}


def explain(s: dict, board: Board, ctx: dict | None = None, base_url: str = "https://ignition.cafe") -> dict:
    ctx = dict(ctx or {})
    payload = s.get("payload")
    first = payload[0] if isinstance(payload, list) and payload else (payload if isinstance(payload, dict) else None)
    if not board.multi:
        ctx.setdefault("shape", shape_of(first))
    res = s.get("results") if isinstance(s.get("results"), list) else None
    if not board.multi:
        ctx.setdefault("checks", checks(board, res[0] if res else None))
    head = headline(s, board)
    cs = ctx.get("checks") or []
    b = binding(cs)
    return {"headline": head, "description": description(s), "summary": summary(s, board, ctx),
            "evidence": evidence(s), "kind": verdicts.kind(s),
            "checks": cs, "binding": b["label"] if b else None, "shape": ctx.get("shape"),
            "context": {k: ctx.get(k) for k in ("record_before", "record_today", "parent", "children", "n_feasible",
                                                "n_counting", "n_outside_box", "points_on_front_then",
                                                "points_already_on_front", "points_on_front_now")
                        if ctx.get(k) is not None},
            "terms": terms(board), "method": method_sections(s.get("method")),
            "citation": citation(s, board, base_url, head)}
