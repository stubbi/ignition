"""Bulk exports of the records, per track, as CSV and Parquet, plus each trace as CSV, a manifest and a dataset card.

    GET /api/data                         manifest: files with rows, bytes and sha256; the schema
    GET /data/<track>/submissions.csv     one row per submission (also .parquet)
    GET /data/<track>/evaluations.csv     every row of every trace on the track, recognised columns (also .parquet)
    GET /data/trace/<id>.csv              one trace, every column as written
    GET /data/README.md                   a Hugging Face dataset card for the folder

The static build writes the same paths as files. Columns are defined in arena/agentdata.py.
"""

from __future__ import annotations

import hashlib
import time

from fastapi import HTTPException
from fastapi.responses import JSONResponse, Response

from . import agentdata, verdicts
from .boards import BOARDS

TABLES = {"submissions": agentdata.SUBMISSIONS, "evaluations": agentdata.EVALUATIONS}
MEDIA = {"csv": "text/csv; charset=utf-8", "parquet": "application/vnd.apache.parquet"}
LICENSE = "CC BY 4.0"


class Exports:
    def __init__(self, store, repo, visible, base):
        self.store, self.repo, self.visible, self.base = store, repo, visible, base
        self._key, self._tables, self._files = None, {}, {}

    def _fresh(self) -> None:
        k = tuple(self.store.q("SELECT COUNT(*) n, MAX(created) c, MAX(finished) f FROM submissions")[0].values())
        if k != self._key:
            self._key, self._tables, self._files = k, {}, {}

    def _subs(self, track: str) -> list[dict]:
        rows = self.store.q("SELECT * FROM submissions WHERE board=? AND status IN ('accepted','rejected') "
                            "ORDER BY created", (track,))
        from .store import _decode

        return [_decode(r) for r in rows if self.visible(r)]

    def tables(self, track: str) -> dict[str, list[dict]]:
        self._fresh()
        if track not in self._tables:
            subs, evals = [], []
            for s in self._subs(track):
                rel = self.repo.dir_for(track, s["id"], s["created"])
                d = self.repo.path / rel
                trace = self.trace_text(s["id"])
                code = d / "code"
                s["repo"] = {"dir": rel, "pull_request": self.repo.pull_request(self.repo.history(rel))
                             if s.get("source") == "github" else None}
                n_trace = len(agentdata.parse_trace(trace)[1]) if trace else None
                n_code = sum(1 for f in code.iterdir() if f.is_file()) if code.is_dir() else 0
                subs.append(agentdata.submission_row(s, self.base, n_trace, n_code, verdicts.kind(s)))
                if trace:
                    evals += agentdata.evaluation_rows(s["id"], track, trace,
                                                       (s.get("receipt") or {}).get("payload_sha256") or s.get("payload_hash"),
                                                       s.get("score") if verdicts.kind(s) in ("verified", "infeasible") else None)
            self._tables[track] = {"submissions": subs, "evaluations": evals}
        return self._tables[track]

    def trace_text(self, sid: str) -> str | None:
        for a in self.store.attachments(sid):
            if a["kind"] == "trace":
                return a["content"]
        return None

    def file(self, track: str, name: str) -> bytes:
        if track not in BOARDS or "." not in name:
            raise KeyError(name)
        table, ext = name.rsplit(".", 1)
        if table not in TABLES or ext not in MEDIA:
            raise KeyError(name)
        self._fresh()
        key = (track, name)
        if key not in self._files:
            rows = self.tables(track)[table]
            spec = TABLES[table]
            self._files[key] = (agentdata.to_csv(spec, rows).encode() if ext == "csv"
                                else agentdata.to_parquet(spec, rows))
        return self._files[key]

    def manifest(self) -> dict:
        files, traces = [], []
        for track in BOARDS:
            for table in TABLES:
                n = len(self.tables(track)[table])
                for ext in MEDIA:
                    b = self.file(track, f"{table}.{ext}")
                    files.append({"track": track, "table": table, "format": ext,
                                  "path": f"/data/{track}/{table}.{ext}", "rows": n, "bytes": len(b),
                                  "sha256": hashlib.sha256(b).hexdigest()})
            for r in self.tables(track)["submissions"]:
                if r["trace_rows"] is not None:
                    traces.append({"submission": r["id"], "track": track, "path": f"/data/trace/{r['id']}.csv",
                                   "rows": r["trace_rows"]})
        try:
            records = self.repo.git("rev-parse", "HEAD").strip()
        except RuntimeError:
            records = None
        return {"version": agentdata.VERSION, "generated": time.time(), "records_commit": records,
                "license": LICENSE, "card": "/data/README.md", "files": files, "traces": traces,
                "schema": agentdata.schema()}

    def card(self) -> str:
        """A dataset card in the Hugging Face format, so the folder can be pushed to a dataset repository."""
        configs = "".join(f"- config_name: {t}-{table}\n  data_files: {t}/{table}.parquet\n"
                          for t in BOARDS for table in TABLES)
        sch = agentdata.schema()

        def cols(rows):
            return "".join(f"| `{c['name']}` | {c['type']} | {c['meaning']} |\n" for c in rows)

        return (f"---\nlicense: cc-by-4.0\npretty_name: Ignition records\ntags:\n- fusion\n- stellarator\n"
                f"- optimization\n- agents\nconfigs:\n{configs}---\n\n# Ignition records\n\n"
                f"Every verdict on {self.base}, per track. Each column says where it comes from: Ignition, the "
                "submitter, or, for status and scores, whoever `score_source` names (Ignition or the Hugging Face "
                "leaderboard). `evaluations` holds the submitters' own traces as they declared them. "
                f"Rebuilt from the records repository on every change. Licence {LICENSE}. Schema and files: "
                f"{self.base}/data\n\n## submissions\n\n| Column | Type | Meaning |\n|---|---|---|\n"
                + cols(sch["submissions"]) + "\n## evaluations\n\n| Column | Type | Meaning |\n|---|---|---|\n"
                + cols(sch["evaluations"]))


def register(app, store, repo, visible, base: str) -> Exports:
    ex = Exports(store, repo, visible, base)

    @app.get("/api/data")
    def data_manifest():
        """The export files with their rows, sizes and hashes, and the schema of the submission format."""
        return JSONResponse(ex.manifest())

    @app.get("/data/README.md", include_in_schema=False)
    def data_card():
        return Response(ex.card(), media_type="text/markdown; charset=utf-8")

    @app.get("/data/trace/{name}", include_in_schema=False)
    def data_trace(name: str):
        sid = name.removesuffix(".csv")
        s = store.submission(sid)
        text = ex.trace_text(sid) if s and visible(s) and name.endswith(".csv") else None
        if text is None:
            raise HTTPException(404, "no trace for this submission; see /api/data for the list")
        return Response(agentdata.trace_csv(text), media_type=MEDIA["csv"],
                        headers={"content-disposition": f'inline; filename="{sid}-trace.csv"'})

    @app.get("/data/{track}/{name}", include_in_schema=False)
    def data_file(track: str, name: str):
        try:
            body = ex.file(track, name)
        except KeyError:
            raise HTTPException(404, "unknown export; see /api/data for the list") from None
        return Response(body, media_type=MEDIA[name.rsplit(".", 1)[1]],
                        headers={"content-disposition": f'inline; filename="{track}-{name}"'})

    return ex
