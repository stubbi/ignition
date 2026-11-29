"""Notes on new records: the fact sheet, the checker, the model call, the commit and what the site shows."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

os.environ.setdefault("ARENA_FAKE_EVAL", "1")

import httpx  # noqa: E402
import pytest  # noqa: E402

from arena import record_notes as rn  # noqa: E402
from arena import reports  # noqa: E402
from arena.boards import BOARDS  # noqa: E402
from arena.repo import RecordsRepo  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
S1, S2, S3 = "s1-geometrical", "s2-simple-to-build", "s3-mhd-stable"
DAY = 86400.0
T0 = 1_780_000_000.0  # 28 May 2026

METHOD = """# Blend toward the runner-up

The parent is [hf-000000000002](https://ignition.cafe/api/submissions/hf-000000000002.json), TennysonM's boundary.
I moved its shared Fourier coefficients 10% toward the runner-up and rescaled the m >= 1 modes to bring the
aspect ratio to 10.077. I screened seven variants with VMEC++ at high fidelity before submitting.
"""


def _boundary(k: float = 0.0) -> dict:
    rc, zs = [[0.0] * 9 for _ in range(5)], [[0.0] * 9 for _ in range(5)]
    rc[0][4], rc[1][4], zs[1][4], rc[2][5] = 1.0, 0.15 + k, 0.05, 0.01
    return {"r_cos": rc, "z_sin": zs, "n_field_periods": 3, "is_stellarator_symmetric": True}


def _metrics(lgb: float) -> list[dict]:
    m = {"aspect_ratio": 10.077000003834229, "max_elongation": 5.033055896222726, "qi": 9.92e-05,
         "edge_magnetic_mirror_ratio": 0.2010570225481572, "minimum_normalized_magnetic_gradient_scale_length": lgb}
    return [{"metrics": m, "violations": [0.0077, -0.19, -0.0008, 0.0053, 0.0066], "feasibility": 0.0077,
             "feasible": True, "objective": lgb, "score": lgb / 20, "point": None}]


def _add(repo, sid, board, handle, score, t, source="hf", agent="", model="", method="", parent=None,
         results=None, trace=None, visibility="public"):
    b = BOARDS[board]
    sub = {"id": sid, "handle": handle, "agent": agent, "model": model, "lease": None, "source": source,
           "created": t, "finished": t, "status": "accepted", "reason": "verified", "description":
           (method.splitlines()[0].lstrip("# ") if method else f"Hugging Face submission {sid}.json"),
           "visibility": visibility, "score": score, "objective": score * 20, "feasibility": 0.0077,
           "versions": {}, "results": results, "receipt": None, "payload": [_boundary(score)],
           "payload_hash": "h" + sid, "n_boundaries": 1, "parent": parent, "method": method, "robust": True}
    atts = [{"kind": "trace", "name": "trace.tsv", "content": trace}] if trace else []
    repo.write_submission(sub, b, atts)


TRACE = "variant\tstatus\tscore\nbaseline\tok\t0.6955\nblend-10\tok\t0.6961\nblend-18\tfault\t\n"


@pytest.fixture()
def world(tmp_path):
    """Three S2 records (two imported, one by pull request with an agent), a result that is not a record,
    a private desk entry and an S1 record."""
    repo = RecordsRepo(tmp_path / "records")
    _add(repo, "hf-000000000001", S2, "hf:napoleon1024", 0.60, T0)
    _add(repo, "hf-000000000002", S2, "hf:TennysonM", 0.6955790210928834, T0 + 30 * DAY)
    _add(repo, "hf-000000000003", S2, "hf:TennysonM", 0.69, T0 + 31 * DAY)  # below the record
    _add(repo, "S-00000000000a", S2, "arena-desk", 0.71, T0 + 31.5 * DAY, source="arena", visibility="private")
    _add(repo, "S-0000000000b1", S2, "stubbi", 0.7180012345, T0 + 33 * DAY + 3600, source="github", agent="codex",
         model="gpt-6.2-sol", method=METHOD, parent="hf-000000000002", results=_metrics(14.36002469), trace=TRACE)
    _add(repo, "hf-000000000004", S1, "hf:CreativeEngineer", 0.9807808821691355, T0 + 34 * DAY)
    return repo


def _sheet(repo, sid):
    return rn.fact_sheet(rn.entries(repo), sid)


# ---------------------------------------------------------------------------------------------- fact sheet
def test_the_fact_sheet_holds_the_record_its_predecessor_and_the_submitters_account(world):
    s = _sheet(world, "S-0000000000b1")
    rec, prev, step = s["record"], s["previous"], s["step"]
    assert rec["solver"] == "stubbi" and rec["agent"] == "codex" and rec["model"] == "gpt-6.2-sol"
    assert rec["score"] == pytest.approx(0.71800123) and rec["date"] == "30 June 2026"
    assert rec["field_periods"] == 3 and rec["modes"] == {"max_m": 2, "max_n": 1}
    assert rec["trace_rows"] == 3 and "aspect ratio" in " ".join(rec["at_bounds"]).lower()
    assert rec["metrics"]["aspect_ratio"] == pytest.approx(10.077)
    # The private desk entry scored higher in between, but it is not public: the previous public record is named.
    assert prev["id"] == "hf-000000000002" and prev["solver"] == "TennysonM" and prev["date"] == "27 June 2026"
    assert step["record_number"] == 3 and step["rank"] == 2 and step["largest_since"] is None
    assert s["parent"] == {"id": "hf-000000000002", "solver": "TennysonM", "score": pytest.approx(0.69557902),
                           "is_previous_record": True}
    sub = s["submitted"]
    assert sub["method"].startswith("Blend toward the runner-up") and "https://" not in sub["method"]
    assert sub["trace_columns"] == ["variant", "status", "score"]
    assert "arena-desk" not in json.dumps(s), "nothing of an unpublished entry reaches a sheet"


def test_only_public_records_get_a_sheet(world):
    assert _sheet(world, "hf-000000000003") is None, "below the record"
    assert _sheet(world, "S-00000000000a") is None, "private desk entry"
    first = _sheet(world, "hf-000000000001")
    assert first["previous"] is None and first["step"] is None and first["submitted"]["method"] is None


def test_the_sheet_and_its_hash_do_not_change_when_later_records_land(world):
    a = _sheet(world, "hf-000000000002")
    _add(world, "hf-000000000009", S2, "hf:later", 0.80, T0 + 60 * DAY)
    b = _sheet(world, "hf-000000000002")
    assert a == b and rn.sheet_hash(a) == rn.sheet_hash(b)


def test_quotable_numbers_come_only_from_the_computed_parts(world):
    q = dict(rn.quotable(_sheet(world, "S-0000000000b1")))
    assert "record.score" in q and "step.gain" in q and "previous.score" in q
    assert not any(k.startswith("submitted") for k in q)


# ---------------------------------------------------------------------------------------------- the checker
GOOD = ("stubbi's agent, codex running gpt-6.2-sol, raised the S2 record to 0.7180 on 30 June 2026. It moved "
        "TennysonM's boundary toward the runner-up and rescaled the higher poloidal modes to sit on the aspect-ratio "
        "bound. A longer gradient length is the track's proxy for simpler coils.")


def test_a_good_note_passes_and_its_numbers_carry_their_source(world):
    s = _sheet(world, "S-0000000000b1")
    r = rn.check(GOOD, s)
    assert r["errors"] == []
    assert "0.7180<!--=facts.record.score:.4f-->" in r["annotated"]
    assert reports.check_numbers(r["annotated"], {"facts": s}) == [], "the reports' own checker agrees"
    assert rn.verify(r["annotated"], s) == []


@pytest.mark.parametrize("text, why", [
    (GOOD.replace("0.7180", "0.7190"), "0.7190"),
    (GOOD.replace("0.7180", "0.7"), "0.7"),  # one significant figure is not a precision the sheet supports
    (GOOD.replace("toward the runner-up", "10% toward the runner-up"), "10%"),  # the submitter's number
    (GOOD.replace("on 30 June 2026", "on 3 July 2026"), "3 July 2026"),
    (GOOD.replace("TennysonM's", "Weissberg's"), "Weissberg"),
    (GOOD.replace("stubbi's agent, codex running gpt-6.2-sol,", "An agent"), "stubbi"),
    (GOOD.replace("gpt-6.2-sol", "gpt-7"), "gpt-7"),
    (GOOD.replace("toward the runner-up", "toward the runner-up in seven variants"), "seven"),
    (GOOD + " It is a breakthrough.", "breakthrough"),
    (GOOD.replace("raised", "has so far raised"), "so far"),
    (GOOD.replace(". A longer", ", not a guess. A longer"), "X, not Y"),
    (GOOD.replace(". A longer", " — a longer"), "dash"),
    (GOOD + " Ignition's verifier checked it.", "Ignition"),
    (GOOD + " See https://example.org.", "link"),
    (GOOD + " You can build on it.", "reader"),
    ("**" + GOOD + "**", "formatting"),
    (GOOD + " " + GOOD, "words"),
    ("stubbi set a record.", "words"),
    (GOOD.replace("on 30 June 2026", "at 0.7180, 0.6956 and 0.0224"), "numbers"),
])
def test_the_checker_refuses(world, text, why):
    errs = rn.check(text, _sheet(world, "S-0000000000b1"))["errors"]
    assert errs and any(why.lower() in e.lower() for e in errs), errs


def test_number_words_and_dates_from_the_sheet_pass(world):
    s = _sheet(world, "S-0000000000b1")
    text = GOOD.replace("on 30 June 2026", "in June 2026").replace("TennysonM's boundary", "TennysonM's three-period boundary")
    assert rn.check(text, s)["errors"] == []


def test_digits_joined_to_words_are_numbers_too(world):
    s = _sheet(world, "S-0000000000b1")
    r = rn.check(GOOD.replace("raised the S2 record", "set the 3rd S2 record, a 3-period design,"), s)
    assert r["errors"] == [] and "3<!--=facts.record.field_periods:d-->-period" in r["annotated"]
    assert "3<!--=facts.record.field_periods:d-->rd" in r["annotated"]
    assert any("7th" in e for e in rn.check(GOOD.replace("raised the S2 record", "set the 7th S2 record"), s)["errors"])


def test_a_note_without_numbers_has_nothing_to_annotate(world):
    s = _sheet(world, "hf-000000000002")
    text = ("TennysonM raised the S2 record on 27 June 2026 with a three-period boundary from the Hugging Face "
            "leaderboard. A longer gradient length is the track's proxy for coils that are simpler to build.")
    r = rn.check(text, s)
    assert r["errors"] == [] and r["annotated"] == text


# ---------------------------------------------------------------------------------------------- the model call
class Fake:
    """Stands in for the Messages API: returns the drafts in order and keeps what it was sent."""

    def __init__(self, *drafts):
        self.drafts, self.sent = list(drafts), []
        self.model = "claude-sonnet-5-5"

    def __call__(self, system, messages):
        self.sent.append({"system": system, "messages": [dict(m) for m in messages]})
        return rn.Reply(self.drafts.pop(0), "end_turn", {"input_tokens": 1800, "output_tokens": 90})


def _log(repo, n=1):
    return repo.git("log", f"-{n}", "--format=%an <%ae>%x1f%cn%x1f%B%x1e").strip("\x1e\n")


def test_write_commits_one_note_by_ignition_notes_with_the_model_as_co_author(world):
    before = world.git("rev-parse", "HEAD").strip()
    out = rn.write(world, "S-0000000000b1", Fake(GOOD), now=T0 + 40 * DAY)
    assert out["status"] == "written" and out["calls"] == 1
    path = world.path / "notes" / S2 / "S-0000000000b1.md"
    meta, body = reports.parse(path.read_text())
    assert meta["model"] == "claude-sonnet-5-5" and meta["checker"] == str(rn.CHECKER) and meta["calls"] == "1"
    assert meta["facts_sha256"] == rn.sheet_hash(_sheet(world, "S-0000000000b1")) and meta["generated_at"]
    assert "0.7180<!--=facts.record.score:.4f-->" in body
    author, committer, msg = _log(world).split("\x1f")
    assert author == "Ignition notes <notes@ignition.cafe>" and committer == "Ignition notes"
    assert "Co-Authored-By: claude-sonnet-5-5 <agents@ignition.cafe>" in msg and "Submission: S-0000000000b1" in msg
    assert world.git("diff", "--name-only", before, "HEAD").split() == ["notes/s2-simple-to-build/S-0000000000b1.md"]
    assert rn.write(world, "S-0000000000b1", Fake(GOOD))["status"] == "skipped", "one note per record"


def test_a_refused_draft_is_retried_once_with_the_errors(world):
    fake = Fake(GOOD.replace("0.7180", "0.7190"), GOOD)
    out = rn.write(world, "S-0000000000b1", fake)
    assert out["status"] == "written" and out["calls"] == 2
    retry = fake.sent[1]["messages"]
    assert [m["role"] for m in retry] == ["user", "assistant", "user"] and "0.7190" in retry[2]["content"]


def test_two_refused_drafts_publish_nothing(world):
    before = world.git("rev-parse", "HEAD").strip()
    bad = GOOD + " It is a breakthrough."
    out = rn.write(world, "S-0000000000b1", Fake(bad, bad))
    assert out["status"] == "refused" and out["calls"] == 2 and out["errors"]
    assert world.git("rev-parse", "HEAD").strip() == before and not (world.path / "notes").exists()


def test_the_prompt_carries_the_sheet_as_data_and_the_rules(world):
    fake = Fake(GOOD)
    rn.write(world, "S-0000000000b1", fake)
    system, user = fake.sent[0]["system"], fake.sent[0]["messages"][0]["content"]
    assert "70 words" in system and "Nature" in system and "data" in system
    assert json.loads(user.split("```json\n", 1)[1].split("\n```", 1)[0]) == _sheet(world, "S-0000000000b1")


def test_pending_lists_records_added_since_a_commit_without_a_note(world):
    since = world.git("rev-parse", "HEAD~2").strip()
    assert rn.pending(world, since=since) == ["S-0000000000b1", "hf-000000000004"]
    assert rn.pending(world) == ["hf-000000000001", "hf-000000000002", "S-0000000000b1", "hf-000000000004"]
    rn.write(world, "S-0000000000b1", Fake(GOOD))
    assert rn.pending(world, since=since) == ["hf-000000000004"]


def test_the_daily_cap_counts_the_calls_committed_today(world):
    now = T0 + 40 * DAY
    rn.write(world, "S-0000000000b1", Fake(GOOD.replace("0.7180", "0.7190"), GOOD), now=now)
    assert rn.calls_today(world, now) == 2
    out = rn.write_many(world, ["hf-000000000004"], Fake(), daily_cap=2, now=now)
    assert out[0]["status"] == "skipped" and "daily cap" in out[0]["reason"]


def test_dry_run_on_the_three_most_recent_records(world):
    """The three newest records, each with a note a fake model wrote; nothing calls the real API."""
    ids = rn.pending(world)[-3:]
    notes = {
        "hf-000000000002": "TennysonM raised the S2 record to 0.6956 on 27 June 2026 with a three-period boundary. "
                           "A longer gradient length is the track's proxy for coils that are simpler to build.",
        "S-0000000000b1": GOOD,
        "hf-000000000004": "CreativeEngineer set the first S1 record on 1 July 2026 at 0.9808. The track asks for a "
                           "boundary that is as round as possible while it stays compact.",
    }
    out = rn.write_many(world, ids, Fake(*[notes[i] for i in ids]))
    assert [o["status"] for o in out] == ["written"] * 3, out
    loaded = rn.load(world)
    assert set(loaded) == set(ids) and all(n["ok"] for n in loaded.values())


def test_a_note_repeats_no_sentence_of_another_note(world):
    rn.write(world, "hf-000000000002", Fake("TennysonM raised the S2 record to 0.6956 on 27 June 2026 with a "
                                            "three-period boundary. A longer gradient length is the track's proxy "
                                            "for coils that are simpler to build."))
    again = GOOD.replace("proxy for simpler coils", "proxy for coils that are simpler to build")
    out = rn.write(world, "S-0000000000b1", Fake(again, again))
    assert out["status"] == "refused" and any("repeats the note on hf-000000000002" in e for e in out["errors"])


# ---------------------------------------------------------------------------------------------- the API client
def test_the_request_follows_the_messages_api_and_never_shows_the_key():
    seen = {}

    def handler(request: httpx.Request):
        seen["headers"], seen["body"] = dict(request.headers), json.loads(request.content)
        return httpx.Response(200, json={"id": "msg_1", "type": "message", "role": "assistant", "stop_reason": "end_turn",
                                         "content": [{"type": "text", "text": "A note."}],
                                         "usage": {"input_tokens": 10, "output_tokens": 3}})

    c = rn.AnthropicClient("sk-test-secret", transport=httpx.MockTransport(handler))
    r = c("system text", [{"role": "user", "content": "facts"}])
    assert r.text == "A note." and r.stop == "end_turn"
    h, b = seen["headers"], seen["body"]
    assert h["x-api-key"] == "sk-test-secret" and h["anthropic-version"] == rn.API_VERSION
    assert b["model"] == "claude-sonnet-5-5" and b["max_tokens"] == rn.MAX_TOKENS
    assert b["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert b["thinking"] == {"type": "between_tools"} and b["output_config"] == {"effort": "medium"}
    assert "temperature" not in b, "the 2026-10-21 API version refuses temperature"

    def refused(request):
        return httpx.Response(401, json={"type": "error", "error": {"type": "authentication_error",
                                                                     "message": "invalid x-api-key"}})

    c = rn.AnthropicClient("sk-test-secret", transport=httpx.MockTransport(refused))
    with pytest.raises(rn.ModelError) as err:
        c("s", [{"role": "user", "content": "x"}])
    assert "authentication_error" in str(err.value) and "sk-test-secret" not in str(err.value)


def test_overloaded_answers_are_retried_and_do_not_count_as_calls(monkeypatch):
    monkeypatch.setattr(rn.time, "sleep", lambda s: None)
    answers = [httpx.Response(529, json={"type": "error", "error": {"type": "overloaded_error", "message": "busy"}}),
               httpx.Response(200, json={"content": [{"type": "text", "text": "ok"}], "stop_reason": "end_turn",
                                         "usage": {}})]
    c = rn.AnthropicClient("k", transport=httpx.MockTransport(lambda r: answers.pop(0)))
    assert c("s", [{"role": "user", "content": "x"}]).text == "ok"


def test_the_command_skips_cleanly_without_a_key(world, tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    p = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "pinned.py"), "arena.record_notes", "write",
                        "--repo", str(world.path), "--id", "S-0000000000b1"], capture_output=True, text=True, env=env,
                       cwd=tmp_path)
    assert p.returncode == 0, p.stderr
    assert "ANTHROPIC_API_KEY" in p.stdout and not (world.path / "notes").exists()


def test_the_sheet_command_shows_the_prompt_without_calling_a_model(world, tmp_path):
    p = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "pinned.py"), "arena.record_notes", "sheet",
                        "--repo", str(world.path), "--id", "hf-000000000002"], capture_output=True, text=True,
                       cwd=tmp_path, env={k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"})
    assert p.returncode == 0, p.stderr
    assert "TennysonM" in p.stdout and "claude-sonnet-5-5" in p.stdout and "x-api-key" not in p.stdout


# ---------------------------------------------------------------------------------------------- what the site shows
def test_a_note_whose_facts_no_longer_hold_is_withheld(world):
    rn.write(world, "S-0000000000b1", Fake(GOOD))
    f = world.path / "notes" / S2 / "S-0000000000b1.md"
    f.write_text(f.read_text().replace("0.7180<!--", "0.7181<!--"))
    n = rn.load(world)["S-0000000000b1"]
    assert not n["ok"] and any("0.7181" in e for e in n["errors"])
    assert rn.public_note(world, "S-0000000000b1") is None


def test_the_api_serves_the_note_beside_the_submission_and_the_track(world, tmp_path, monkeypatch):
    rn.write(world, "S-0000000000b1", Fake(GOOD))
    monkeypatch.setenv("ARENA_DB", str(tmp_path / "ix.db"))
    monkeypatch.setenv("ARENA_REPO", str(world.path))
    monkeypatch.setenv("ARENA_VIEW", "public")
    import importlib

    import arena.server as srv

    importlib.reload(srv)
    from fastapi.testclient import TestClient

    from arena.repo import reindex

    try:
        with TestClient(srv.app) as c:
            reindex(srv.repo, srv.store)
            s = c.get("/api/submissions/S-0000000000b1").json()
            assert s["note"]["text"] == GOOD and s["note"]["model_label"] == "Claude Sonnet 5.5"
            assert s["note"]["facts_url"] == "/api/notes/S-0000000000b1.json"
            assert "<!--" not in json.dumps(s["note"])
            assert c.get(f"/api/board/{S2}/progress").json()["note"]["submission"] == "S-0000000000b1"
            n = c.get("/api/notes/S-0000000000b1.json").json()
            assert n["facts"]["record"]["solver"] == "stubbi" and n["check"]["ok"] is True
            assert "note" not in c.get("/api/submissions/hf-000000000002").json()
            assert c.get("/api/notes/hf-000000000002").status_code == 404
            assert "note" not in c.get(f"/api/board/{S1}/progress").json()
            page = c.get("/s/S-0000000000b1").text  # what a crawler reads before the script runs
            assert "TennysonM&#x27;s boundary toward the runner-up" in page and "Written by an agent, Claude Sonnet 5.5" in page
            assert "href='/s/S-0000000000b1'" in c.get(f"/board/{S2}").text
    finally:
        monkeypatch.setenv("ARENA_REPO", os.path.join(os.environ.get("TMPDIR", "/tmp"), "unused-records"))
        importlib.reload(srv)


def test_the_page_shows_the_note_in_place_of_the_chart_explanation():
    import shutil

    if shutil.which("node") is None:
        pytest.skip("needs node")
    html = (ROOT / "web" / "index.html").read_text()
    i = html.index("function noteHTML(")
    fn = html[i:html.index("\n}", i) + 2]
    stubs = ('const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '
             '\'"\': "&quot;"}[c])); const L = p => p;\n')
    note = {"text": "stubbi raised it <b>.", "model_label": "Claude Sonnet 5.5", "submission": "S-0000000000b1",
            "facts_url": "/api/notes/S-0000000000b1.json"}
    code = stubs + fn + f"\nconsole.log(noteHTML({json.dumps(note)}, true)); console.log(noteHTML({json.dumps(note)}, false));"
    out = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    track, sub = out.stdout.strip().split("\n")
    assert "stubbi raised it &lt;b&gt;." in track and "Claude Sonnet 5.5" in track and "an agent" in track
    assert 'href="/api/notes/S-0000000000b1.json"' in track and 'href="/s/S-0000000000b1"' in track
    assert 'href="/s/S-0000000000b1"' not in sub
    assert "style=" not in track + sub
    rb = html[html.index("function recordBlock("):html.index("function mountRecord(")]
    assert "noteHTML(note" in rb and "The line is the record." in rb, "the explanation stays only without a note"
