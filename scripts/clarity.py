"""Clarity checks for a static build of the site.

    python scripts/clarity.py --site _site [--json report.json] [--sample 3] [--routes /,/how]
    python scripts/clarity.py --judge SITE --files BASE/tests/clarity --head tests/clarity [--summary FILE]

Every route of the build is opened in headless Chrome at 1280 px (light and dark) and 390 px (light).

Gates (a new entry fails): style attributes and style elements in the body, counted per page type; the page wider than a
390 px screen; targets under 24 by 24 px (WCAG 2.2, 2.5.8, with its spacing and inline exceptions); text
contrast in both themes, SVG text included; the footer's words; the words of each route; sentences of more
than 8 words, with their numbers masked, repeated across page types; and, for each submission, a section for
each kind of data its record holds. Prose is known by its role: the site's header, nav, footer and dialogs are
chrome and count once for the site; in main, tables, code, numbers, chart labels and generated lists of records
are data. All gates are mechanical and give the same answer on any machine.

Reports (for a person, never failing): every copy rule, which judges words and is wrong too often to gate
(principles.md, "Precision"); near-miss edges; gaps off the spacing scale; clipped text; sentences said twice
on one route; words per section; pages that state two things that cannot both be true.

tests/clarity/baseline.json and budget.json only shrink and keep every key. tests/clarity/reviewed.json holds
the additions a reviewer accepted, each with its reason. In CI a pull request is judged by the base branch's
checker and files (--judge); its own reviewed.json may add entries, and each one is shown on the pull request.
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
         "390-light": {"layout": True, "contrast": True}}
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
        self.urls: dict[str, str] = {}
        self.origin = "http://127.0.0.1:"
        self.failed: list[str] = []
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
            self.urls[p["requestId"]] = p.get("request", {}).get("url", "")
            self.last_net = time.time()
        elif method in ("Network.loadingFinished", "Network.loadingFailed"):
            self.inflight.discard(p["requestId"])
            self.last_net = time.time()
            # A fetch the server dropped leaves its section out of the page, silently: the page is measured again.
            u = self.urls.get(p["requestId"], "")
            if method == "Network.loadingFailed" and u.startswith(self.origin) and not p.get("canceled") \
                    and "ABORTED" not in p.get("errorText", ""):
                self.failed.append(f"{p.get('errorText')} {u}")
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
        self.errors, self.failed = [], []
        self.send("Page.navigate", {"url": url})
        end = time.time() + timeout
        self.loaded.wait(timeout)
        while not (not self.inflight and time.time() - self.last_net > 0.2
                   and self.eval("!!(document.getElementById('announcer') || {}).textContent")):
            if time.time() > end:
                raise TimeoutError(f"{url} did not finish loading in {timeout} s")
            time.sleep(0.05)
        self.eval("document.fonts.ready.then(() => new Promise(r => setTimeout(r, 50)))", wait=True)
        if self.failed:
            raise RuntimeError(f"{url}: {len(self.failed)} requests failed, first {self.failed[0]}")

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

    class Server(ThreadingHTTPServer):
        request_queue_size = 256  # the default, 5, drops connections when several tabs load at once

    srv = Server(("127.0.0.1", 0), partial(Quiet, directory=str(site)))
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


# Page types whose later path segments are ids: /s/<id>/, /problems/<id>/<version>/ and so on.
DYNAMIC = {"s", "solver", "library", "reports", "problems", "board", "compare"}
CHROME_REGIONS = {"header", "footer", "nav", "dialog"}  # outside <main>, by landmark (clarity.js, region)


def template(route: str) -> str:
    """The page type: /s/S-abc/ -> /s/*/, /problems/P1/v1.0/ -> /problems/*/*/."""
    parts = [p for p in route.strip("/").split("/") if p]
    if len(parts) > 1 and parts[0] in DYNAMIC:
        return "/" + parts[0] + "/" + "*/" * (len(parts) - 1)
    return route


def page_type(route: str, region: str) -> str:
    """Header, footer and dialogs are one page type for the whole site, so they are keyed once."""
    return "site chrome" if region in CHROME_REGIONS else template(route)


def archived(route: str) -> bool:
    """A released, versioned copy of a problem statement (/problems/P1/v1.0/): it repeats the statement by design."""
    return bool(re.match(r"^/problems/[^/]+/[^/]+/$", route))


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


def default_workers() -> int:
    """One tab per core plus one, at most four, and no more than free memory allows (about 600 MB a tab)."""
    try:
        free = next(int(ln.split()[1]) for ln in open("/proc/meminfo") if ln.startswith("MemAvailable")) // 1024
    except (OSError, StopIteration, ValueError):
        free = 2400
    return max(1, min(4, (os.cpu_count() or 2) + 1, (free - 400) // 600))


def collect(url: str, rs: list[str], workers: int | None = None, clock: float | None = None) -> dict:
    """Every route at every view of VIEWS: one load per width, the dark theme switched in place. A page that fails
    (Chrome crashed or ran out of memory, a page that did not load) is tried once more in a fresh Chrome."""
    pages: dict[str, dict] = {}
    widths = sorted({int(v.split("-")[0]) for v in VIEWS}, reverse=True)

    def measure(tab: Tab, r: str) -> dict:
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
                    page.update(blocks=m.pop("blocks"), structure=m.pop("structure"), title=m.pop("title"),
                                footer=m.pop("footer"), path=m.pop("path"))
                m["errors"] = list(tab.errors)
                page["layout"][view] = m
        return page

    def attempt(todo: list[str], n: int) -> dict[str, str]:
        chrome, lock, failed = Chrome(), threading.Lock(), {}

        def work():
            try:
                tab = chrome.tab()
                if clock:
                    tab.clock(clock)
            except (RuntimeError, TimeoutError, OSError) as e:
                with lock:
                    failed.update({r: f"no tab: {e}" for r in todo})
                    todo.clear()
                return
            while True:
                with lock:
                    if not todo:
                        return
                    r = todo.pop(0)
                try:
                    page = measure(tab, r)
                    with lock:
                        pages[r] = page
                except (RuntimeError, TimeoutError, OSError) as e:
                    with lock:
                        failed[r] = str(e)
                    if chrome.proc.poll() is not None:  # Chrome is gone: hand the rest to the retry
                        with lock:
                            failed.update({x: "Chrome stopped" for x in todo})
                            todo.clear()
                        return

        threads = [threading.Thread(target=work) for _ in range(min(n, len(todo)) or 1)]
        try:
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        finally:
            chrome.close()
        return failed

    failed = attempt(list(rs), workers or default_workers())
    if failed:
        failed = attempt(sorted(failed), 1)
    if failed:
        raise RuntimeError("pages that could not be measured, twice:\n"
                           + "\n".join(f"{r}: {e}" for r, e in failed.items()))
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
    r"\bcolumn density\b", r"\bsquare roots?\b", r"\bsimply[- ]connected\b", r"\bfigures? of merit\b",
    r"\b(plasma|current|liquid|gas) columns?\b",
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
HEDGES = alt("so far", "where (they|it) fits?", "at least", "for now", "until (?-i:Ignition)", "until the verifier",
             "as of now", "at the moment", "where available", "where we have them")

# Each rule: id, pattern, what is wrong, what carries the job instead. The research behind them is in the owner's
# principles (2026-11-29): Wikipedia's "Signs of AI writing", GOV.UK content design, Microsoft's style guides,
# Primer, and Nielsen Norman Group on instructional text.
COPY_RULES: list[tuple[str, str, str, str]] = [
    # Text that explains the interface (NN/g on info tips; Microsoft: "don't explain the obvious").
    ("explains-ui", rf"\b(the|this|each|every)( [\w-]+)? {ELEMENTS}s?\b[^.]{{0,40}}?\b{READS}\b",
     "explains how to read an element", "a legend, a direct label, an axis title or a clearer name"),
    ("explains-ui", rf"\b(the|a|an|each|every) {VISUAL}( [\w-]+){{1,2}}? (is|are|shows?|marks?|means?)\b"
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
    # "Ignition" is also the physics: "Ignition requires a triple product of ..." is about the plasma.
    ("product-subject", r"^(?-i:Ignition(?! (of|requires?|occurs?|happens|needs|is (reached|achieved))\b)|Ignition's"
     r"|ignition\.cafe)\b", "makes the product the subject",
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
            "gate": False}


def prose(page: dict, regions=("main", "page", "footer", "dialog")) -> list[dict]:
    """What the copy rules read: the site's own sentences, not labels, legends, statements, tiles or data."""
    return [b for b in page.get("blocks", []) if not b["data"] and not b.get("exempt", b["data"])
            and not b.get("content") and b["region"] in regions]


def words_of(page: dict) -> list[dict]:
    """What the word gates count: everything a reader sees except data (tables, code, chart labels, numbers,
    lists of records) and text from the records (method notes, library entries, report bodies)."""
    return [b for b in page.get("blocks", []) if not b["data"] and not b.get("content")]


def copy_lint(pages: dict, server_html: dict | None = None) -> list[dict]:
    """Sentence by sentence, the tells in the prose of each route. Data (tables, tiles, labels) is not prose;
    content from the records and the server HTML (which repeats the page for crawlers, records content included)
    are linted for the report but never gate."""
    found = []
    for route, page in sorted(pages.items()):
        blocks = page.get("blocks", [])
        data_numbers = {n for b in blocks if b["data"] or b.get("exempt") for n in NUMBER.findall(b["text"])}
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
    """Sentences of more than 8 words, compared with their numbers masked, that appear on more than one page type
    (a gate): the header, nav, footer and dialogs count once for the whole site, and archived statement versions
    and redirected routes not at all. Sentences said twice on one route are a report. A sentence that spreads to
    one more page type is a new entry."""
    where: dict[str, dict[str, set]] = defaultdict(lambda: defaultdict(set))
    text, within = {}, []
    for route, page in pages.items():
        # A versioned copy repeats its statement by design; a route the page redirects (/boards -> /problems) is
        # the same page twice.
        if archived(route) or page.get("path", route).rstrip("/") != route.rstrip("/"):
            continue
        here = Counter()
        for b in words_of(page):
            for s in sentences(b["text"]):
                if words(s) > DUP_WORDS:
                    k = norm(s)
                    text.setdefault(k, re.sub(r"\s+", " ", s).strip())
                    where[k][page_type(route, b["region"])].add(route)
                    if b["region"] in ("main", "page"):
                        here[k] += 1
        within += [(route, k) for k, n in here.items() if n > 1]
    out = []
    for k, types in sorted(where.items()):
        if len(types) > 1:
            out += [{"kind": "across page types", "gate": True, "sentence": text[k], "page_type": t,
                     "key": f"{t} | {k}", "routes": sorted(rs), "also_on": sorted(set(types) - {t})}
                    for t, rs in sorted(types.items())]
    out += [{"kind": "within a route", "gate": False, "sentence": text[k], "page_type": template(route),
             "key": f"{template(route)} | within | {k}", "routes": [route], "also_on": []}
            for route, k in sorted(within)]
    return out


def footer(pages: dict) -> dict:
    """Every word in the footer element, links and headings included: a sentence added anywhere in it counts."""
    for route in sorted(pages):
        f = pages[route].get("footer")
        if f and f.get("words"):
            return {"route": route, **f}
    return {"route": None, "words": 0, "text": ""}


def section_key(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\d[\d.,]*", "#", re.sub(r"\b(hf|S)-[0-9a-f]{12}\b", "‹id›", s))).strip()


WHOLE = " § whole page"
NEW_ROUTE = " § a new route"


def word_counts(pages: dict) -> dict:
    """The words a reader is shown on each route, outside the site's chrome: a budget per route, and per page
    type the largest route as the budget of a new route of that type. Per section for the report. Data, records
    content, text behind a disclosure and released statement versions (copies, frozen) are not counted."""
    out: dict[str, dict] = {}

    def keep(key: str, n: int, route: str) -> None:
        if n and n > out.get(key, {"words": -1})["words"]:
            out[key] = {"words": n, "route": route}

    for route, page in sorted(pages.items()):
        if archived(route):
            continue
        t, per = template(route), Counter()
        for b in words_of(page):
            if not b["hidden"] and b["region"] in ("main", "page"):
                per[section_key(b.get("section") or "") or "top"] += words(re.sub(AGO, "ago", b["text"]))
        for section, n in per.items():
            keep(f"{t} § {section}", n, route)
        out[route + WHOLE] = {"words": sum(per.values()), "route": route}
        keep(t + NEW_ROUTE, sum(per.values()), route)
    return dict(sorted(out.items()))


def gated_words(counts: dict) -> dict:
    return {k: v["words"] for k, v in counts.items() if k.endswith((WHOLE, NEW_ROUTE))}


def budget_check(counts: dict, budget: dict, reviewed: dict | None = None) -> tuple[list[str], list[str]]:
    """(over, under). Each known route has its own budget; a new route gets the largest of its page type. A
    reviewed entry with a reason sets or raises a budget."""
    over, under = [], []
    reviewed = reviewed or {}
    ok = {k: v["words"] for k, v in reviewed.items() if explained(v)}
    for key, c in sorted(counts.items()):
        if not key.endswith((WHOLE, NEW_ROUTE)):
            continue
        fallback = template(key[:-len(WHOLE)]) + NEW_ROUTE if key.endswith(WHOLE) else None
        b = ok.get(key, budget.get(key, budget.get(fallback) if fallback else None))
        if key in reviewed and key not in ok:
            over.append(f"{key}: listed in tests/clarity/reviewed.json without a reason of five words or more")
        elif b is None:
            over.append(f"{key}: {c['words']} words and no budget; list it in tests/clarity/reviewed.json with the "
                        "reason")
        elif c["words"] > b:
            over.append(f"{key}: {c['words']} words, budget {b} (+{c['words'] - b}), on {c['route']}; cut as many as "
                        "you add, or list the budget in tests/clarity/reviewed.json with the reason")
        elif c["words"] < b and key in budget:
            under.append(f"{key}: {c['words']} words, budget {b}")
    return over, under


# --------------------------------------------------------------------------------------------- the layout
# Gated: mechanical and the same on every machine. The rest is a report.
GATE_LAYOUT = {"inline-style", "small-target", "low-contrast"}


def pattern(kind: str, detail: str) -> str:
    """The detail without the numbers a font or the amount of content can move; a gap's size stays."""
    return detail if kind == "off-scale-gap" else re.sub(r"\d+(\.\d+)?(?= ?(px|x |:1))", "N", detail)


def layout_key(route: str, view: str, kind: str, region: str, el: str, detail: str) -> str:
    ptype, (width, theme) = page_type(route, region), view.split("-")
    if kind == "inline-style":
        return f"inline-style | {ptype} | {el} | {detail}"
    if kind in ("page-overflow", "small-target"):
        return f"{kind} | {ptype} | {width} | {el}"
    if kind == "low-contrast":
        return f"low-contrast | {ptype} | {theme} | {el} | {detail.split(', ', 1)[-1]}"
    return f"{kind} | {ptype} | {width} | {el} | {pattern(kind, detail)}"


def layout_faults(pages: dict) -> list[dict]:
    """One row per pattern: kind, page type (the chrome once for the site), view, element; for style attributes
    also the most instances on one route."""
    rows: dict[str, dict] = {}

    def put(route: str, view: str, kind: str, region: str, el: str, detail: str, extra: dict | None = None,
            count: int = 1) -> None:
        key = layout_key(route, view, kind, region, el, detail)
        gate = kind in GATE_LAYOUT or (kind == "page-overflow" and view.startswith("390-"))
        r = rows.setdefault(key, {"key": key, "kind": kind, "el": el, "detail": detail, "views": [], "routes": [],
                                  "page_type": page_type(route, region), "gate": gate, "count": 0, **(extra or {})})
        r["count"] = max(r["count"], count)
        if view not in r["views"]:
            r["views"].append(view)
        if route not in r["routes"]:
            r["routes"].append(route)

    for route, page in sorted(pages.items()):
        for view, m in page["layout"].items():
            for f in m["faults"]:
                put(route, view, f["kind"], f.get("region", "main"), f["el"], f["detail"],
                    {"gap": f.get("gap")} if "gap" in f else None)
            for k, n in m.get("styles", {}).items():
                region, rest = k.split(" ", 1)
                el, props = rest.rsplit(" {", 1)
                put(route, view, "inline-style", region, el, "style attribute {" + props, count=n)
            for e in m.get("errors", []):
                put(route, view, "script-error", "main", "", e)
    for r in rows.values():
        r["views"].sort()
    return sorted(rows.values(), key=lambda r: r["key"])


def fold_counts(pages: dict) -> dict:
    return {r: {v: m["fold"] for v, m in p["layout"].items() if "fold" in m} for r, p in sorted(pages.items())}


# Statements of state that cannot both be true on one page (a report: wording varies, so only known pairs).
CONTRADICTIONS = [
    ("not re-run yet", r"\bnot re-run (this result |it |these )?yet\b",
     "re-run in part or in full", r"\b\d[\d,]* of \d[\d,]* boundaries\b|\bRe-run by Ignition's verifier\b"),
]


def contradictions(pages: dict) -> list[dict]:
    out = []
    for route, page in sorted(pages.items()):
        t = " ".join(b["text"] for b in page.get("blocks", []) if b["region"] in ("main", "page"))
        for a, ra, b, rb in CONTRADICTIONS:
            ma, mb = re.search(ra, t), re.search(rb, t)
            if ma and mb:
                out.append({"route": route, "says": [f"{a}: \"{ma.group(0)}\"", f"{b}: \"{mb.group(0)}\""]})
    return out


# --------------------------------------------------------------------------------------------- the parity
def structure_key(s: str) -> str:
    return re.sub(r"\d[\d.,]*", "#", s)


def state_of(v: dict) -> str:
    """accepted, record, infeasible or rejected: the states an import and a pull request are compared in."""
    if v.get("status") != "accepted":
        return str(v.get("status"))
    tol = (v.get("board_spec") or {}).get("tolerance", 0.01)
    if not (v.get("score") or 0) > 0 or (v.get("feasibility") or 0) > tol:
        return "infeasible"
    return "record" if v.get("record") else "accepted"


def parity_pairs(site: Path) -> dict[str, tuple[str, str]]:
    """Per track and state, the first import (hf-) and the first pull-request submission the build publishes."""
    found: dict[str, dict[str, str]] = defaultdict(dict)
    for f in sorted((site / "api" / "submissions").glob("*.json")):
        v = json.loads(f.read_text())
        src = v.get("source") if v.get("source") in ("hf", "github") else None
        k = f"{v['board']} | {state_of(v)}"
        if src and src not in found[k]:
            found[k][src] = f"/s/{v['id']}/"
    return {k: (x["hf"], x["github"]) for k, x in sorted(found.items()) if "hf" in x and "github" in x}


# The sections that show each kind of data a submission can carry, under the names the site uses or has used.
SHOWS = {"results": ("Constraint activity", "All verified metrics", "Per-boundary results", "Constraints", "Results"),
         "trace": ("Experiment trace", "How it was found", "Trace"),
         "code": ("Strategy code", "Code"),
         "receipt": ("Verification receipt", "Receipt")}


def data_kinds(v: dict) -> dict[str, bool]:
    """Which data the record holds: verdict or completed re-run results, a trace, code, a receipt or a re-run's
    signed output."""
    names = [f["name"] for f in (v.get("repo") or {}).get("files", [])]
    rr = v.get("rerun") or {}
    reran = bool(rr.get("total")) and rr.get("done") == rr.get("total")
    return {"results": bool(v.get("results")) or reran, "trace": "trace.tsv" in names,
            "code": any(n.startswith("code/") for n in names),
            "receipt": bool((v.get("receipt") or {}).get("payload_sha256")) or bool(rr.get("files"))}


def shown(kind: str, sections: list[dict]) -> dict | None:
    """The section that shows a kind of data. Results: any table, whatever its heading, so a renamed section
    still counts; the others by their heading and what they hold."""
    for s in sections:
        if kind == "results" and s["table"]:
            return s
        if kind != "results" and s["heading"].startswith(SHOWS[kind]):
            if kind == "trace" and not s["chart"]:
                continue
            if kind == "receipt" and not s["dl"]:
                continue
            return s
    return None


def parity(pages: dict, site: Path) -> list[dict]:
    """Each submission page alone: for every kind of data its record holds, the section that shows it is there,
    whatever the source. For data a record lacks, imports and pull requests show the same empty state."""
    found: dict[str, dict] = {}
    absent: dict[str, dict[str, dict[str, list]]] = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    for route, page in sorted(pages.items()):
        m = re.match(r"^/s/([^/]+)/$", route)
        f = site / "api" / "submissions" / f"{m.group(1)}.json" if m else None
        if not f or not f.exists() or "structure" not in page:
            continue
        v = json.loads(f.read_text())
        source = "import" if v.get("source") == "hf" else "pull request" if v.get("source") == "github" else None
        if not source:
            continue
        secs = page["structure"].get("sections", [])
        for kind, has in data_kinds(v).items():
            if has and not shown(kind, secs):
                key = f"{kind} | held in the record, not shown | {source}"
                e = found.setdefault(key, {"key": key, "kind": kind, "only_in": source, "routes": [],
                                           "item": f"the record holds {kind}, the page has no section showing it"})
                e["routes"].append(route)
            elif not has:
                s = next((x for x in secs if x["heading"].startswith(SHOWS[kind])), None)
                state = norm(f"{s['heading']}: {s['text']}")[:160] if s else "no section"
                absent[kind][source][state].append(route)
    for kind, by in absent.items():
        if len(by) < 2:
            continue
        for source, states in by.items():
            other = by["pull request" if source == "import" else "import"]
            for state, rs in states.items():
                if state not in other:
                    key = f"{kind} | absent | {source} shows: {state}"
                    found[key] = {"key": key, "kind": kind, "only_in": source, "routes": rs,
                                  "item": f"no {kind}: the {source} shows \"{state}\"; the other source "
                                          f"shows {', '.join(sorted(other)) or 'nothing'}"}
    return sorted(found.values(), key=lambda e: e["key"])


# ------------------------------------------------------------------------------------------ the whole run
def run(site: Path, rs: list[str] | None = None, workers: int | None = None, clock: float | None = None) -> dict:
    t0 = time.time()
    rs = rs or routes(site)
    pairs = parity_pairs(site)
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
        "parity": parity(pages, site),
        "contradictions": contradictions(pages),
        "pairs": pairs,
        "seconds": {"browser": round(t1 - t0, 1), "checks": round(time.time() - t1, 1)},
    }
    rep["pages"] = pages
    return rep


# ------------------------------------------------------------------------------------------- the baseline
LISTS = ("layout", "duplicates", "parity")
REQUIRED = LISTS + ("footer_words", "style_counts")


def copy_key(f: dict) -> str:
    return f"{template(f['route'])} | {f['rule']} | {f['layer']} | {f['sentence']}"


def baseline_of(rep: dict) -> dict:
    """What tests/clarity/baseline.json holds: the gated findings, keyed by check, page type and a description in
    the page's own words (the element, the sentence), so they compare equal across builds and machines; and for
    each style attribute pattern the most instances on one route."""
    return {
        "layout": sorted({r["key"] for r in rep["layout"] if r["gate"]}),
        "style_counts": {r["key"]: r["count"] for r in rep["layout"] if r["kind"] == "inline-style"},
        "duplicates": sorted({d["key"] for d in rep["duplicates"] if d["gate"]}),
        "parity": sorted({p["key"] for p in rep["parity"]}),
        "footer_words": rep["footer"]["words"],
    }


def explained(e: dict) -> bool:
    """A reason a reviewer can check: five words or more, not "ok"."""
    return len(re.findall(r"[A-Za-z]{2,}", str(e.get("why", "")))) >= 5


def compare(now: dict, base: dict, reviewed: dict | None = None) -> tuple[dict, dict, list[str]]:
    """(new, fixed, problems). New fails; fixed is a warning (a drop always passes). A reviewed entry without a
    reason, or a baseline that lacks a key (which would switch its gate off), is a problem and fails."""
    reviewed = reviewed or {}
    new, fixed = {}, {}
    for k in LISTS:
        ok = set(base.get(k, [])) | {e["key"] for e in reviewed.get(k, []) if explained(e)}
        new[k] = sorted(set(now.get(k, [])) - ok)
        fixed[k] = sorted(set(base.get(k, [])) - set(now.get(k, [])))
    counts, known = now.get("style_counts", {}), base.get("style_counts", {})
    raised = {k: e["count"] for k, e in (reviewed.get("style_counts") or {}).items() if explained(e)}
    new["style_counts"] = sorted(f"{k}: {known[k]} -> {n} on one route" for k, n in counts.items()
                                 if k in known and n > max(known[k], raised.get(k, 0)))
    n, b = now.get("footer_words", 0), base.get("footer_words")
    new["footer_words"] = [f"{b} -> {n}"] if b is not None and n > b else []
    fixed["footer_words"] = [n] if b is not None and n < b else []
    problems = [f"baseline.json has no {k}, which would switch its gate off" for k in REQUIRED if k not in base]
    problems += [f"{k}: {e['key']}: a reason of five words or more is needed" for k in LISTS
                 for e in reviewed.get(k, []) if not explained(e)]
    problems += [f"style_counts: {k}: a reason of five words or more is needed"
                 for k, e in sorted((reviewed.get("style_counts") or {}).items()) if not explained(e)]
    return new, fixed, problems


def ratchet(now: dict, base: dict) -> dict:
    """The baseline shrunk to what is still there; nothing is added."""
    out = {k: sorted(set(base.get(k, [])) & set(now.get(k, []))) for k in LISTS}
    out["style_counts"] = {k: min(n, now["style_counts"][k]) for k, n in base.get("style_counts", {}).items()
                           if k in now.get("style_counts", {})}
    out["footer_words"] = min(base.get("footer_words", now["footer_words"]), now["footer_words"])
    return out


def describe(rep: dict) -> dict[str, dict]:
    """Every gated key with what a reviewer needs: the check, the page type, the element or sentence as the page
    shows it, and one route where it is."""
    out = {}
    for r in rep["layout"]:
        if r["gate"]:
            out[r["key"]] = {"check": r["kind"], "page_type": r["page_type"], "what": f"{r['el']}: {r['detail']}",
                             "example": r["routes"][0]}
    for d in rep["duplicates"]:
        if d["gate"]:
            out[d["key"]] = {"check": "repeated sentence", "page_type": d["page_type"], "example": d["routes"][0],
                             "what": f"\"{d['sentence']}\" (also on {', '.join(d['also_on'])})"}
    for p in rep["parity"]:
        out[p["key"]] = {"check": "parity", "page_type": "/s/*/", "what": p["item"],
                         "example": ", ".join(p["routes"][:2])}
    return out


def table(rows: list[dict], limit: int | None = None) -> str:
    """Rows grouped by check and page type, as Markdown: a count per group, then the entries."""
    groups = defaultdict(list)
    for r in rows:
        groups[(r["check"], r["page_type"])].append(r)
    lines = ["| Check | Page type | Entries |", "|---|---|---:|"]
    lines += [f"| {c} | {t} | {len(v)} |" for (c, t), v in sorted(groups.items())]
    lines += ["", "| Check | Page type | Element or sentence | Example |", "|---|---|---|---|"]
    for (c, t), v in sorted(groups.items()):
        for r in v[:limit]:
            lines.append(f"| {c} | {t} | {r['what'].replace('|', '/')} | {r['example']} |")
        if limit and len(v) > limit:
            lines.append(f"| {c} | {t} | … {len(v) - limit} more | |")
    return "\n".join(lines)


class Files:
    """tests/clarity: baseline.json and budget.json (they only shrink) and reviewed.json (additions, each with the
    reason a reviewer accepted it)."""

    def __init__(self, d: Path):
        self.dir = Path(d)
        load = lambda n: json.loads((self.dir / n).read_text()) if (self.dir / n).exists() else {}  # noqa: E731
        self.baseline, self.budget, self.reviewed = load("baseline.json"), load("budget.json"), load("reviewed.json")

    def update(self, mode: str, rep: dict) -> str:
        """record (start the files), ratchet (shrink) or propose (write each new entry into reviewed.json with an
        empty reason). Returns a Markdown table of what was proposed."""
        now, words_now = rep["now"], gated_words(rep["words"])
        proposed = ""
        if mode == "record":
            self.baseline, self.budget = now, words_now
        elif mode == "ratchet":
            self.baseline = ratchet(now, self.baseline)
            self.budget = {k: min(v, words_now[k]) for k, v in self.budget.items() if k in words_now}
            keep = {"budget": words_now, "style_counts": now.get("style_counts", {})}
            self.reviewed = {k: [e for e in v if e["key"] in set(now.get(k, []))] if k in LISTS else
                             {b: e for b, e in v.items() if b in keep.get(k, {})} for k, v in self.reviewed.items()}
        elif mode == "propose":
            new, _, _ = compare(now, self.baseline, self.reviewed)
            info = describe(rep)
            rows = []
            for k in LISTS:
                for key in new[k]:
                    self.reviewed.setdefault(k, []).append({"key": key, "why": "", **info.get(key, {})})
                    rows.append(info.get(key, {"check": k, "page_type": "", "what": key, "example": ""}))
            for line in new["style_counts"]:
                key = line.rsplit(": ", 1)[0]
                n = now["style_counts"][key]
                self.reviewed.setdefault("style_counts", {})[key] = {"count": n, "why": ""}
                rows.append({"check": "style count", "page_type": key.split(" | ")[1], "what": line, "example": ""})
            over, _ = budget_check(rep["words"], self.budget, self.reviewed.get("budget", {}))
            for line in over:
                key = line.split(": ", 1)[0]
                if key in rep["words"]:
                    n, route = rep["words"][key]["words"], rep["words"][key]["route"]
                    self.reviewed.setdefault("budget", {})[key] = {"words": n, "why": "", "example": route}
                    rows.append({"check": "word budget", "page_type": key.split(" § ")[0], "what": line,
                                 "example": route})
            proposed = table(rows)
        else:
            raise SystemExit(f"CLARITY_BASELINE={mode}: use ratchet, propose or record")
        self.dir.mkdir(parents=True, exist_ok=True)
        for name, v in (("baseline.json", self.baseline), ("budget.json", self.budget),
                        ("reviewed.json", self.reviewed)):
            if v or (self.dir / name).exists():
                (self.dir / name).write_text(json.dumps(v, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
        return proposed


def additions(base: Files | None, head: Files) -> list[str]:
    """What head's reviewed.json adds to base's (all of it, with no base): the entries a reviewer is asked to
    accept."""
    out, accepted = [], base.reviewed if base else {}
    for k in LISTS:
        old = {e["key"] for e in accepted.get(k, [])}
        out += [f"{k}: {e['key']} (why: {e.get('why') or 'none given'})" for e in head.reviewed.get(k, [])
                if e["key"] not in old]
    for k, e in sorted((head.reviewed.get("style_counts") or {}).items()):
        if (accepted.get("style_counts") or {}).get(k) != e:
            out.append(f"style_counts: {k}: {e.get('count')} on one route (why: {e.get('why') or 'none given'})")
    for k, e in sorted((head.reviewed.get("budget") or {}).items()):
        if (accepted.get("budget") or {}).get(k) != e:
            out.append(f"budget: {k}: {e.get('words')} words (why: {e.get('why') or 'none given'})")
    return out


def loosened(base: Files, head: Files, counts: dict) -> list[str]:
    """What the pull request's own baseline.json and budget.json would loosen once merged: each keeps every key and
    may only shrink. An addition goes into reviewed.json with its reason. counts: the build's word counts, so a
    budget dropped for a route that is still built is caught."""
    out = [f"tests/clarity/baseline.json has no {k}, which would switch its gate off after the merge"
           for k in REQUIRED if k not in head.baseline]
    for k in LISTS:
        out += [f"baseline.json adds {k}: {x}; list it in tests/clarity/reviewed.json with the reason"
                for x in sorted(set(head.baseline.get(k, [])) - set(base.baseline.get(k, [])))]
    reviewed = {e["key"] for e in head.reviewed.get("layout", [])}
    known = base.baseline.get("style_counts", {})
    out += [f"baseline.json raises style_counts: {k}: {known.get(k)} -> {n}"
            for k, n in sorted(head.baseline.get("style_counts", {}).items())
            if (k in known and n > known[k]) or (k not in known and k not in reviewed)]
    n, b = head.baseline.get("footer_words"), base.baseline.get("footer_words")
    if None not in (n, b) and n > b:
        out.append(f"baseline.json raises footer_words: {b} -> {n}")
    for k in sorted(set(base.budget) | set(head.budget)):
        old, new = base.budget.get(k), head.budget.get(k)
        fallback = base.budget.get(template(k[:-len(WHOLE)]) + NEW_ROUTE) if k.endswith(WHOLE) else None
        if new is None:
            if k in counts:
                out.append(f"budget.json drops {k} ({old} words) while the route is still built")
        elif old is not None and new > old:
            out.append(f"budget.json raises {k}: {old} -> {new} words")
        elif old is None and (fallback is None or new > fallback):
            out.append(f"budget.json adds {k}: {new} words; list it in tests/clarity/reviewed.json with the reason")
    return out


def annotation(level: str, path: str, title: str, text: str) -> str:
    """A GitHub Actions annotation, shown on the pull request's checks and its changed files."""
    esc = text.replace("%", "%25").replace("\r", "").replace("\n", "%0A")
    return f"::{level} file={path},title={title}::{esc}"


def grouped(level: str, path: str, title: str, items: list[tuple[str, str]], most: int = 10) -> list[str]:
    """One annotation per group, at most ten: GitHub shows ten of each level per step. The step summary has all."""
    groups: dict[str, list[str]] = defaultdict(list)
    for g, x in items:
        groups[g].append(x)
    names = sorted(groups, key=lambda g: (-len(groups[g]), g))
    keep, rest = (names, []) if len(names) <= most else (names[:most - 1], names[most - 1:])
    out = []
    for g in keep:
        v = groups[g]
        more = [f"... and {len(v) - 8} more in the step summary"] if len(v) > 8 else []
        out.append(annotation(level, path, title, "\n".join([f"{g}: {len(v)}"] + v[:8] + more)))
    if rest:
        n = sum(len(groups[g]) for g in rest)
        out.append(annotation(level, path, title, f"{n} more in {len(rest)} groups: " + ", ".join(rest)))
    return out


def site_clock(site: Path) -> float | None:
    """The clock the build's records were made for, which the fixture writes beside a build it hands to CI."""
    f = Path(site) / ".clarity.json"
    return json.loads(f.read_text()).get("clock") if f.exists() else None


def judge(site: Path, files: Path, head: Path, summary: str = "") -> int:
    """CI: judge a pull request's build with this checker (the base branch's, when it has one) and the base
    branch's baseline and budgets. The head's reviewed.json may add entries, each with a reason; every one is
    listed as an annotation on the pull request. When the base branch has no checker, files and head are the
    same directory and every reviewed entry is listed. Returns the exit status."""
    rep = run(site, clock=site_clock(site))
    rep["now"] = baseline_of(rep)
    b, h = Files(files), Files(head)
    rv = {k: b.reviewed.get(k, []) + [e for e in h.reviewed.get(k, [])
                                      if e["key"] not in {x["key"] for x in b.reviewed.get(k, [])}] for k in LISTS}
    for k in ("budget", "style_counts"):
        rv[k] = {**b.reviewed.get(k, {}), **h.reviewed.get(k, {})}
    new, _, problems = compare(rep["now"], b.baseline, rv)
    over, _ = budget_check(rep["words"], b.budget, rv["budget"])
    info = describe(rep)
    failing = []
    for k in LISTS:
        for key in new[k]:
            d = info.get(key, {"check": k, "page_type": "", "what": key, "example": ""})
            failing.append((f"new {d['check']} on {d['page_type']}", f"{d['what']} ({d['example']})"))
    failing += [("more style attributes", x) for x in new["style_counts"]]
    failing += [("the footer grew", f"{x} words") for x in new["footer_words"]]
    failing += [("word budget", x) for x in over]
    failing += [("baseline files", x) for x in problems + loosened(b, h, rep["words"])]
    # The same directory twice: the base branch has no checker, so nothing in reviewed.json was accepted there.
    first = Path(files).resolve() == Path(head).resolve()
    added = [(x.split(" (why: ")[0].split(" | ")[0], x) for x in additions(None if first else b, h)]
    print("\n".join(grouped("error", "tests/clarity/baseline.json", "Clarity gate", failing)
                    + grouped("warning", "tests/clarity/reviewed.json", "Accepted in review, check the reason", added)))
    failing, added = [f"{g}: {x}" for g, x in failing], [x for _, x in added]
    md = ["## Clarity, judged by " + ("this pull request's checker: the base branch has none" if first else
                                      "the base branch's checker"), "",
          f"{len(failing)} failing, {len(added)} added in reviewed.json for review.", ""]
    md += [f"- fails: {x}" for x in failing] + [f"- added: {x}" for x in added]
    if summary:
        with open(summary, "a") as f:
            f.write("\n".join(md) + "\n\n" + report_markdown(rep, new))
    return 1 if failing else 0


def report_markdown(rep: dict, new: dict | None = None) -> str:
    """The report for a person: what gates and how it stands, then every report-only finding by kind."""
    now = rep.get("now") or baseline_of(rep)
    lines = ["## Clarity", "", f"{len(rep['routes'])} routes, {rep['seconds']['browser']} s in Chrome.", "",
             "| Gate | Entries now | New |", "|---|---:|---:|"]
    for k in LISTS + ("style_counts", "footer_words"):
        v = now.get(k)
        lines.append(f"| {k} | {v if isinstance(v, int) else len(v or [])} | {len((new or {}).get(k, []))} |")
    lines += ["", "### Report only (never fails CI)", "", "| Finding | Count |", "|---|---:|"]
    copy = Counter(f["rule"] for f in rep["copy"] if f["layer"] == "rendered")
    lines += [f"| copy: {r} | {n} |" for r, n in copy.most_common()]
    lay = Counter(r["kind"] for r in rep["layout"] if not r["gate"])
    lines += [f"| layout: {k} (patterns) | {n} |" for k, n in lay.most_common()]
    lines.append(f"| sentences said twice on one route | {sum(1 for d in rep['duplicates'] if not d['gate'])} |")
    lines.append(f"| pages that state two things that cannot both be true | {len(rep.get('contradictions', []))} |")
    for c in rep.get("contradictions", [])[:10]:
        lines.append(f"| - {c['route']}: {' / '.join(c['says'])} | |")
    lines += ["", "### Copy, rendered pages (a sample per rule)", ""]
    seen = defaultdict(int)
    for f in rep["copy"]:
        if f["layer"] == "rendered" and seen[f["rule"]] < 5:
            seen[f["rule"]] += 1
            lines.append(f"- {f['rule']}, {f['route']}: \"{f['sentence'][:200]}\"")
    return "\n".join(lines) + "\n"


def precision_sample(rep: dict, per_rule: int = 10, seed: int = 20261129) -> list[dict]:
    """Random distinct flagged sentences per copy rule, for a person to judge."""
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


TELLS = {"explains-ui", "product-subject", "qualifier", "not-x-but-y", "ai-vocabulary", "filler", "easy-words",
         "em-dash", "exclamation"}


def heldout_scores(path: Path) -> dict:
    """Precision and recall of the sentence rules on the held-out sentences (tests/clarity/heldout.json: site
    text sampled by tests/clarity/heldout_sample.py and labelled once)."""
    items = json.loads(Path(path).read_text())["sentences"]
    hit = [bool({x[0] for x in lint_sentence(i["text"])} & TELLS) for i in items]
    tells = [i for i in items if i["label"] == "tell"]
    tp = [i["text"] for i, h in zip(items, hit) if h and i["label"] == "tell"]
    fp = [i["text"] for i, h in zip(items, hit) if h and i["label"] != "tell"]
    return {"precision": len(tp) / max(1, len(tp) + len(fp)), "recall": len(tp) / max(1, len(tells)),
            "caught": len(tp), "tells": len(tells), "false": fp, "honest": len(items) - len(tells),
            "missed": [i["text"] for i, h in zip(items, hit) if not h and i["label"] == "tell"]}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--site", help="a static build (scripts/build_static.py --out)")
    ap.add_argument("--routes", default="", help="comma-separated routes; default: every page of the build")
    ap.add_argument("--sample", type=int, default=0, help="at most this many pages of each data type (/s/, ...)")
    ap.add_argument("--workers", type=int, default=0, help="default: from the cores and the free memory")
    ap.add_argument("--json", default="", help="write the full report here")
    ap.add_argument("--judge", metavar="SITE", help="CI: judge this build against --files, listing --head additions")
    ap.add_argument("--files", default=str(ROOT / "tests" / "clarity"), help="with --judge: the base branch's files")
    ap.add_argument("--head", default="tests/clarity", help="with --judge: the pull request's files")
    ap.add_argument("--summary", default="", help="with --judge: append the report here (GITHUB_STEP_SUMMARY)")
    a = ap.parse_args()
    if a.judge:
        raise SystemExit(judge(Path(a.judge), Path(a.files), Path(a.head), a.summary))
    if not a.site:
        ap.error("--site or --judge is required")
    site = Path(a.site)
    rs = [r if r.endswith("/") else r + "/" for r in a.routes.split(",") if r] or routes(site)
    if a.sample:
        rs = sample(rs, a.sample)
    rep = run(site, rs, a.workers or None)
    if a.json:
        Path(a.json).write_text(json.dumps(rep, indent=1, ensure_ascii=False))
    print(report_markdown(rep))


if __name__ == "__main__":
    main()
