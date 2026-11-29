"""Plain-language explanation of a submission, generated from its data.

Every sentence states a fact the record holds, with its number; when a fact is not known the text says so.
The API, the MCP server and the static site all serve this text, so people and agents read the same words.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timezone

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

TRACE_COLUMNS = ("step", "time", "fidelity", "objective", "score", "max_violation", "status", "note")


def num(v: float | None, digits: int = 4) -> str:
    """A number as a reader expects it: fixed decimals, at least two significant digits, no exponent."""
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "unknown"
    if v == 0:
        return "0"
    a = abs(v)
    if a >= 100:
        s = f"{v:.2f}"
    elif a >= 1e-3:
        s = f"{v:.{digits}f}"
    else:
        s = f"{v:.{max(2, -math.floor(math.log10(a)) + 1)}f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s.replace("-", "−")


def track(board: Board) -> str:
    return board.title.split()[0]


def _fidelity_name(f: str) -> str:
    return {"official": "the verifier's fidelity", "high_fidelity": "the verifier's fidelity",
            "low_fidelity": "low fidelity", "very_low_fidelity": "very low fidelity",
            "from_boundary_resolution": "boundary resolution"}.get(f, f or "unknown fidelity")


def shape_of(boundary: dict | None) -> dict | None:
    """Field periods and the highest Fourier modes actually used (non-zero) in one boundary."""
    if not boundary or "r_cos" not in boundary:
        return None
    rc, zs = boundary["r_cos"], boundary.get("z_sin") or boundary["r_cos"]
    n0 = (len(rc[0]) - 1) // 2
    used = [(m, abs(j - n0)) for m in range(len(rc)) for j in range(len(rc[0]))
            if abs(rc[m][j]) > 0 or abs(zs[m][j]) > 0]
    return {"n_field_periods": boundary.get("n_field_periods"),
            "max_m": max((m for m, _ in used), default=0), "max_n": max((n for _, n in used), default=0),
            "grid": [len(rc), len(rc[0])]}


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
        slack = (c.target - v) if c.sense == "<=" else (v - c.target)
        word = "at most" if c.sense == "<=" else "at least"
        if viol is not None and viol <= 0:
            state, verdict = "holds", f"holds, {num(slack)} to spare"
        elif viol is not None and viol <= board.tolerance:
            state = "within tolerance"
            verdict = (f"over by {num(-slack)}, which is within the tolerance "
                       f"({num(viol)} of the bound; up to {num(board.tolerance)} is allowed)")
        else:
            state = "broken"
            verdict = (f"over by {num(-slack)} ({num(viol)} of the bound; only {num(board.tolerance)} "
                       "is allowed)")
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
    val = f"{o['short']} {num(s.get('objective'))}" if o and s.get("objective") is not None else \
        f"score {num(s.get('score'))}"
    if feasible(s, board) is False or (s.get("score") == 0 and (s.get("feasibility") or 0) > board.tolerance):
        return f"{t} entry, not feasible: largest violation {num(s.get('feasibility'))}"
    if s.get("record"):
        if not s.get("prev_record"):
            return f"First {t} record: {val}"
        return f"New {t} record: {val}"
    return f"{t} entry: {val}"


def state(s: dict, board: Board) -> str:
    """The one-word verdict a list shows: verified, imported, reran-*, infeasible, rejected, fault, queued, running."""
    st = s.get("status")
    if st != "accepted":
        return st or "queued"
    if not board.multi and feasible(s, board) is False:
        return "infeasible"
    return evidence(s)["state"]


def evidence(s: dict) -> dict:
    """Where the verdict comes from, as a state and a sentence. `reverify` is filled by the re-run, if any."""
    rv = s.get("reverify") or {}
    if s.get("source") == "hf":
        state = rv.get("state")
        if state == "matched":
            return {"state": "reran-matched",
                    "text": "It was imported from the Hugging Face leaderboard and re-run here with the pinned "
                            "verifier; the results matched."}
        if state == "differed":
            return {"state": "reran-differed",
                    "text": "It was imported from the Hugging Face leaderboard and re-run here with the pinned "
                            f"verifier; the results differ{': ' + rv['detail'] if rv.get('detail') else ''}."}
        if state == "failed":
            return {"state": "reran-failed",
                    "text": "It was imported from the Hugging Face leaderboard; the re-run here failed"
                            f"{': ' + rv['detail'] if rv.get('detail') else ''}."}
        return {"state": "imported",
                "text": "The result comes from the Hugging Face leaderboard (constellaration 0.2.6); it has not "
                        "been re-run here yet."}
    rc = s.get("receipt") or {}
    if s.get("status") in ("queued", "running"):
        return {"state": "pending", "text": "The verifier has not finished yet."}
    second = (rc.get("second_run") or {}).get("match")
    return {"state": "verified",
            "text": "Verified here by the pinned verifier" + (", run twice with identical results." if second
                                                               else ".")}


def summary(s: dict, board: Board, ctx: dict | None = None) -> list[str]:
    """Two to six sentences: what it is, what it achieved, why it counts or not, how it compares."""
    ctx = ctx or {}
    out: list[str] = []
    t = track(board)
    status = s.get("status")
    shp = ctx.get("shape")
    if status in ("rejected", "fault"):
        out.append(f"Not counted: {_short_reason(s.get('reason') or 'the verifier gave no reason')}.")
        out.append(evidence(s)["text"])
        return out
    if status in ("queued", "running"):
        return ["The verifier has not finished with this submission yet."]

    if board.multi:
        n = s.get("n_boundaries") or 0
        nf = ctx.get("n_feasible")
        out.append(f"A set of {n:,} boundar{'y' if n == 1 else 'ies'}"
                   + (f", {'all' if nf == n else f'{nf:,}'} within tolerance." if nf is not None else "."))
        out.append(f"Together they cover a hypervolume of {num(s.get('score'))}, the number the S3 leaderboard "
                   "on Hugging Face ranks by.")
        credit, before = s.get("credit") or 0, s.get("prev_record")
        step = getattr(board, "record_min_gain", 0) or 0
        if credit > 0:
            grown = f", which grew from {num(before)} to {num(before + credit)}" if before else ""
            out.append(f"When it landed it added {num(credit)} of new area to the community front{grown}.")
            if not s.get("record") and step and credit < step:
                out.append(f"That is credited, but a record needs at least {num(step)} of new area.")
        else:
            out.append("It added no new area: the community front already covered every point in it.")
        now = ctx.get("points_on_front_now")
        if now is not None:
            out.append("None of its points are on the community front today." if now == 0 else
                       f"{now:,} of its points {'is' if now == 1 else 'are'} on the community front today.")
        out.append(evidence(s)["text"])
        return out

    if shp:
        out.append(f"One boundary with {shp['n_field_periods']} field periods and Fourier modes up to "
                   f"m = {shp['max_m']}, n = {shp['max_n']}.")
    o = OBJECTIVES.get(board.objective_metric)
    fv, cs = s.get("feasibility"), ctx.get("checks") or []
    if o and s.get("objective") is not None:
        out.append(f"Its {o['name']} is {num(s['objective'])}." if fv is not None and fv > board.tolerance else
                   f"Its {o['name']} is {num(s['objective'])}, which gives a score of {num(s.get('score'))} "
                   f"({o['formula']}).")
    if fv is not None and fv > board.tolerance:
        broken = [c["label"] for c in cs if c["state"] == "broken"]
        out.append(f"It breaks {'the constraint on ' + ', '.join(broken) if broken else 'the constraints'}: the "
                   f"largest normalised violation is {num(fv)} and at most {num(board.tolerance)} is allowed, "
                   "so it scores 0.")
    elif cs:
        b = binding(cs)
        out.append(f"All {len(cs)} constraints hold within the tolerance; the closest to its bound is "
                   f"{b['label']}." if b else f"All {len(cs)} constraints hold.")
    elif fv is not None:
        out.append(f"Its largest normalised constraint violation is {num(fv)}; up to {num(board.tolerance)} is "
                   "allowed.")
    if s.get("robust") and (fv is None or fv <= board.tolerance):
        out.append(f"It would still pass if the tolerance were {num(board.robust_margin)}.")

    before, today = ctx.get("record_before"), ctx.get("record_today")
    feas = fv is None or fv <= board.tolerance
    if s.get("record"):
        if not s.get("prev_record"):
            out.append(f"It was the first feasible entry on {t} and set the first record.")
        else:
            by = f" ({_name(before['handle'])})" if before and before.get("handle") else ""
            out.append(f"It set a record, {num(s.get('credit'))} above the previous record of "
                       f"{num(s['prev_record'])}{by}.")
    elif feas and before:
        gap = before["value"] - (s.get("score") or 0)
        step = getattr(board, "record_min_gain", 0) or 0
        if gap < 0:
            out.append(f"It beat the record of {num(before['value'])} by {num(-gap)}"
                       + (f", less than the {num(step)} a new record needs, so it is credited but is not a record."
                          if step else ", but it is not counted as a record."))
        elif today and today.get("id") == before.get("id"):
            out.append(f"It did not set a record: the record, {num(before['value'])} ({_name(before.get('handle'))}), "
                       f"is {num(gap)} higher; it was already the record when this was sent.")
        else:
            out.append(f"It did not set a record: the record when it was sent was {num(before['value'])}, "
                       f"{num(gap)} higher.")
    if today and not (before and not s.get("record") and today.get("id") == before.get("id")):
        if today.get("id") == s.get("id"):
            out.append("It is still the record.")
        elif feas or s.get("record"):
            gap = today["value"] - (s.get("score") or 0)
            out.append(f"The record today is {num(today['value'])} ({_name(today.get('handle'))}), "
                       f"{num(abs(gap))} {'above' if gap >= 0 else 'below'} this entry.")
    out.append(evidence(s)["text"])
    return out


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


def trace_summary(tsv: str | None, higher_is_better: bool = True) -> dict | None:
    """Read a trace (v1 columns or an older layout) into counts, duration, improvements and crashes."""
    if not tsv or not tsv.strip():
        return None
    lines = [ln.split("\t") for ln in tsv.strip().splitlines() if ln.strip() and not ln.startswith("#")]
    if len(lines) < 2:
        return None
    head = [h.strip().lower() for h in lines[0]]
    rows = [dict(zip(head, (x.strip() for x in r))) for r in lines[1:]]
    col = next((c for c in ("score", "merit", "objective", "value") if c in head), None)
    out: dict = {"n": len(rows), "columns": head, "v1": all(c in head for c in TRACE_COLUMNS[:7]),
                 "by_fidelity": {}, "crashes": 0, "improvements": [], "duration_s": None, "metric": col}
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
        best = None
        for i, r in enumerate(rows):
            try:
                v = float(r.get(col, ""))
            except ValueError:
                continue
            if (r.get("status") or "").lower() in ("crash", "fault", "error", "infeasible"):
                continue
            if best is None or (v > best if higher_is_better else v < best):
                best = v
                out["improvements"].append({"step": r.get("step") or str(i + 1), "value": v,
                                            "note": r.get("note", "")})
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
    parts = [f"{t['n']:,} evaluation{'s' if t['n'] != 1 else ''}"
             + (f" over {_duration(t['duration_s'])}" if t.get("duration_s") else "")]
    if len(t["by_fidelity"]) == 1 and sum(t["by_fidelity"].values()) == t["n"]:
        parts[0] += f", all at {_fidelity_name(next(iter(t['by_fidelity'])))}"
    elif t["by_fidelity"]:
        parts[0] += ": " + ", ".join(f"{n:,} at {_fidelity_name(f)}" for f, n in
                                     sorted(t["by_fidelity"].items(), key=lambda kv: -kv[1]))
    out = parts[0] + "."
    imp = t["improvements"]
    if len(imp) > 1:
        out += (f" The best {t['metric']} improved {len(imp) - 1} time{'s' if len(imp) != 2 else ''}, from "
                f"{num(imp[0]['value'])} to {num(imp[-1]['value'])}.")
    if t["crashes"]:
        out += f" {t['crashes']:,} run{'s' if t['crashes'] != 1 else ''} crashed."
    return out


def citation(s: dict, board: Board, base_url: str, head: str | None = None) -> dict:
    """BibTeX and plain text naming the commit, the receipt hash and the attestation when they exist."""
    sid = s["id"]
    url = f"{base_url.rstrip('/')}/s/{sid}"
    created = datetime.fromtimestamp(s.get("created") or 0, timezone.utc)
    commit = ((s.get("repo") or {}).get("commit") or {}).get("sha")
    rc = s.get("receipt") or {}
    ph = s.get("payload_hash") or ""
    rhash = rc.get("results_sha256") or rc.get("payload_sha256") or (ph if re.fullmatch(r"[0-9a-f]{64}", ph) else None)
    att = rc.get("attestation_url") or (s.get("reverify") or {}).get("attestation_url")
    person = _name(s.get("handle"))
    agent = s.get("agent") or ""
    if s.get("model"):
        agent = f"{agent} ({s['model']})" if agent else s["model"]
    title = head or headline(s, board)
    notes = [f"Track {track(board)} ({board.id}), submission {sid}"]
    if commit:
        notes.append(f"records commit {commit}")
    if rhash:
        notes.append(f"{'results' if rc.get('results_sha256') else 'payload'} sha256 {rhash}")
    if att:
        notes.append(f"attestation {att}")
    if agent:
        notes.append(f"agent {agent}")
    key = re.sub(r"[^A-Za-z0-9]+", "", person)[:20] + created.strftime("%Y") + "_" + re.sub(r"[^A-Za-z0-9]", "", sid)
    bib = ("@misc{" + key + ",\n"
           f"  author = {{{person}}},\n"
           f"  title = {{{title}}},\n"
           f"  howpublished = {{Ignition, {url}}},\n"
           f"  year = {{{created.year}}},\n"
           f"  month = {{{created.strftime('%b').lower()}}},\n"
           f"  note = {{{'; '.join(notes)}}}\n"
           "}")
    said = [n for n in notes[1:] if not n.startswith("agent ")]
    text = (f"{person}{' with ' + agent if agent else ''} ({created.year}). {title}. Ignition, "
            f"{created.strftime('%d %b %Y')}. {url}. " + "; ".join(said) + ("." if said else ""))
    return {"bibtex": bib, "text": text.replace(" .", "."), "url": url}


def explain(s: dict, board: Board, ctx: dict | None = None, base_url: str = "https://ignition.cafe") -> dict:
    ctx = dict(ctx or {})
    payload = s.get("payload")
    first = payload[0] if isinstance(payload, list) and payload else (payload if isinstance(payload, dict) else None)
    ctx.setdefault("shape", shape_of(first))
    res = s.get("results") if isinstance(s.get("results"), list) else None
    if not board.multi:
        ctx.setdefault("checks", checks(board, res[0] if res else None))
    head = headline(s, board)
    cs = ctx.get("checks") or []
    b = binding(cs)
    return {"headline": head, "summary": summary(s, board, ctx), "evidence": evidence(s), "state": state(s, board),
            "checks": cs, "binding": b["label"] if b else None, "shape": ctx.get("shape"),
            "context": {k: ctx.get(k) for k in ("record_before", "record_today", "n_feasible",
                                                "points_on_front_now") if ctx.get(k) is not None},
            "method": method_sections(s.get("method")),
            "citation": citation(s, board, base_url, head)}
