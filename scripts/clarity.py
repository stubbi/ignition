"""Clarity checks for a static build of the site: copy, repetition, word budgets, layout and parity.

    python scripts/clarity.py --site _site [--json report.json] [--sample 3] [--routes /,/how]
    python scripts/clarity.py --growth BASE_DIR HEAD_DIR     # CI: may tests/clarity/*.json grow? (no)

Every route of the build is opened in headless Chrome at 1280 and 390 px, and checked against the principles of
the owner's review of 2026-11-29:

- copy: phrases and patterns readers take for machine-written text, in the rendered text and in the HTML a
  crawler reads. The rules in GATE were right in at least 9 of 10 sampled flags and gate CI; the others are a
  report for a person;
- repetition: a sentence of more than 8 words on more than one route or twice on one route, and the footer's
  own words;
- words: the prose a reader is shown, per page and per section, against tests/clarity/budget.json;
- layout, measured only where glyph widths do not change the answer: sideways scrolling, block boxes outside
  their parent, touching boxes, headings touching their text, gaps off the spacing scale, text edges 1 to 7 px
  apart, targets under 24 px, style attributes, and contrast in the light and the dark theme;
- parity: an import and a pull-request submission on the same track show the same sections, charts and tiles.

tests/test_clarity.py runs this on a fixture build. tests/clarity/baseline.json holds the violations known on
2026-11-29 and may only shrink; tests/clarity/reviewed.json holds the ones a reviewer accepted since, each with
its reason.
"""

from __future__ import annotations

import argparse
import fcntl
import html
import json
import os
import random
import re
import shutil
import statistics
import subprocess
import tempfile
import threading
import time
from collections import Counter, defaultdict
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHROME = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
MEASURE = (Path(__file__).with_suffix(".js")).read_text()
# What each view measures: layout at both widths in the light theme; contrast in both themes.
VIEWS = {"1280-light": {"layout": True, "text": True, "contrast": True}, "1280-dark": {"contrast": True},
         "390-light": {"layout": True}}
# A 4 px base with the steps Primer, Stripe and Braid share; 2 px for hairline pairs such as a label and its
# value. Gaps within 1 px of a step count as on the scale (borders and rounding).
SCALE = [2, 4, 8, 12, 16, 24, 32, 48, 64, 96]
TOLERANCE = 1.0
FOOTER_WORDS = 25
DUP_WORDS = 8
# Layout kinds that depend on glyph widths, so they differ between machines: reported, never gated.
LAYOUT_REPORT = {"clipped-text", "outside-parent-inline"}


# ---------------------------------------------------------------------------------------------- the browser
class Chrome:
    """Headless Chrome over the DevTools protocol on a pipe (--remote-debugging-pipe): no port, no package."""

    def __init__(self, exe: str | None = None):
        exe = exe or CHROME
        if not exe:
            raise RuntimeError("no Chrome found: install google-chrome or chromium")
        self.profile = tempfile.mkdtemp(prefix="clarity-chrome-")
        to_child, self._w = os.pipe()
        self._r, from_child = os.pipe()

        def fds():  # Chrome reads commands on fd 3 and writes replies on fd 4
            a, b = fcntl.fcntl(to_child, fcntl.F_DUPFD, 10), fcntl.fcntl(from_child, fcntl.F_DUPFD, 10)
            os.dup2(a, 3)
            os.dup2(b, 4)

        self.proc = subprocess.Popen(
            [exe, "--headless=new", "--remote-debugging-pipe", "--no-sandbox", "--disable-gpu", "--no-first-run",
             "--disable-background-networking", "--disable-component-update", "--disable-sync",
             "--disable-default-apps", "--disable-extensions", "--hide-scrollbars", "--mute-audio",
             "--font-render-hinting=none",
             "--disable-features=AutofillServerCommunication",  # Chrome 158 sends an autofill query otherwise
             f"--user-data-dir={self.profile}", "about:blank"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            pass_fds=(3, 4), preexec_fn=fds)
        os.close(to_child)
        os.close(from_child)
        self._id = 0
        self._lock = threading.Lock()
        self._waiting: dict[int, list] = {}
        self._listeners: dict[str, list] = defaultdict(list)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        buf = b""
        while True:
            try:
                chunk = os.read(self._r, 1 << 16)
            except OSError:
                chunk = b""
            if not chunk:
                for w in list(self._waiting.values()):
                    w[1] = {"error": {"message": "Chrome closed the pipe"}}
                    w[0].set()
                return
            buf += chunk
            while b"\0" in buf:
                raw, buf = buf.split(b"\0", 1)
                msg = json.loads(raw)
                if "id" in msg and msg["id"] in self._waiting:
                    w = self._waiting.pop(msg["id"])
                    w[1] = msg
                    w[0].set()
                elif "method" in msg:
                    for fn in list(self._listeners.get(msg.get("sessionId", ""), [])):
                        fn(msg["method"], msg.get("params", {}))

    def send(self, method: str, params: dict | None = None, session: str = "", timeout: float = 60) -> dict:
        with self._lock:
            self._id += 1
            i = self._id
            w = [threading.Event(), None]
            self._waiting[i] = w
            msg = {"id": i, "method": method, "params": params or {}}
            if session:
                msg["sessionId"] = session
            os.write(self._w, json.dumps(msg).encode() + b"\0")
        if not w[0].wait(timeout):
            self._waiting.pop(i, None)
            raise TimeoutError(f"{method} did not answer in {timeout} s")
        if "error" in w[1]:
            raise RuntimeError(f"{method}: {w[1]['error'].get('message')}")
        return w[1].get("result", {})

    def tab(self) -> Tab:
        # Each tab in its own window, so none is a background tab whose timers and frames are throttled.
        tid = self.send("Target.createTarget", {"url": "about:blank", "newWindow": True})["targetId"]
        sid = self.send("Target.attachToTarget", {"targetId": tid, "flatten": True})["sessionId"]
        return Tab(self, sid)

    def close(self) -> None:
        try:
            self.send("Browser.close", timeout=5)
        except (RuntimeError, TimeoutError, OSError):
            pass
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        shutil.rmtree(self.profile, ignore_errors=True)


class Tab:
    def __init__(self, chrome: Chrome, session: str):
        self.c, self.s = chrome, session
        self.inflight: set[str] = set()
        self.loaded = threading.Event()
        self.errors: list[str] = []
        self.last_net = time.time()
        chrome._listeners[session].append(self._event)
        for m in ("Page.enable", "Network.enable", "Runtime.enable"):
            self.send(m)
        self.send("Emulation.setFocusEmulationEnabled", {"enabled": True})

    def send(self, method: str, params: dict | None = None, timeout: float = 60) -> dict:
        return self.c.send(method, params, self.s, timeout)

    def _event(self, method: str, p: dict) -> None:
        if method == "Network.requestWillBeSent":
            self.inflight.add(p["requestId"])
            self.last_net = time.time()
        elif method in ("Network.loadingFinished", "Network.loadingFailed"):
            self.inflight.discard(p["requestId"])
            self.last_net = time.time()
        elif method == "Page.loadEventFired":
            self.loaded.set()
        elif method == "Runtime.exceptionThrown":
            d = p.get("exceptionDetails", {})
            text = (d.get("exception") or {}).get("description", d.get("text", "error"))
            self.errors.append(text.split("\n")[0][:200])

    def clock(self, t: float) -> None:
        """Fix the page's clock, so relative dates and chart ranges do not move with the calendar."""
        ms = int(t * 1000)
        self.send("Page.addScriptToEvaluateOnNewDocument", {"source": (
            f"(() => {{ const T = {ms}, D = Date; class F extends D {{"
            " constructor(...a) { super(...(a.length ? a : [T])); } static now() { return T; } }"
            " F.UTC = D.UTC; F.parse = D.parse; Date = F; })();")})

    def view(self, width: int, theme: str) -> None:
        phone = width < 600
        self.send("Emulation.setDeviceMetricsOverride", {"width": width, "height": 844 if phone else 900,
                                                         "deviceScaleFactor": 1, "mobile": phone})
        self.send("Emulation.setTouchEmulationEnabled", {"enabled": phone})
        self.theme(theme)

    def theme(self, theme: str) -> None:
        self.send("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-color-scheme", "value": theme},
                                                              {"name": "prefers-reduced-motion", "value": "reduce"}]})

    def open(self, url: str, timeout: float = 30) -> None:
        """Navigate and wait until the page has routed (the announcer names it) and the network is quiet."""
        self.loaded.clear()
        self.inflight.clear()
        self.errors = []
        self.send("Page.navigate", {"url": url})
        end = time.time() + timeout
        self.loaded.wait(timeout)
        while not (not self.inflight and time.time() - self.last_net > 0.2
                   and self.eval("!!(document.getElementById('announcer') || {}).textContent")):
            if time.time() > end:
                raise TimeoutError(f"{url} did not finish loading in {timeout} s")
            time.sleep(0.05)
        self.eval("document.fonts.ready.then(() => new Promise(r => setTimeout(r, 50)))", wait=True)

    def eval(self, expr: str, wait: bool = False):
        r = self.send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": wait})
        if "exceptionDetails" in r:
            raise RuntimeError(r["exceptionDetails"].get("exception", {}).get("description", "evaluation failed"))
        return r.get("result", {}).get("value")

    def measure(self, **what) -> dict:
        opts = json.dumps({"scale": SCALE, "tol": TOLERANCE, **what})
        return self.eval(f"({MEASURE})({opts})")


def serve(site: Path):
    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(site)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def routes(site: Path) -> list[str]:
    out = []
    for f in sorted(site.rglob("index.html")):
        rel = f.parent.relative_to(site).as_posix()
        if rel.split("/")[0] in ("api", "files", "avatars", "badge"):
            continue
        out.append("/" if rel == "." else f"/{rel}/")
    return out


def template(route: str) -> str:
    """The page type: /s/S-abc/ -> /s/*/."""
    return re.sub(r"^/(s|solver|library|reports|problems|board)/[^/]+/$", r"/\1/*/", route)


def sample(rs: list[str], n: int) -> list[str]:
    """At most n routes of each page type, spread over the list; every other route."""
    by = defaultdict(list)
    for r in rs:
        by[template(r)].append(r)
    keep = []
    for t, group in by.items():
        if t.endswith("*/") and len(group) > n:
            step = len(group) / n
            group = [group[int(i * step)] for i in range(n)]
        keep += group
    return sorted(keep)


def collect(url: str, rs: list[str], workers: int = 3, clock: float | None = None) -> dict:
    """Every route at every view of VIEWS: one load per width, the dark theme switched in place."""
    chrome = Chrome()
    pages: dict[str, dict] = {}
    todo = list(rs)
    lock = threading.Lock()
    failed: list[str] = []
    widths = sorted({int(v.split("-")[0]) for v in VIEWS}, reverse=True)

    def work():
        tab = chrome.tab()
        if clock:
            tab.clock(clock)
        while True:
            with lock:
                if not todo:
                    return
                r = todo.pop(0)
            try:
                page = {"layout": {}}
                for width in widths:
                    views = [v for v in VIEWS if v.startswith(f"{width}-")]
                    tab.view(width, views[0].split("-")[1])
                    tab.open(url + r)
                    for i, view in enumerate(views):
                        if i:
                            tab.theme(view.split("-")[1])
                            tab.eval("new Promise(r => setTimeout(r, 50))", wait=True)
                        m = tab.measure(**VIEWS[view])
                        if "blocks" in m:
                            page.update(blocks=m.pop("blocks"), structure=m.pop("structure"), title=m.pop("title"))
                        m["errors"] = list(tab.errors)
                        page["layout"][view] = m
                with lock:
                    pages[r] = page
            except (RuntimeError, TimeoutError) as e:
                with lock:
                    failed.append(f"{r}: {e}")

    threads = [threading.Thread(target=work) for _ in range(min(workers, len(rs)) or 1)]
    try:
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    finally:
        chrome.close()
    if failed:
        raise RuntimeError("pages that could not be measured:\n" + "\n".join(failed))
    return pages


def html_text(site: Path, route: str) -> list[dict]:
    """What a reader without JavaScript, a crawler or a link preview gets: the description and <main>."""
    h = (site / route.lstrip("/") / "index.html").read_text(errors="replace")
    out = []
    m = re.search(r'<meta name="description" content="([^"]*)"', h)
    if m:
        out.append({"tag": "meta", "el": "meta[name=description]", "text": html.unescape(m.group(1)), "region": "head"})
    m = re.search(r'<main id="app"[^>]*>(.*?)</main>', h, re.DOTALL)
    if m:
        body = re.sub(r"<(code|pre|kbd)\b[^>]*>.*?</\1>", " ‹code› ", m.group(1), flags=re.DOTALL)
        for part in re.split(r"</?(?:p|li|h[1-6]|dd|dt|td|th|div|ol|ul)\b[^>]*>", body):
            t = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", part))).strip()
            if t:
                out.append({"tag": "html", "el": "main (server HTML)", "text": re.sub(r"\s+([.,;:])", r"\1", t),
                            "region": "main"})
    return out


# ----------------------------------------------------------------------------------------------- the copy
WORD = re.compile(r"[A-Za-z0-9][\w'’.-]*")
ABBR = r"(?<!\be\.g\.)(?<!\bi\.e\.)(?<!\bvs\.)(?<!\bcf\.)(?<!\bet al\.)(?<!\bNo\.)(?<!\bFig\.)"


def words(text: str) -> int:
    return len(WORD.findall(text.replace("‹code›", "x")))


def sentences(text: str) -> list[str]:
    parts = re.split(ABBR + r"(?<=[.!?])\s+(?=[A-Z0-9‹\"“(])", text)
    return [p.strip() for p in parts if p.strip()]


AGO = r"(?i)\b(\d+|an?|one) (second|minute|min|hour|day|week|month|year)s? ago\b|\bjust now\b"


def norm(s: str) -> str:
    """A sentence with its numbers, months, ids and relative times masked, so templated repeats compare equal."""
    s = re.sub(AGO, "# ago", s)
    s = re.sub(r"[+−-]?\d[\d.,:]*", "#", s.lower())
    s = re.sub(r"\b(january|february|march|april|may|june|july|august|september|october|november|december|"
               r"jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\b", "‹month›", s)
    s = re.sub(r"\b(hf|s)-[0-9a-f#]{6,}\b", "‹id›", s)
    return re.sub(r"\s+", " ", s).strip(" .")


# Terms of the field and names that look like tells but are not. Masked before the rules run.
ALLOW = [
    r"\brobust(ly|ness)?\b",  # a defined term here: within 0.008 of a bound (docs/BEST_PRACTICES.md)
    r"\b(fitness|loss|energy|optimi[sz]ation|design|objective) landscape\b",
    r"\bharness(\.\w+)*\b",  # the agent kit, harness/
    r"\b(api|public|private|lean|sort) keys?\b",
    r"\bfield-aligned\b", r"\bbelow zero\b", r"\b(at|below|above) the (tolerance|bound|threshold|front)\b",
    r"\bat (least|most) (\d|one|two|three|four|five|ten)",  # a bound in a statement, not a hedge
    r"\b(magnetic|major|minor|rotation|symmetry|optical) axis\b", r"\bfield lines?\b", r"\b(line|surface) integrals?\b",
    r"\b(spectral|emission|absorption) lines?\b", r"\b[XO]-points?\b", r"\b(fixed|stagnation|null) points?\b",
    r"\btime steps?\b", r"\bstep sizes?\b", r"\bdot products?\b", r"\berror bars?\b", r"\bunit (cell|circle)s?\b",
    r"\bcolumn density\b", r"\bsquare roots?\b", r"\bsimply[- ]connected\b",
    r"\bThe Ignition Problems\b", r"\bIgnition Problems\b",
]
ALLOW_RE = re.compile("|".join(ALLOW), re.IGNORECASE)


def alt(*words: str) -> str:
    return "(" + "|".join(words) + ")"


ELEMENTS = alt("page", "section", "panel", "chart", "graph", "plot", "table", "list", "tab", "view", "card", "tile",
               "line", "bar", "(x-|y-)?axis", "legend", "pill", "badge", "column", "row", "figure", "dot", "point",
               "marker", "cell", "square", "circle")
VISUAL = alt("shaded", "coloured", "colored", "grey", "gray", "dashed", "dotted", "filled", "hollow", "red", "blue",
             "green", "orange", "purple", "pink", "yellow")
READS = alt("is", "are", "shows?", "lists?", "holds?", "gives?", "marks?", "counts?", "draws?", "plots?", "explains?",
            "tracks?", "compares?", "names?", "means?", "stands? for")
VOCABULARY = alt("delve[sd]?", "tapestry", "testament", "pivotal", "underscor(e|es|ing)", "crucial(ly)?", "intricate",
                 "intricacies", "meticulous(ly)?", "vibrant", "showcas(e|es|ing)", "foster(s|ing)?", "garner(s|ed)?",
                 "bolster(s|ed)?", "enduring", "interplay", "landscape", "seamless(ly)?", "leverag(e|es|ing)",
                 "empower(s|ing)?", "unlock(s|ing)?", "elevat(e|es|ing)", "streamlin(e|es|ing)", "cutting-edge",
                 "groundbreaking", r"game-chang\w+", "holistic", "realm", "embark", "journey", "ever-evolving",
                 "boasts?", "valuable insights?", "align(s|ed)? with", "resonat(e|es|ing) with", "stands? as",
                 "serves? as", "plays? an? (key|vital|crucial|pivotal|important) role")
FILLER = alt("(it'?s|it is) (important|worth|crucial) (to note|noting|to remember)", "worth noting", "note that",
             "please note", "keep in mind", "in order to", "in summary", "in conclusion", "additionally,",
             "furthermore,", "moreover,", "notably,", "importantly,")
# Hedges on a claim the data already makes. "Not yet" and "until then" state a pending rule of a problem far more
# often than they hedge, so they are a separate rule for the report.
HEDGES = alt("so far", "where (they|it) fits?", "at least", "for now", "until (ignition|the verifier|someone)",
             "as of now", "at the moment", "if any", "where available", "where we have them")

# Each rule: id, pattern, what is wrong, what carries the job instead. The research behind them is in the owner's
# principles (2026-11-29): Wikipedia's "Signs of AI writing", GOV.UK content design, Microsoft's style guides,
# Primer, and Nielsen Norman Group on instructional text.
COPY_RULES: list[tuple[str, str, str, str]] = [
    # Text that explains the interface (NN/g on info tips; Microsoft: "don't explain the obvious").
    ("explains-ui", rf"\b(the|this|each|every)( [\w-]+)? {ELEMENTS}s?\b[^.]{{0,40}}?\b{READS}\b",
     "explains how to read an element", "a legend, a direct label, an axis title or a clearer name"),
    ("explains-ui", rf"\b(the|each|every) {VISUAL}( [\w-]+){{1,2}}? (is|are|shows?|marks?|means?)\b"
     r"|^(colou?r|size|shading|opacity|thickness) (is|means|shows|marks)\b",
     "explains a visual encoding", "a legend or a direct label"),
    ("explains-ui", r"^(higher|lower|up|down|left|right|bigger|smaller|darker|lighter) is (better|worse|more|less)\b",
     "explains how to read a chart", "an axis title that says it, such as 'score (higher is better)'"),
    ("explains-ui", r"(^|[,;:] |\bor )(point at|hover( over)?|tap( on)?|click( on)?|drag|swipe|scroll"
     r"|use the (left and right )?arrow keys|press (enter|esc|the))\b", "tells the reader how to operate the interface",
     "an affordance the reader recognises, and the instruction in the control's accessible name"),
    ("explains-ui", r"\b(is|are) (shown|listed|drawn|plotted|marked|highlighted|named) "
     r"(here|below|above|on|under|in|beside|where)\b|\bhere (you|we) (can|will|see)\b|\b(on )?this page\b"
     r"|\bbelow (you|is|are)\b", "narrates the page", "nothing: the element is already there"),
    # Wikipedia, "Signs of AI writing": vocabulary, copulas, didactic filler.
    ("ai-vocabulary", rf"\b{VOCABULARY}\b", "uses words that read as machine-written",
     "the plain word: is, has, uses, shows"),
    ("filler", rf"\b{FILLER}|^overall,", "carries a filler phrase", "the sentence without it"),
    # Primer: do not say easy, quick or just. Microsoft: edit out "you can", avoid "there is".
    ("easy-words", r"\b(simply|just|easy|easily|quick(ly)?|obviously|of course|clearly)\b",
     "promises ease or states the obvious", "the step itself"),
    ("you-can", r"\byou can\b|\bthere (is|are|were) (a|an|no|\d+|many|several)\b", "opens with weak phrasing",
     "start with the verb"),
    # The owner's list: contrasts, hedges, the product as subject, labels with a colon.
    ("not-x-but-y", r"\bnot (only|just)\b[^.]*\bbut\b|\bisn'?t just\b|\bit'?s not\b[^.]*\bit'?s\b"
     r"|\bnot (a|an|the)\b[^.,;]{1,40}?\bbut\b|\brather than\b"
     r"|,\s+not\s+(?!only\b|just\b|yet\b|even\b|all\b|every\b|always\b|enough\b)(a |an |the )?\w+",
     "uses an 'X, not Y' contrast", "say what it is"),
    ("qualifier", rf"\b{HEDGES}\b", "hedges the claim", "the claim, or a state marker that links to the caveat"),
    ("pending-state", r"\bnot yet\b|\buntil (then|it is|they are)\b", "states a pending state in prose",
     "a status marker that links to the plan"),
    ("product-subject", r"^(?-i:Ignition(?! of\b)|Ignition's|ignition\.cafe)\b", "makes the product the subject",
     "the thing the reader cares about as the subject"),
    ("colon-label", r"^[A-Z][\w' ,/-]{1,30}:\s+(?!\S*\d)\S+(\s+\S+){4,}",
     "starts with a label and a colon (inline-header list)", "a heading or a table column, or a plain sentence"),
    ("em-dash", r"—", "uses an em dash", "a full stop or a comma"),
    ("exclamation", r"!(\s|$)", "uses an exclamation mark", "a full stop"),
]
COMPILED = [(rid, re.compile(p, re.IGNORECASE | re.MULTILINE), msg, instead) for rid, p, msg, instead in COPY_RULES]
# The rules that gate CI: right in at least 9 of 10 flags in the sample of 2026-11-29 (principles.md, "Precision").
# The rest go to a person in the report.
GATE = {"explains-ui", "qualifier", "product-subject"}
# Plain numbers: a decimal or three digits or more; not a year, a date, a time or part of an id.
NUMBER = re.compile(r"(?<![\w.:-])(?!(?:19|20)\d\d\b)(\d+\.\d+|\d{3,})(?![\w:-]|\.\d)")
STOP = set("a an the of in on for to and or with by from at is are this that these those its it as be".split())
TRIAD = re.compile(r"\b[a-z][\w-]*(?: [a-z][\w-]*){0,2}, [a-z][\w-]*(?: [a-z][\w-]*){0,2},? (and|or) [a-z][\w-]*")


def lint_sentence(s: str) -> list[tuple[str, str, str, str]]:
    if words(s) < 3:
        return []  # a label, not a sentence
    masked = ALLOW_RE.sub(lambda m: "x" * len(m.group(0)), s)
    hits = []
    for rid, rx, msg, instead in COMPILED:
        m = rx.search(masked)
        if m and not any(h[0] == rid for h in hits):
            hits.append((rid, msg, instead, s[m.start():m.end()].strip(" ,;:")))
    if words(s) > 25:
        hits.append(("long-sentence", f"has {words(s)} words (GOV.UK: split sentences over 25)",
                     "two sentences, or a table", ""))
    return hits


def finding(route: str, rule: str, sentence: str, match: str, message: str, instead: str, block: dict | None = None,
            layer: str = "rendered") -> dict:
    b = block or {"el": "main", "heading": "", "hidden": False}
    return {"route": route, "rule": rule, "sentence": sentence, "match": match, "message": message, "instead": instead,
            "layer": layer, "where": b["el"], "heading": b.get("heading", ""), "hidden": b.get("hidden", True),
            "gate": rule in GATE and layer == "rendered"}


def prose(page: dict, regions=("main", "footer", "dialog")) -> list[dict]:
    return [b for b in page.get("blocks", []) if not b["data"] and not b.get("content") and b["region"] in regions]


def copy_lint(pages: dict, server_html: dict | None = None) -> list[dict]:
    """Sentence by sentence, the tells in the prose of each route. Data (tables, tiles, labels) is not prose;
    content from the records and the server HTML (which repeats the page for crawlers, records content included)
    are linted for the report but never gate."""
    found = []
    for route, page in sorted(pages.items()):
        blocks = page.get("blocks", [])
        data_numbers = {n for b in blocks if b["data"] for n in NUMBER.findall(b["text"])}
        triads, ss, prev_heading = [], [], None
        opening = next(iter(prose(page, ("main",))), None)
        if opening and not re.search(r"\bp\.(lede|sub)\b", opening["el"]):
            opening = None  # not the page's own introduction
        for b in prose(page):
            first, prev_heading = b["heading"] != prev_heading, b["heading"]
            for i, s in enumerate(sentences(b["text"])):
                ss.append(s)
                # A page may name the product in its opening paragraph; the tell is the product as the subject
                # sentence after sentence below it.
                found += [finding(route, rid, s, quote, msg, instead, b)
                          for rid, msg, instead, quote in lint_sentence(s)
                          if not (rid == "product-subject" and b is opening)]
                restated = sorted(n for n in NUMBER.findall(s) if n in data_numbers)
                if restated:
                    found.append(finding(route, "restates-number", s, ", ".join(restated),
                                         "repeats a number shown in a tile, table or chart on the same page",
                                         "the tile or table alone; prose says what the numbers cannot", b))
                hw = {w for w in re.findall(r"[a-z]+", (b["heading"] or "").lower()) if w not in STOP}
                shared = hw & set(re.findall(r"[a-z]+", s.lower()))
                # A question under a problem's title is its statement, not a caption.
                if (first and i == 0 and b["region"] == "main" and b["tag"] != "li" and not s.endswith("?") and hw
                        and len(shared) >= len(hw) / 2):
                    found.append(finding(route, "caption-restates-heading", s, ", ".join(sorted(shared)),
                                         f"restates its heading \"{b['heading']}\"",
                                         "the heading, a better element, or nothing", b))
                if TRIAD.search(s):
                    triads.append((s, b))
        if len(triads) >= 3:
            found += [finding(route, "rule-of-three", s, "", f"one of {len(triads)} lists of three on this route",
                              "the one item that matters, or a table", b) for s, b in triads]
        lens = [words(s) for s in ss if words(s) >= 4]
        if len(lens) >= 8 and statistics.pstdev(lens) / statistics.mean(lens) < 0.35:
            found.append(finding(route, "uniform-rhythm", f"{len(lens)} sentences, mean {statistics.mean(lens):.1f} "
                                 f"words, spread {statistics.pstdev(lens):.1f}", "",
                                 "every sentence has the same length", "fewer sentences"))
        for b in [b for b in page.get("blocks", []) if b.get("content") and b["region"] == "main"]:
            for s in sentences(b["text"]):
                found += [finding(route, rid, s, quote, msg, instead, b, layer="content")
                          for rid, msg, instead, quote in lint_sentence(s)]
    for route, blocks in sorted((server_html or {}).items()):
        if route in pages:
            found += [finding(route, rid, s, quote, msg, instead, b, layer="server HTML")
                      for b in blocks for s in sentences(b["text"]) for rid, msg, instead, quote in lint_sentence(s)]
    seen, out = set(), []
    for f in found:
        k = (f["route"], f["rule"], f["layer"], f["sentence"])
        if k not in seen:
            seen.add(k)
            out.append(f)
    return out


def duplicates(pages: dict) -> list[dict]:
    """Sentences of more than 8 words on more than one route, and sentences said twice on one route."""
    where, text, within = defaultdict(set), {}, []
    for route, page in pages.items():
        here = Counter()
        for b in prose(page, ("main", "footer")):
            for s in sentences(b["text"]):
                if words(s) > DUP_WORDS:
                    k = norm(s)
                    where[k].add((route, b["region"]))
                    text.setdefault(k, s)
                    if b["region"] == "main":
                        here[k] += 1
        within += [(route, k) for k, n in here.items() if n > 1]
    out = []
    for k, places in where.items():
        rs = sorted({r for r, _ in places})
        if len(rs) > 1:
            out.append({"kind": "across routes", "sentence": text[k], "key": k, "routes": len(rs),
                        "templates": sorted({template(r) for r in rs}), "regions": sorted({g for _, g in places}),
                        "example_routes": rs[:4]})
    for route, k in sorted(within):
        out.append({"kind": "within a route", "sentence": text[k], "key": f"{template(route)} | within | {k}",
                    "routes": 1, "templates": [template(route)], "regions": ["main"], "example_routes": [route]})
    return sorted(out, key=lambda d: (-d["routes"], d["key"]))


def footer(pages: dict) -> dict:
    """The footer's own words (not its links or headings), from the first route that has a footer."""
    for route in sorted(pages):
        bl = [b for b in pages[route].get("blocks", []) if b["region"] == "footer" and b["tag"] == "p"]
        if bl:
            return {"route": route, "words": sum(words(b["text"]) for b in bl), "limit": FOOTER_WORDS,
                    "text": [b["text"] for b in bl]}
    return {"route": None, "words": 0, "limit": FOOTER_WORDS, "text": []}


def section_key(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\d[\d.,]*", "#", re.sub(r"\b(hf|S)-[0-9a-f]{12}\b", "‹id›", s))).strip()


def word_counts(pages: dict) -> dict:
    """The site's own prose a reader is shown in <main>, per section (the h2 or h3 above it) and per page; for a
    page type such as /s/*/, the largest of its routes. Data, records content and text behind a disclosure are
    not counted."""
    out: dict[str, dict] = {}

    def keep(key: str, n: int, route: str) -> None:
        if n and n > out.get(key, {"words": -1})["words"]:
            out[key] = {"words": n, "route": route}

    for route, page in sorted(pages.items()):
        t, per = template(route), Counter()
        for b in prose(page, ("main",)):
            if not b["hidden"]:
                per[section_key(b.get("section") or "") or "top"] += words(re.sub(AGO, "ago", b["text"]))
        for section, n in per.items():
            keep(f"{t} § {section}", n, route)
        keep(f"{t} § whole page", sum(per.values()), route)
    return dict(sorted(out.items()))


def budget_check(counts: dict, budget: dict, reviewed: dict | None = None) -> tuple[list[str], list[str]]:
    """(over, under). A reviewed entry with a reason sets the budget of a new page or section, or raises one."""
    over, under = [], []
    ok = {k: v["words"] for k, v in (reviewed or {}).items() if str(v.get("why", "")).strip()}
    for key, c in sorted(counts.items()):
        b = ok.get(key, budget.get(key))
        if key in (reviewed or {}) and key not in ok:
            over.append(f"{key}: listed in tests/clarity/reviewed.json without a reason")
        elif b is None:
            over.append(f"{key}: {c['words']} words and no budget, largest on {c['route']}; list it in "
                        "tests/clarity/reviewed.json with the reason")
        elif c["words"] > b:
            over.append(f"{key}: {c['words']} words, budget {b} (+{c['words'] - b}), largest on {c['route']}; cut as "
                        "many as you add, or list the budget in tests/clarity/reviewed.json with the reason")
        elif c["words"] < b:
            under.append(f"{key}: {c['words']} words, budget {b}")
    return over, under


# --------------------------------------------------------------------------------------------- the layout
def pattern(kind: str, detail: str) -> str:
    """The detail without the numbers a font or the amount of content can move; a gap's size stays."""
    return detail if kind == "off-scale-gap" else re.sub(r"\d+(\.\d+)?(?= ?(px|x |:1))", "N", detail)


def layout_faults(pages: dict) -> list[dict]:
    """One row per pattern: page type, width (or view, for contrast), kind, element and detail."""
    rows: dict[str, dict] = {}

    def put(route: str, view: str, kind: str, el: str, detail: str, extra: dict | None = None) -> None:
        part = view if kind == "low-contrast" else view.split("-")[0]
        key = f"{template(route)} | {part} | {kind} | {el} | {pattern(kind, detail)}"
        r = rows.setdefault(key, {"key": key, "kind": kind, "el": el, "detail": detail, "views": [], "routes": [],
                                  "gate": kind not in LAYOUT_REPORT, **(extra or {})})
        if view not in r["views"]:
            r["views"].append(view)
        if route not in r["routes"]:
            r["routes"].append(route)

    for route, page in sorted(pages.items()):
        for view, m in page["layout"].items():
            for f in m["faults"]:
                put(route, view, f["kind"], f["el"], f["detail"], {"gap": f.get("gap")} if "gap" in f else None)
            for k in m.get("styles", {}):
                el, props = k.rsplit(" {", 1)
                put(route, view, "inline-style", el, "style attribute {" + props)
            for e in m.get("errors", []):
                put(route, view, "script-error", "", e)
    for r in rows.values():
        r["views"].sort()
    return sorted(rows.values(), key=lambda r: r["key"])


def fold_counts(pages: dict) -> dict:
    return {r: {v: m["fold"] for v, m in p["layout"].items() if "fold" in m} for r, p in sorted(pages.items())}


# --------------------------------------------------------------------------------------------- the parity
def structure_key(s: str) -> str:
    return re.sub(r"\d[\d.,]*", "#", s)


def parity(pages: dict, pairs: dict[str, tuple[str, str]]) -> list[dict]:
    """For each track, what an import shows that a pull-request submission does not, and the reverse."""
    out = []
    for track, (imp, pr) in sorted(pairs.items()):
        a, b = pages[imp]["structure"], pages[pr]["structure"]
        for part in ("headings", "charts", "tiles"):
            sa, sb = {structure_key(x) for x in a[part]}, {structure_key(x) for x in b[part]}
            for side, items in (("import", sa - sb), ("pull request", sb - sa)):
                out += [{"track": track, "part": part, "only_in": side, "item": x, "import": imp, "pull_request": pr}
                        for x in sorted(items)]
    return out


def parity_pairs(site: Path) -> dict[str, tuple[str, str]]:
    """Per track, the first import (hf-) and the first pull-request submission the build publishes."""
    found: dict[str, dict[str, str]] = defaultdict(dict)
    for f in sorted((site / "api" / "submissions").glob("*.json")):
        v = json.loads(f.read_text())
        kind = v.get("source") if v.get("source") in ("hf", "github") else None
        if kind and kind not in found[v["board"]]:
            found[v["board"]][kind] = f"/s/{v['id']}/"
    return {t: (k["hf"], k["github"]) for t, k in sorted(found.items()) if "hf" in k and "github" in k}


# ------------------------------------------------------------------------------------------ the whole run
def run(site: Path, rs: list[str] | None = None, workers: int = 3, clock: float | None = None) -> dict:
    t0 = time.time()
    rs = rs or routes(site)
    pairs = parity_pairs(site)
    rs = sorted(set(rs) | {r for p in pairs.values() for r in p})
    srv, url = serve(site)
    try:
        pages = collect(url, rs, workers=workers, clock=clock)
    finally:
        srv.shutdown()
    t1 = time.time()
    rep = {
        "routes": rs,
        "copy": copy_lint(pages, {r: html_text(site, r) for r in rs}),
        "duplicates": duplicates(pages),
        "footer": footer(pages),
        "words": word_counts(pages),
        "layout": layout_faults(pages),
        "fold": fold_counts(pages),
        "parity": parity(pages, pairs),
        "pairs": pairs,
        "seconds": {"browser": round(t1 - t0, 1), "checks": round(time.time() - t1, 1)},
    }
    rep["pages"] = pages
    return rep


# ------------------------------------------------------------------------------------------- the baseline
LISTS = ("copy", "duplicates", "layout", "parity")


def copy_key(f: dict) -> str:
    return f"{template(f['route'])} | {f['rule']} | {f['layer']} | {norm(f['sentence'])}"


def baseline_of(rep: dict) -> dict:
    """What tests/clarity/baseline.json holds: the gated findings, keyed by page type and a stable description
    (the sentence, the element), so they compare equal across builds and machines."""
    return {
        "copy": sorted({copy_key(f) for f in rep["copy"] if f["gate"]}),
        "duplicates": sorted({d["key"] for d in rep["duplicates"]}),
        "footer_words": rep["footer"]["words"],
        "layout": sorted({r["key"] for r in rep["layout"] if r["gate"]}),
        "parity": sorted({f"{p['track']} | {p['part']} | only in {p['only_in']} | {p['item']}" for p in rep["parity"]}),
    }


def compare(now: dict, base: dict, reviewed: dict | None = None) -> tuple[dict, dict, list[str]]:
    """(new, fixed, unexplained). New fails; fixed is a warning (a drop always passes); a reviewed entry without
    a reason fails."""
    reviewed = reviewed or {}
    new, fixed = {}, {}
    for k in LISTS:
        rv = {e["key"] for e in reviewed.get(k, [])}
        ok = set(base.get(k, [])) | rv
        new[k] = sorted(set(now.get(k, [])) - ok)
        fixed[k] = sorted(ok - set(now.get(k, [])))
    n, b = now.get("footer_words", 0), base.get("footer_words", FOOTER_WORDS)
    new["footer_words"] = [n] if n > b else []
    fixed["footer_words"] = [n] if n < b else []
    unexplained = [f"{k}: {e['key']}" for k in LISTS for e in reviewed.get(k, []) if not str(e.get("why", "")).strip()]
    return new, fixed, unexplained


def ratchet(now: dict, base: dict) -> dict:
    """The baseline shrunk to what is still there; nothing is added."""
    out = {k: sorted(set(base.get(k, [])) & set(now.get(k, []))) for k in LISTS}
    out["footer_words"] = min(base.get("footer_words", now["footer_words"]), now["footer_words"])
    return out


class Files:
    """tests/clarity: baseline.json (shrinks), budget.json (shrinks), reviewed.json (additions, each with why)."""

    def __init__(self, d: Path):
        self.dir = Path(d)
        load = lambda n: json.loads((self.dir / n).read_text()) if (self.dir / n).exists() else {}  # noqa: E731
        self.baseline, self.budget, self.reviewed = load("baseline.json"), load("budget.json"), load("reviewed.json")

    def update(self, mode: str, rep: dict) -> None:
        now, words_now = rep["now"], {k: v["words"] for k, v in rep["words"].items()}
        if mode == "record":  # only to start the files; CI refuses a pull request that grows them
            self.baseline, self.budget = now, words_now
        elif mode == "ratchet":
            self.baseline = ratchet(now, self.baseline)
            self.budget = {k: min(v, words_now[k]) for k, v in self.budget.items() if k in words_now}
            self.reviewed = {k: [e for e in v if e["key"] in set(now.get(k, []))] if k in LISTS else
                             {b: e for b, e in v.items() if b in words_now} for k, v in self.reviewed.items()}
        elif mode == "propose":
            new, _, _ = compare(now, self.baseline, self.reviewed)
            for k in LISTS:
                self.reviewed.setdefault(k, []).extend({"key": key, "why": ""} for key in new[k])
            limits = {**self.budget, **{k: v["words"] for k, v in self.reviewed.get("budget", {}).items()}}
            for key, n in words_now.items():
                if n > limits.get(key, -1):
                    self.reviewed.setdefault("budget", {})[key] = {"words": n, "why": ""}
        else:
            raise SystemExit(f"CLARITY_BASELINE={mode}: use ratchet, propose or record")
        self.dir.mkdir(parents=True, exist_ok=True)
        for name, v in (("baseline.json", self.baseline), ("budget.json", self.budget),
                        ("reviewed.json", self.reviewed)):
            if v or (self.dir / name).exists():
                (self.dir / name).write_text(json.dumps(v, indent=1, sort_keys=True, ensure_ascii=False) + "\n")


def growth(base: Path, head: Path) -> list[str]:
    """What baseline.json and budget.json in head add to base: keys, a higher footer count, a higher budget."""
    def load(d: Path, n: str):
        f = Path(d) / n
        return json.loads(f.read_text()) if f.exists() else None

    out = []
    b, h = load(base, "baseline.json"), load(head, "baseline.json")
    if b is not None and h is not None:
        for k in LISTS:
            out += [f"baseline.json {k} gains: {x}" for x in sorted(set(h.get(k, [])) - set(b.get(k, [])))]
        if h.get("footer_words", 0) > b.get("footer_words", 0):
            out.append(f"baseline.json raises footer_words: {b.get('footer_words')} -> {h['footer_words']}")
    b, h = load(base, "budget.json"), load(head, "budget.json")
    if b is not None and h is not None:
        for k in sorted(h):
            if k not in b:
                out.append(f"budget.json gains {k}: {h[k]}")
            elif h[k] > b[k]:
                out.append(f"budget.json raises {k}: {b[k]} -> {h[k]}")
    return out


def precision_sample(rep: dict, per_rule: int = 10, seed: int = 20261129) -> list[dict]:
    """Random flags per copy rule, for a person to label as right or wrong (principles.md, "Precision")."""
    rnd = random.Random(seed)
    by = defaultdict(list)
    for f in rep["copy"]:
        if f["layer"] == "rendered":
            by[f["rule"]].append(f)
    out = []
    for rule, fs in sorted(by.items()):
        distinct = list({norm(f["sentence"]): f for f in fs}.values())
        out += rnd.sample(distinct, min(per_rule, len(distinct)))
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--site", help="a static build (scripts/build_static.py --out)")
    ap.add_argument("--routes", default="", help="comma-separated routes; default: every page of the build")
    ap.add_argument("--sample", type=int, default=0, help="at most this many pages of each data type (/s/, ...)")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--json", default="", help="write the full report here")
    ap.add_argument("--growth", nargs=2, metavar=("BASE", "HEAD"), help="fail if HEAD's tests/clarity files grow")
    a = ap.parse_args()
    if a.growth:
        g = growth(Path(a.growth[0]), Path(a.growth[1]))
        print("\n".join(g) if g else "tests/clarity: nothing added to the baseline or the budgets")
        if g:
            raise SystemExit("These entries were added outside tests/clarity/reviewed.json. Fix the pages, or move "
                             "each entry to reviewed.json with the reason it was accepted.")
        return
    if not a.site:
        ap.error("--site is required")
    site = Path(a.site)
    rs = [r if r.endswith("/") else r + "/" for r in a.routes.split(",") if r] or routes(site)
    if a.sample:
        rs = sample(rs, a.sample)
    rep = run(site, rs, a.workers)
    if a.json:
        Path(a.json).write_text(json.dumps(rep, indent=1, ensure_ascii=False))
    gate = Counter(f["rule"] for f in rep["copy"] if f["gate"])
    report = Counter(f["rule"] for f in rep["copy"] if not f["gate"])
    lc = Counter(r["kind"] for r in rep["layout"])
    print(json.dumps({"routes": len(rep["routes"]), "seconds": rep["seconds"], "copy (gate)": dict(gate.most_common()),
                      "copy (report)": dict(report.most_common()), "duplicates": len(rep["duplicates"]),
                      "footer_words": rep["footer"]["words"], "layout patterns": dict(lc.most_common()),
                      "parity_gaps": len(rep["parity"])}, indent=1))


if __name__ == "__main__":
    main()
