"""Clarity checks for a static build of the site: copy, repetition, word budgets, layout and parity.

    python scripts/clarity.py --site _site [--json report.json] [--sample 3] [--routes /,/how]

Every route of the build is opened in headless Chrome, at 1280 and 390 px in the light and the dark theme,
and checked against the principles of the owner's review of 2026-11-29:

- copy: phrases and patterns readers take for machine-written text, in the rendered text and in the HTML a
  crawler reads (COPY_RULES, with the sources in the comments);
- repetition: a sentence of more than 8 words on more than one route, and the footer's own words;
- words: the words a reader is shown on each route, against tests/clarity/budget.json;
- layout: elements outside their parent, sideways scrolling, clipped text, touching boxes, gaps off the
  spacing scale, left edges 1 to 7 px apart, targets under 24 px, inline style attributes;
- parity: an import and a pull-request submission on the same track show the same sections and charts.

tests/test_clarity.py runs this on a small fixture build; tests/clarity/baseline.json holds the violations
known on 2026-11-29, which may only shrink.
"""

from __future__ import annotations

import argparse
import fcntl
import html
import json
import os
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
VIEWS = [(1280, "light"), (1280, "dark"), (390, "light"), (390, "dark")]
# A 4 px base with the steps Primer, Stripe and Braid share; 2 px for hairline pairs such as a label and its
# value. Gaps within 1 px of a step count as on the scale (borders and rounding).
SCALE = [2, 4, 8, 12, 16, 24, 32, 48, 64, 96]
TOLERANCE = 1.0
FOOTER_WORDS = 25
DUP_WORDS = 8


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
             "--disable-background-networking", "--disable-component-update", "--disable-sync", "--disable-default-apps",
             "--disable-extensions", "--hide-scrollbars", "--mute-audio", "--font-render-hinting=none",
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
        while time.time() < end:
            if not self.inflight and time.time() - self.last_net > 0.2 and self.eval(
                    "!!(document.getElementById('announcer') || {}).textContent"):
                break
            time.sleep(0.05)
        self.eval("document.fonts.ready.then(() => new Promise(r => setTimeout(r, 50)))", wait=True)

    def eval(self, expr: str, wait: bool = False):
        r = self.send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": wait})
        if "exceptionDetails" in r:
            raise RuntimeError(r["exceptionDetails"].get("exception", {}).get("description", "evaluation failed"))
        return r.get("result", {}).get("value")

    def measure(self, text: bool) -> dict:
        opts = json.dumps({"scale": SCALE, "tol": TOLERANCE, "text": text})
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


def collect(url: str, rs: list[str], views=VIEWS, workers: int = 3, clock: float | None = None) -> dict:
    """Every route at every view: layout everywhere, text and structure at the first view."""
    chrome = Chrome()
    pages: dict[str, dict] = {}
    todo = list(rs)
    lock = threading.Lock()
    failed: list[str] = []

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
                for width in sorted({w for w, _ in views}, reverse=True):
                    themes = [t for w, t in views if w == width]
                    tab.view(width, themes[0])
                    tab.open(url + r)
                    for i, theme in enumerate(themes):
                        if i:
                            tab.theme(theme)
                            tab.eval("new Promise(r => setTimeout(r, 50))", wait=True)
                        m = tab.measure(text=(width, theme) == views[0])
                        if (width, theme) == views[0]:
                            page.update(blocks=m.pop("blocks"), structure=m.pop("structure"), title=m.pop("title"),
                                        description=m.pop("description"))
                        m["errors"] = list(tab.errors)
                        page["layout"][f"{width}-{theme}"] = m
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
    f = site / route.lstrip("/") / "index.html"
    h = f.read_text(errors="replace")
    out = []
    m = re.search(r'<meta name="description" content="([^"]*)"', h)
    if m:
        out.append({"tag": "meta", "el": "meta[name=description]", "text": html.unescape(m.group(1)), "region": "head"})
    m = re.search(r'<main id="app"[^>]*>(.*?)</main>', h, re.S)
    if m:
        body = re.sub(r"<(code|pre|kbd)\b[^>]*>.*?</\1>", " ‹code› ", m.group(1), flags=re.S)
        for part in re.split(r"</?(?:p|li|h[1-6]|dd|dt|td|th|div|ol|ul)\b[^>]*>", body):
            t = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", part))).strip()
            if t:
                out.append({"tag": "html", "el": "main (server HTML)", "text": re.sub(r"\s+([.,;:])", r"\1", t),
                            "region": "main"})
    return out


# ----------------------------------------------------------------------------------------------- the copy
WORD = re.compile(r"[A-Za-z0-9][\w'’.-]*")


def words(text: str) -> int:
    return len(WORD.findall(text.replace("‹code›", "x")))


ABBR = r"(?<!\be\.g\.)(?<!\bi\.e\.)(?<!\bvs\.)(?<!\bcf\.)(?<!\bet al\.)(?<!\bNo\.)(?<!\bFig\.)"


def sentences(text: str) -> list[str]:
    parts = re.split(ABBR + r"(?<=[.!?])\s+(?=[A-Z0-9‹\"“(])", text)
    return [p.strip() for p in parts if p.strip()]


def norm(s: str) -> str:
    """A sentence with its numbers and relative times masked, so templated repeats compare equal."""
    s = re.sub(r"(?i)\b(\d+|an?|one) (second|minute|min|hour|day|week|month|year)s? ago\b|\bjust now\b", "# ago", s)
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
    r"\bfield-aligned\b", r"\bkey(word)?s? (of|in) the (statement|index)\b",
    r"\bbelow zero\b", r"\b(at|below|above) the (tolerance|bound|threshold|front)\b",
    r"\bat (least|most) (\d|one|two|three|four|five|ten)",  # a bound in a statement, not a hedge
    r"\bThe Ignition Problems\b", r"\bIgnition Problems\b",
]
ALLOW_RE = re.compile("|".join(ALLOW), re.I)

def alt(*words: str) -> str:
    return "(" + "|".join(words) + ")"


ELEMENTS = alt("page", "section", "panel", "chart", "graph", "plot", "table", "list", "tab", "view", "card", "tile",
               "line", "bar", "axis", "legend", "pill", "badge", "column", "row", "figure", "dot", "point", "marker",
               "cell", "colou?r", "square", "circle", "step")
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
HEDGES = alt("so far", "where (they|it) fits?", "at least", "for now",
             "until (ignition|the verifier|it|someone|we|then|re-?run)", "as of now", "at the moment", "if any",
             "where available", "where we have them", "not yet")

# Each rule: id, pattern, what is wrong, what carries the job instead. The research behind them is in the owner's
# principles (2026-11-29): Wikipedia's "Signs of AI writing", GOV.UK content design, Microsoft's style guides,
# Primer, and Nielsen Norman Group on instructional text.
COPY_RULES: list[tuple[str, str, str, str]] = [
    # Text that explains the interface (NN/g on info tips; Microsoft: "don't explain the obvious").
    ("explains-ui", rf"\b(the|this|each|every) {ELEMENTS}s?\b[^.]{{0,40}}?\b{READS}\b",
     "explains how to read an element", "a legend, a direct label, an axis title or a clearer name"),
    ("explains-ui", r"\b(point at|hover( over)?|tap( on)?|click( on)?|drag|swipe|scroll"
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
     r"|,\s+not\s+(?!only\b|just\b|yet\b|even\b|all\b|every\b|always\b|enough\b)(a |an |the )?\w+",
     "uses an 'X, not Y' contrast", "say what it is"),
    ("qualifier", rf"\b{HEDGES}\b", "hedges the claim", "the claim, or a state marker that links to the caveat"),
    ("product-subject", r"^(Ignition|Ignition's|ignition\.cafe)\b", "makes the product the subject",
     "the thing the reader cares about as the subject"),
    ("colon-label", r"^[A-Z][\w' ,/-]{1,30}:\s+(?!\S*\d)\S+(\s+\S+){4,}",
     "starts with a label and a colon (inline-header list)", "a heading or a table column, or a plain sentence"),
    ("em-dash", r"—", "uses an em dash", "a full stop or a comma"),
    ("exclamation", r"!(\s|$)", "uses an exclamation mark", "a full stop"),
]
COMPILED = [(rid, re.compile(p, re.IGNORECASE | re.MULTILINE), msg, instead) for rid, p, msg, instead in COPY_RULES]
# Plain numbers: a decimal or three digits or more; not a year, a date, a time or part of an id.
NUMBER = re.compile(r"(?<![\w.:-])(?!(?:19|20)\d\d\b)(\d+\.\d+|\d{3,})(?![\w:-]|\.\d)")
STOP = set("a an the of in on for to and or with by from at is are this that these those its it as be".split())


def lint_sentence(s: str) -> list[tuple[str, str, str, str]]:
    if words(s) < 3:
        return []  # a label, not a sentence
    masked = ALLOW_RE.sub(lambda m: "x" * len(m.group(0)), s)
    hits = []
    for rid, rx, msg, instead in COMPILED:
        m = rx.search(masked)
        if m:
            hits.append((rid, msg, instead, s[m.start():m.end()]))
    if words(s) > 25:
        hits.append(("long-sentence", f"has {words(s)} words (GOV.UK: split sentences over 25)",
                     "two sentences, or a table", ""))
    return hits


def finding(route: str, rule: str, sentence: str, match: str, message: str, instead: str, block: dict | None = None,
            layer: str = "rendered") -> dict:
    b = block or {"el": "main", "heading": "", "hidden": False}
    return {"route": route, "rule": rule, "sentence": sentence, "match": match, "message": message, "instead": instead,
            "layer": layer, "where": b["el"], "heading": b.get("heading", ""), "hidden": b.get("hidden", True)}


TRIAD = re.compile(r"\b[a-z][\w-]*(?: [a-z][\w-]*){0,2}, [a-z][\w-]*(?: [a-z][\w-]*){0,2},? (and|or) [a-z][\w-]*")


def copy_lint(pages: dict, server_html: dict | None = None) -> list[dict]:
    """Sentence by sentence, the tells in the prose of each route. Data (tables, tiles, labels) is not prose, and
    what a submitter wrote is shown as written."""
    found = []
    for route, page in sorted(pages.items()):
        blocks = page.get("blocks", [])
        prose = [b for b in blocks
                 if not b["data"] and not b.get("submitted") and b["region"] in ("main", "footer", "dialog")]
        data_numbers = {n for b in blocks if b["data"] for n in NUMBER.findall(b["text"])}
        triads, ss, prev_heading = [], [], None
        for b in prose:
            first, prev_heading = b["heading"] != prev_heading, b["heading"]
            for i, s in enumerate(sentences(b["text"])):
                ss.append(s)
                found += [finding(route, rid, s, quote, msg, instead, b) for rid, msg, instead, quote in lint_sentence(s)]
                restated = sorted(n for n in NUMBER.findall(s) if n in data_numbers)
                if restated:
                    found.append(finding(route, "restates-number", s, ", ".join(restated),
                                         "repeats a number shown in a tile, table or chart on the same page",
                                         "the tile or table alone; prose says what the numbers cannot", b))
                hw = {w for w in re.findall(r"[a-z]+", (b["heading"] or "").lower()) if w not in STOP}
                shared = hw & set(re.findall(r"[a-z]+", s.lower()))
                if first and i == 0 and b["region"] == "main" and b["tag"] != "li" and hw and len(shared) >= len(hw) / 2:
                    found.append(finding(route, "caption-restates-heading", s, ", ".join(sorted(shared)),
                                         f"restates its heading \"{b['heading']}\"",
                                         "the heading, a better element, or nothing", b))
                # A rhetorical triplet is made of common words; a list of names (UKAEA, IBM and STFC) is data.
                if TRIAD.search(s):
                    triads.append((s, b))
        if len(triads) >= 3:
            found += [finding(route, "rule-of-three", s, "", f"one of {len(triads)} lists of three on this route",
                              "the one item that matters, or a table", b) for s, b in triads]
        lens = [words(s) for s in ss if words(s) >= 4]
        if len(lens) >= 8 and statistics.pstdev(lens) / statistics.mean(lens) < 0.35:
            found.append(finding(route, "uniform-rhythm", f"{len(lens)} sentences, mean {statistics.mean(lens):.1f} words, "
                                 f"spread {statistics.pstdev(lens):.1f}", "", "every sentence has the same length",
                                 "fewer sentences"))
        subj = [s for s in ss if re.match(r"(Ignition|Ignition's)\b", s) and words(s) >= 3]
        if len(subj) >= 3:
            found.append(finding(route, "product-subject-repeated", " / ".join(subj[:4]), "",
                                 f"{len(subj)} sentences on this route have the product as their subject",
                                 "the records, the result or the reader as the subject"))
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
    """Sentences of more than 8 words on more than one route. Footer sentences count once per route."""
    where = defaultdict(set)
    text = {}
    for route, page in pages.items():
        for b in page.get("blocks", []):
            if b["region"] not in ("main", "footer") or b.get("submitted"):
                continue
            for s in sentences(b["text"]):
                if words(s) > DUP_WORDS:
                    k = norm(s)
                    where[k].add((route, b["region"]))
                    text.setdefault(k, s)
    out = []
    for k, places in where.items():
        rs = sorted({r for r, _ in places})
        if len(rs) > 1:
            regions = sorted({g for _, g in places})
            out.append({"sentence": text[k], "key": k, "routes": len(rs), "templates": sorted({template(r) for r in rs}),
                        "regions": regions, "example_routes": rs[:4]})
    return sorted(out, key=lambda d: (-d["routes"], d["key"]))


def footer(pages: dict) -> dict:
    """The footer's own words (not its links or headings), from the first route that has a footer."""
    for route in sorted(pages):
        bl = [b for b in pages[route].get("blocks", []) if b["region"] == "footer" and b["tag"] == "p"]
        if bl:
            return {"route": route, "words": sum(words(b["text"]) for b in bl), "limit": FOOTER_WORDS,
                    "text": [b["text"] for b in bl]}
    return {"route": None, "words": 0, "limit": FOOTER_WORDS, "text": []}


def word_counts(pages: dict) -> dict:
    """Words in <main> a reader is shown, and words behind a disclosure, per route."""
    out = {}
    for route, page in sorted(pages.items()):
        main = [b for b in page.get("blocks", []) if b["region"] == "main"]
        out[route] = {"shown": sum(words(norm_ago(b["text"])) for b in main if not b["hidden"]),
                      "hidden": sum(words(norm_ago(b["text"])) for b in main if b["hidden"])}
    return out


def norm_ago(t: str) -> str:
    return re.sub(r"\b(\d+|an?) (second|minute|min|hour|day|week|month|year)s? ago\b|\bjust now\b", "ago", t)


# --------------------------------------------------------------------------------------------- the layout
def layout_faults(pages: dict) -> list[dict]:
    """One row per fault and route, with the views it shows in (1280-light, 390-dark, ...)."""
    rows: dict[tuple, dict] = {}
    for route, page in sorted(pages.items()):
        for view, m in page["layout"].items():
            for f in m["faults"]:
                k = (route, f["kind"], f["el"], f["detail"])
                r = rows.setdefault(k, {"route": route, **f, "views": [], "n": {}})
                if view not in r["views"]:
                    r["views"].append(view)
                r["n"][view] = r["n"].get(view, 0) + 1
            if m["styled"]:
                k = (route, "inline-style", "", "")
                r = rows.setdefault(k, {"route": route, "kind": "inline-style", "el": "", "region": "",
                                        "detail": f"{m['styled']} elements with a style attribute",
                                        "styles": m["styles"], "views": []})
                r["views"].append(view)
            for e in m.get("errors", []):
                k = (route, "script-error", "", e)
                rows.setdefault(k, {"route": route, "kind": "script-error", "el": "", "region": "", "detail": e,
                                    "views": []})["views"].append(view)
    return list(rows.values())


def layout_counts(faults: list[dict]) -> dict:
    """Per route and view, the number of faults of each kind: what the baseline holds."""
    c: dict[str, Counter] = defaultdict(Counter)
    for f in faults:
        for v in f["views"]:
            c[f"{f['route']} {v}"][f["kind"]] += f.get("n", {}).get(v, 1)
    return {k: dict(sorted(v.items())) for k, v in sorted(c.items())}


def fold_counts(pages: dict) -> dict:
    return {r: {v: m["fold"] for v, m in p["layout"].items() if v.endswith("light")} for r, p in sorted(pages.items())}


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
            for x in sorted(sa - sb):
                out.append({"track": track, "part": part, "only_in": "import", "item": x, "import": imp, "pull_request": pr})
            for x in sorted(sb - sa):
                out.append({"track": track, "part": part, "only_in": "pull request", "item": x, "import": imp,
                            "pull_request": pr})
    return out


def parity_pairs(site: Path) -> dict[str, tuple[str, str]]:
    """Per track, the first import (hf-) and the first pull-request submission the build publishes."""
    found: dict[str, dict[str, str]] = defaultdict(dict)
    for f in sorted((site / "api" / "submissions").glob("*.json")):
        v = json.loads(f.read_text())
        kind = "hf" if v.get("source") == "hf" else "github" if v.get("source") == "github" else None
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
    faults = layout_faults(pages)
    rep = {
        "routes": rs,
        "copy": copy_lint(pages, {r: html_text(site, r) for r in rs}),
        "duplicates": duplicates(pages),
        "footer": footer(pages),
        "words": word_counts(pages),
        "layout": faults,
        "layout_counts": layout_counts(faults),
        "fold": fold_counts(pages),
        "parity": parity(pages, pairs),
        "pairs": pairs,
        "seconds": {"browser": round(t1 - t0, 1), "checks": round(time.time() - t1, 1)},
    }
    rep["pages"] = pages
    return rep


# ------------------------------------------------------------------------------------------- the baseline
def copy_key(f: dict) -> str:
    return f"{template(f['route'])} | {f['rule']} | {f['layer']} | {norm(f['sentence'])}"


def baseline_of(rep: dict) -> dict:
    """What tests/clarity/baseline.json holds: keys that compare equal across builds."""
    return {
        "copy": sorted({copy_key(f) for f in rep["copy"]}),
        "duplicates": sorted({d["key"] for d in rep["duplicates"]}),
        "footer_words": rep["footer"]["words"],
        "layout": rep["layout_counts"],
        "parity": sorted({f"{p['track']} | {p['part']} | only in {p['only_in']} | {p['item']}" for p in rep["parity"]}),
    }


def compare(now: dict, base: dict) -> tuple[dict, dict]:
    """(new, fixed) per check: new fails the test; fixed asks for the baseline to shrink."""
    new, fixed = {}, {}
    for k in ("copy", "duplicates", "parity"):
        a, b = set(now[k]), set(base.get(k, []))
        new[k], fixed[k] = sorted(a - b), sorted(b - a)
    new["footer_words"] = [now["footer_words"]] if now["footer_words"] > base.get("footer_words", FOOTER_WORDS) else []
    fixed["footer_words"] = [now["footer_words"]] if now["footer_words"] < base.get("footer_words", 0) else []
    new["layout"], fixed["layout"] = [], []
    bl = base.get("layout", {})
    for key in sorted(set(now["layout"]) | set(bl)):
        a, b = now["layout"].get(key, {}), bl.get(key, {})
        for kind in sorted(set(a) | set(b)):
            if a.get(kind, 0) > b.get(kind, 0):
                new["layout"].append(f"{key}: {kind} {b.get(kind, 0)} -> {a[kind]}")
            elif a.get(kind, 0) < b.get(kind, 0):
                fixed["layout"].append(f"{key}: {kind} {b[kind]} -> {a.get(kind, 0)}")
    return new, fixed


def ratchet(now: dict, base: dict) -> dict:
    """The baseline shrunk to what is still there; nothing new is added."""
    out = {k: sorted(set(base.get(k, [])) & set(now[k])) for k in ("copy", "duplicates", "parity")}
    out["footer_words"] = min(base.get("footer_words", now["footer_words"]), now["footer_words"])
    out["layout"] = {}
    for key, kinds in base.get("layout", {}).items():
        k2 = {kind: min(n, now["layout"].get(key, {}).get(kind, 0)) for kind, n in kinds.items()}
        k2 = {kind: n for kind, n in k2.items() if n}
        if k2:
            out["layout"][key] = k2
    return out


def budget_check(counts: dict, budget: dict) -> tuple[list[str], list[str]]:
    over, under = [], []
    for route, c in sorted(counts.items()):
        b = budget.get(route)
        if b is None:
            over.append(f"{route}: {c['shown']} words and no budget; add it to tests/clarity/budget.json")
        elif c["shown"] > b:
            over.append(f"{route}: {c['shown']} words, budget {b} (+{c['shown'] - b}); cut as many as you add")
        elif c["shown"] < b:
            under.append(f"{route}: {c['shown']} words, budget {b}; lower the budget")
    return over, under


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--site", required=True, help="a static build (scripts/build_static.py --out)")
    ap.add_argument("--routes", default="", help="comma-separated routes; default: every page of the build")
    ap.add_argument("--sample", type=int, default=0, help="at most this many pages of each data type (/s/, /solver/, ...)")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--json", default="", help="write the full report here")
    a = ap.parse_args()
    site = Path(a.site)
    rs = [r if r.endswith("/") else r + "/" for r in a.routes.split(",") if r] or routes(site)
    if a.sample:
        rs = sample(rs, a.sample)
    rep = run(site, rs, a.workers)
    if a.json:
        Path(a.json).write_text(json.dumps(rep, indent=1, ensure_ascii=False))
    c = Counter(f["rule"] for f in rep["copy"])
    lc = Counter(f["kind"] for f in rep["layout"])
    print(json.dumps({"routes": len(rep["routes"]), "seconds": rep["seconds"], "copy": dict(c.most_common()),
                      "duplicates": len(rep["duplicates"]), "footer_words": rep["footer"]["words"],
                      "layout": dict(lc.most_common()), "parity_gaps": len(rep["parity"])}, indent=1))


if __name__ == "__main__":
    main()
