// Measures one rendered page for scripts/clarity.py. Evaluated in the page with Runtime.evaluate; returns plain
// JSON. Text is read once (1280 px, light); layout is read at every width and theme.
(opts) => {
  const {scale, tol, text: wantText} = opts;
  const JOINED = ".join,.seg,.tabs,[role=group],[role=tablist]";
  const vw = document.documentElement.clientWidth, vh = innerHeight;
  const SKIP = "script,style,noscript,template,svg *,canvas *,math *,dialog:not([open]),dialog:not([open]) *";
  const style = new Map();
  const cs = el => { let s = style.get(el); if (!s) { s = getComputedStyle(el); style.set(el, s); } return s; };
  const shown = el => el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true});
  const srOnly = el => { const s = cs(el); return s.position === "absolute" && (s.clip === "rect(0px, 0px, 0px, 0px)" || s.clipPath === "inset(50%)") || el.closest(".sr-only"); };
  const name = el => {
    const parts = [];
    for (let e = el; e && e.nodeType === 1 && parts.length < 4; e = e.parentElement) {
      let s = e.tagName.toLowerCase();
      if (e.id && e.id !== "app") { parts.unshift(s + "#" + e.id); break; }
      const cl = [...e.classList].filter(c => !/^(on|open|active|done)$/.test(c)).slice(0, 2);
      if (cl.length) s += "." + cl.join(".");
      parts.unshift(s);
      if (e.matches("main,header,footer,dialog,body")) break;
    }
    return parts.join(" > ");
  };
  const region = el => { const r = el.closest("header,footer,main,dialog"); return r ? r.tagName.toLowerCase() : "other"; };
  const px = v => parseFloat(v) || 0;
  const r1 = v => Math.round(v * 2) / 2;
  const transparent = c => !c || c === "transparent" || /rgba\([^)]*,\s*0\)$/.test(c);
  // A box the eye sees as a box: a background, a shadow, or borders on three or more sides. A single rule
  // between rows is a separator, not a box.
  const boxy = el => {
    if (/^(IMG|SVG|CANVAS|VIDEO|INPUT|BUTTON|SELECT|TEXTAREA|IFRAME)$/i.test(el.tagName)) return true;
    const s = cs(el);
    if (!transparent(s.backgroundColor) || s.boxShadow !== "none") return true;
    return ["Top", "Right", "Bottom", "Left"].filter(k => px(s["border" + k + "Width"]) > 0 && s["border" + k + "Style"] !== "none").length >= 3;
  };
  const flowing = el => { const p = cs(el).position; return p === "static" || p === "relative" || p === "sticky"; };
  const inline = el => cs(el).display === "inline" || cs(el).display === "contents";
  const clipsX = el => cs(el).overflowX !== "visible";
  const clipsY = el => cs(el).overflowY !== "visible";
  const all = [...document.body.querySelectorAll("*")].filter(el => !el.matches(SKIP) && !el.closest("dialog:not([open])"));
  const vis = all.filter(el => shown(el) && !srOnly(el));
  const rect = new Map(vis.map(el => [el, el.getBoundingClientRect()]));
  const R = el => rect.get(el) || el.getBoundingClientRect();
  const faults = [];
  const add = (kind, el, detail, extra = {}) => faults.push({kind, el: name(el), region: region(el), detail, ...extra});

  // The page scrolls sideways.
  const docW = document.documentElement.scrollWidth;
  const inScroller = el => { for (let e = el.parentElement; e && e !== document.body; e = e.parentElement) if (clipsX(e)) return true; return false; };
  if (docW > vw + 1) {
    const wide = vis.filter(el => R(el).right > vw + 1 && flowing(el) && !inScroller(el));
    const top = wide.filter(el => !wide.includes(el.parentElement));
    for (const el of top.slice(0, 8)) add("page-overflow", el, `page is ${docW - vw} px wider than the ${vw} px viewport; this element ends at ${r1(R(el).right)} px`);
  }

  // Elements outside their parent's box. Reported once per subtree.
  const out = new Set();
  for (const el of vis) {
    if (!flowing(el) || el.closest("svg") || el.tagName === "BODY" || el.tagName === "HTML") continue;
    let p = el.parentElement; while (p && cs(p).display === "contents") p = p.parentElement;
    if (!p || !rect.has(p) || p === document.body) continue;
    const a = R(el), b = R(p);
    if (a.width === 0 || a.height === 0) continue;
    const d = [];
    if (!clipsX(p)) { if (a.left < b.left - 1) d.push(`${r1(b.left - a.left)} px past the left edge`); if (a.right > b.right + 1) d.push(`${r1(a.right - b.right)} px past the right edge`); }
    if (!clipsY(p) && !inline(el) && cs(el).float === "none") { if (a.top < b.top - 1) d.push(`${r1(b.top - a.top)} px above the top`); if (a.bottom > b.bottom + 1) d.push(`${r1(a.bottom - b.bottom)} px below the bottom`); }
    if (!d.length) continue;
    let q = p, seen = false; for (; q; q = q.parentElement) if (out.has(q)) { seen = true; break; }
    out.add(el);
    if (!seen) add("outside-parent", el, `${d.join(", ")} of ${name(p)}`, {parent: name(p)});
  }

  // Text clipped by its box (overflow hidden or an ellipsis), and chart labels cut off by their chart.
  for (const el of vis) {
    if (el.closest("svg")) continue;
    const s = cs(el);
    const txt = (el.textContent || "").trim();
    if (!txt) continue;
    const hx = (s.overflowX === "hidden" || s.overflowX === "clip") && el.scrollWidth > el.clientWidth + 1;
    const hy = (s.overflowY === "hidden" || s.overflowY === "clip") && el.scrollHeight > el.clientHeight + 1;
    if (hx || hy) add("clipped-text", el, `${hx ? `${el.scrollWidth - el.clientWidth} px of text cut off at the side` : ""}${hx && hy ? ", " : ""}${hy ? `${el.scrollHeight - el.clientHeight} px cut off at the bottom` : ""}${s.textOverflow === "ellipsis" ? " (ellipsis)" : ""}`, {text: txt.slice(0, 80)});
  }
  for (const svg of document.querySelectorAll("main svg, footer svg")) {
    if (!shown(svg) || svg.parentElement.closest("svg") || cs(svg).overflow === "visible") continue;
    const b = svg.getBoundingClientRect();
    for (const t of svg.querySelectorAll("text")) {
      const a = t.getBoundingClientRect(); if (!a.width) continue;
      if (a.left < b.left - 1 || a.right > b.right + 1 || a.top < b.top - 1 || a.bottom > b.bottom + 1)
        add("clipped-text", svg, `chart label "${t.textContent.trim().slice(0, 40)}" runs ${r1(Math.max(b.left - a.left, a.right - b.right, b.top - a.top, a.bottom - b.bottom))} px outside the chart`, {text: t.textContent.trim().slice(0, 80)});
    }
  }

  // Siblings: touching boxes, gaps off the spacing scale, left edges that nearly line up.
  const onScale = g => scale.some(s => Math.abs(g - s) <= tol);
  const leftEdge = el => { const a = R(el), s = cs(el); return boxy(el) || px(s.borderLeftWidth) > 0 ? a.left : a.left + px(s.borderLeftWidth) + px(s.paddingLeft); };
  for (const c of vis) {
    if (c.closest("svg") || /^(TABLE|THEAD|TBODY|TFOOT|TR|SELECT|P|SPAN|A|B|I|EM|STRONG|CODE|LABEL|H[1-6])$/.test(c.tagName) || inline(c)) continue;
    const kids = [...c.children].filter(k => rect.has(k) && flowing(k) && !inline(k) && cs(k).float === "none" && R(k).height > 0 && R(k).width > 0);
    if (kids.length < 2) continue;
    const column = [];
    for (let i = 1; i < kids.length; i++) {
      const A = kids[i - 1], B = kids[i], a = R(A), b = R(B);
      const overlapX = Math.min(a.right, b.right) - Math.max(a.left, b.left), overlapY = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
      let gap = null, axis = "";
      if (b.top >= a.bottom - 0.5 && overlapX > 0) { gap = b.top - a.bottom; axis = "vertical"; }
      else if (b.left >= a.right - 0.5 && overlapY > 0) { gap = b.left - a.right; axis = "horizontal"; }
      if (gap === null) continue;
      gap = r1(gap);
      if (axis === "vertical") column.push(A, B);
      // Joined controls (a command and its copy button) and the segments of one bar touch on purpose.
      const joined = c.matches(JOINED) || (!A.textContent.trim() && !B.textContent.trim() && !A.children.length && !B.children.length);
      if (gap <= 0.5 && (boxy(A) || boxy(B)) && !joined) add("touching", B, `touches ${name(A)} (${axis} gap 0)`, {prev: name(A)});
      else if (gap > 0.5 && gap < 120 && !onScale(gap)) add("off-scale-gap", B, `${axis} gap of ${gap} px after ${name(A)}`, {prev: name(A), gap});
    }
    // Each element of a column against the column's most common left edge, so one stray element is one fault.
    const col = [...new Set(column)];
    if (col.length >= 2) {
      const edges = col.map(e => r1(leftEdge(e))), freq = {};
      for (const x of edges) freq[x] = (freq[x] || 0) + 1;
      const mode = +Object.keys(freq).sort((p, q) => freq[q] - freq[p] || edges.indexOf(+p) - edges.indexOf(+q))[0];
      col.forEach((e, i) => { const d = r1(Math.abs(edges[i] - mode)); if (d >= 1 && d <= 7) add("near-miss-edge", e, `left edge ${d} px off the column's edge at ${mode} px`, {delta: d}); });
    }
  }

  // Targets under 24 by 24 px (WCAG 2.2, 2.5.8), with its inline and spacing exceptions.
  const tsel = "a[href],button,input:not([type=hidden]),select,textarea,summary,[role=button],[role=link],[role=tab],[tabindex]:not([tabindex='-1'])";
  const targets = vis.filter(el => el.matches(tsel) && !el.closest("svg"));
  const box = el => { const rs = [...el.getClientRects()]; if (!rs.length) return R(el); const l = Math.min(...rs.map(r => r.left)), t = Math.min(...rs.map(r => r.top)); return {left: l, top: t, right: Math.max(...rs.map(r => r.right)), bottom: Math.max(...rs.map(r => r.bottom)), width: Math.max(...rs.map(r => r.right)) - l, height: Math.max(...rs.map(r => r.bottom)) - t}; };
  const tb = targets.map(el => ({el, b: box(el)}));
  const small = tb.filter(({b}) => b.width < 24 || b.height < 24);
  const dist = (x, y, b) => Math.hypot(Math.max(b.left - x, 0, x - b.right), Math.max(b.top - y, 0, y - b.bottom));
  for (const {el, b} of small) {
    if (inline(el)) { const blk = el.parentElement.closest("p,li,dd,td,figcaption,div"); if (blk && (blk.textContent || "").trim().length > (el.textContent || "").trim().length + 12) continue; }
    const x = (b.left + b.right) / 2, y = (b.top + b.bottom) / 2;
    const near = tb.find(o => o.el !== el && !o.el.contains(el) && !el.contains(o.el) && (dist(x, y, o.b) < 12 || (small.includes(o) && Math.hypot(x - (o.b.left + o.b.right) / 2, y - (o.b.top + o.b.bottom) / 2) < 24)));
    if (near) add("small-target", el, `${r1(b.width)} x ${r1(b.height)} px, within 12 px of ${name(near.el)}`, {text: (el.textContent || el.getAttribute("aria-label") || "").trim().slice(0, 40)});
  }

  // Inline style attributes, in the markup and set by the page's script.
  const styled = [...document.querySelectorAll("[style]")].filter(el => !el.closest("svg") || el.tagName.toLowerCase() === "svg");
  const styles = {};
  for (const el of styled) { const k = `${name(el)} {${el.getAttribute("style").replace(/:[^;]+/g, "").replace(/\s+/g, "")}}`; styles[k] = (styles[k] || 0) + 1; }

  // Above the fold: boxes, pills and headings competing for attention.
  const app = document.getElementById("app") || document.body;
  const fold = el => R(el).top < vh && R(el).bottom > 0;
  const inApp = vis.filter(el => app.contains(el) && fold(el));
  const fold_counts = {
    boxes: inApp.filter(el => boxy(el) && !/^(IMG|SVG|CANVAS|INPUT|BUTTON|SELECT|TEXTAREA)$/i.test(el.tagName) && !el.matches(".pill,.pill *,a,a *,code,kbd,.btn") && R(el).width > 60 && R(el).height > 30).length,
    pills: inApp.filter(el => el.matches(".pill,.chip,.badge")).length,
    headings: inApp.filter(el => /^H[1-6]$/.test(el.tagName)).length,
  };

  const res = {viewport: vw, document: docW, faults, styles, styled: styled.length, fold: fold_counts, errors: window.__clarityErrors || []};
  if (!wantText) return res;

  // Text, block by block, with code shown as a placeholder so sentences stay whole.
  const CODE = "code,pre,kbd,samp,.mono,.hash,.handle,var";
  const blocks = new Map(); const order = [];
  let heading = "";
  const headingOf = new Map();
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
  for (let n = walker.currentNode; n; n = walker.nextNode()) {
    if (n.nodeType === 1) {
      if (n.matches(SKIP)) continue;
      if (/^H[1-6]$/.test(n.tagName) && app.contains(n)) heading = n.textContent.replace(/\s+/g, " ").trim();
      continue;
    }
    const p = n.parentElement;
    if (!p || p.closest(SKIP) || p.closest("[aria-hidden=true]") || !n.textContent.trim()) continue;
    const code = p.closest(CODE);
    let blk = p; while (blk.parentElement && blk !== document.body && (inline(blk) || blk.matches(CODE))) blk = blk.parentElement;
    if (!blocks.has(blk)) { blocks.set(blk, []); order.push(blk); headingOf.set(blk, heading); }
    const parts = blocks.get(blk);
    if (code) { if (parts.at(-1) !== "‹code›") parts.push("‹code›"); }
    else parts.push(n.textContent);
  }
  const DATA = "table,dl,.kpis,.rh-meta,.num,svg,.plegend,.preadout,nav,.crumbs,.bar,.pill,.meta,.hist .hs";
  // What a submitter wrote (a method note, a commit body) is shown as written: counted, not linted.
  const SUBMITTED = ".md,.hb,pre";
  res.blocks = order.map(b => ({
    tag: b.tagName.toLowerCase(), el: name(b), region: region(b), heading: headingOf.get(b),
    text: blocks.get(b).join("").replace(/\s+/g, " ").replace(/\s+([.,;:])/g, "$1").trim(),
    hidden: !shown(b) || !!(b.closest("details:not([open])") && !b.closest("summary")),
    submitted: !!b.closest(SUBMITTED),
    data: !!b.closest(DATA) || /^(TD|TH|DT|DD|BUTTON|SUMMARY|LABEL|OPTION|A)$/.test(b.tagName) || /^H[1-6]$/.test(b.tagName),
    heading_el: /^H[1-6]$/.test(b.tagName),
  })).filter(b => b.text && b.text !== "‹code›");
  // The sections and charts a submission page shows (principle 6).
  const sect = el => { const panel = el.closest(".panel,section,figure,aside > div"); const h = panel && panel.querySelector("h2,h3,h4"); return (h ? h.textContent : headingOf.get(el) || "").replace(/\s+/g, " ").trim(); };
  res.structure = {
    // Headings the submitter wrote (method notes, file names) and the page's own id are data, not the view.
    headings: [...app.querySelectorAll("h1,h2,h3,h4")].filter(h => shown(h) && !h.closest(".md") && !h.matches(".fname"))
      .map(h => h.tagName.toLowerCase() + " " + h.textContent.replace(/\s+/g, " ").replace(/\b(hf|S)-[0-9a-f]{12}\b/g, "‹id›").trim()),
    charts: [...app.querySelectorAll("svg,canvas,figure.pchart")].filter(el => shown(el) && !el.parentElement.closest("svg,figure.pchart") && R(el).width > 80 && R(el).height > 60)
      .map(el => `${el.tagName.toLowerCase()}${el.classList.length ? "." + [...el.classList][0] : ""} in "${sect(el)}"`),
    // A tile that shows 0 or a dash makes no comparison: "frontier moved 0" says nothing about the frontier.
    tiles: [...app.querySelectorAll(".kpis > div")].map(d => { const v = (d.querySelector("b") || {}).textContent || "", l = (d.querySelector("span") || {}).textContent || "";
      return l.trim() + (/^\s*([–-]|0|)\s*$/.test(v) ? " (no value)" : ""); }),
  };
  res.title = document.title;
  res.description = (document.querySelector('meta[name="description"]') || {}).content || "";
  return res;
}
