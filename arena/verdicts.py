"""What a result is, in one place: every count, pill and badge on the site reads `kind`.

verified    Ignition's pinned verifier wrote a receipt and the result is feasible.
infeasible  Ignition's verifier ran it and a constraint is violated: the score is 0.
hf          Imported from the Hugging Face leaderboard and not re-run here yet. With a re-run, the re-run's
            status: matched counts as Ignition's own receipt; hf-differs, hf-failed, hf-unstable and
            hf-unfinished say what the re-run found.
rejected, fault, queued, running   the verdict as the verifier gave it.
"""

from __future__ import annotations

import json

RERUN = ("matched", "differs", "failed", "unstable", "unfinished")


def _obj(v):
    if isinstance(v, str):
        try:
            return json.loads(v)
        except ValueError:
            return v
    return v


def summary_status(summary) -> str | None:
    """The re-run status a stored re-run summary stands for. Partial or pending runs have no status yet.
    Takes the summary as the store hands it over (text), as a dict, or None."""
    summary = _obj(summary)
    if not isinstance(summary, dict):
        return None
    st = summary.get("state")
    if st == "issues":
        return ("differs" if summary.get("differs") else "failed" if summary.get("fails") else
                "unstable" if summary.get("unstable") else "unfinished")
    return "matched" if st == "match" else st


def brief(summary) -> dict | None:
    """What a list shows of a re-run: status and progress. The signed files are on the submission's own page."""
    summary = _obj(summary)
    st = summary_status(summary)
    if st is None:
        return None
    return {"status": st, "done": summary.get("done"), "total": summary.get("total"),
            "replaced": summary.get("replaced"), "matched": summary.get("match"), "exact": summary.get("exact"),
            "delta": summary.get("max_diff")}


def rerun(s: dict) -> str | None:
    """The status of Ignition's re-run of an imported result, or None when not re-run yet. Read from `reverify`
    on an API document, or from the stored re-run summary on a database row, which has no `reverify`."""
    v = _obj(s.get("reverify"))
    if v is None and isinstance(summary := _obj(s.get("rerun")), dict):
        v = summary_status(summary)
    v = v.get("status") if isinstance(v, dict) else v
    return v if v in RERUN else None


def own_receipt(s: dict) -> bool:
    if s.get("source") != "hf":
        return True
    rc = _obj(s.get("receipt"))
    return rerun(s) == "matched" or bool(isinstance(rc, dict) and rc.get("results_sha256")) or bool(s.get("reverified"))


def kind(s: dict) -> str:
    if s.get("status") != "accepted":
        return s.get("status") or "queued"
    if not own_receipt(s):
        r = rerun(s)
        return f"hf-{r}" if r else "hf"
    return "infeasible" if str(s.get("reason") or "").lower().startswith("infeasible") else "verified"


def counts(rows: list[dict]) -> dict:
    """verified, infeasible, scored by Hugging Face (not re-run or re-run without a match), and the rest."""
    out = {"verified": 0, "infeasible": 0, "hf": 0, "other": 0}
    for r in rows:
        k = kind(r)
        out[k if k in out else "hf" if k.startswith("hf") else "other"] += 1
    return out
