// Measures one rendered page for scripts/clarity.py. Evaluated with Runtime.evaluate; returns plain JSON.
// Layout checks read only what does not depend on glyph widths, so a machine with other fonts gets the same
// answer: margins, gaps and padding from CSS, block positions, target heights, colours. What does depend on
// them (text cut off by its box, inline content past its parent) is reported, never gated.
(opts) => {
  const {scale, tol, layout, text, contrast} = opts;
  const JOINED = ".join,.seg,.tabs,[role=group],[role=tablist]";
  const SKIP = "script,style,noscript,template,svg *,canvas *,math *,dialog:not([open]),dialog:not([open]) *";
  const vw = document.documentElement.clientWidth, vh = innerHeight;
  const app = document.getElementById("app") || document.body;
  const style = new Map();
  const cs = el => {
    let s = style.get(el);
    if (!s) { s = getComputedStyle(el); style.set(el, s); }
    return s;
  };
  const shown = el => el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true});
  const srOnly = el => !!el.closest(".sr-only") || cs(el).position === "absolute"
    && (cs(el).clip === "rect(0px, 0px, 0px, 0px)" || cs(el).clipPath === "inset(50%)");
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
  // By landmark: the site's chrome is a header, nav or footer outside <main> and any dialog. A <header> inside
  // <main> is page content; so is anything outside <main> and outside those landmarks ("page").
  const region = el => {
    if (el.closest("dialog")) return "dialog";
    if (el.closest("main")) return "main";
    const lm = el.closest("header,footer,nav");
    return lm && !lm.closest("main,article,section") ? lm.tagName.toLowerCase() : "page";
  };
  const px = v => parseFloat(v) || 0;
  const r1 = v => Math.round(v * 2) / 2;
  const transparent = c => !c || c === "transparent" || /rgba\([^)]*,\s*0\)$/.test(c);
  const REPLACED = /^(IMG|SVG|CANVAS|VIDEO|INPUT|BUTTON|SELECT|TEXTAREA|IFRAME)$/i;
  // A box the eye sees as a box: a background, a shadow, or borders on three or more sides.
  const boxy = el => {
    if (REPLACED.test(el.tagName)) return true;
    const s = cs(el);
    if (!transparent(s.backgroundColor) || s.boxShadow !== "none") return true;
    return ["Top", "Right", "Bottom", "Left"]
      .filter(k => px(s["border" + k + "Width"]) > 0 && s["border" + k + "Style"] !== "none").length >= 3;
  };
  const flowing = el => ["static", "relative", "sticky"].includes(cs(el).position);
  const inlineLevel = el => cs(el).display.startsWith("inline") || cs(el).display === "contents";
  const clipsX = el => cs(el).overflowX !== "visible";
  const clipsY = el => cs(el).overflowY !== "visible";
  const heading = el => /^H[1-6]$/.test(el.tagName);
  const ownText = el => [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim());
  const all = [...document.body.querySelectorAll("*")].filter(el => !el.matches(SKIP));
  const vis = all.filter(el => shown(el) && !srOnly(el));
  const rect = new Map(vis.map(el => [el, el.getBoundingClientRect()]));
  const R = el => rect.get(el) || el.getBoundingClientRect();
  const faults = [];
  const add = (kind, el, detail, extra = {}) => faults.push({kind, el: name(el), region: region(el), detail, ...extra});
  const onScale = g => scale.some(s => Math.abs(g - s) <= tol);
  const res = {viewport: vw, faults};

  if (layout) {
    // The page scrolls sideways.
    const docW = document.documentElement.scrollWidth;
    const inScroller = el => {
      for (let e = el.parentElement; e && e !== document.body; e = e.parentElement) if (clipsX(e)) return true;
      return false;
    };
    if (docW > vw + 1) {
      const wide = vis.filter(el => R(el).right > vw + 1 && flowing(el) && !inScroller(el));
      for (const el of wide.filter(el => !wide.includes(el.parentElement)).slice(0, 8)) {
        add("page-overflow", el, `the page is ${docW - vw} px wider than the ${vw} px viewport; `
          + `this ends at ${r1(R(el).right)} px`);
      }
    }

    // Outside the parent's box, once per subtree. Block boxes are sized by CSS; inline content by its glyphs,
    // so inline overflow is reported apart.
    const out = new Set();
    for (const el of vis) {
      if (!flowing(el) || el.closest("svg") || el === document.body || cs(el).float !== "none") continue;
      let p = el.parentElement;
      while (p && cs(p).display === "contents") p = p.parentElement;
      if (!p || !rect.has(p) || p === document.body) continue;
      const a = R(el), b = R(p);
      if (!a.width || !a.height) continue;
      const d = [];
      if (!clipsX(p)) {
        if (a.left < b.left - 1) d.push(`${r1(b.left - a.left)} px past the left edge`);
        if (a.right > b.right + 1) d.push(`${r1(a.right - b.right)} px past the right edge`);
      }
      if (!clipsY(p) && !inlineLevel(el)) {
        if (a.top < b.top - 1) d.push(`${r1(b.top - a.top)} px above the top`);
        if (a.bottom > b.bottom + 1) d.push(`${r1(a.bottom - b.bottom)} px below the bottom`);
      }
      if (!d.length) continue;
      let seen = false;
      for (let q = p; q; q = q.parentElement) if (out.has(q)) { seen = true; break; }
      out.add(el);
      if (!seen) add(inlineLevel(el) ? "outside-parent-inline" : "outside-parent", el, `${d.join(", ")} of ${name(p)}`);
    }

    // Text cut off by its box: depends on glyph widths, so a report.
    for (const el of vis) {
      const s = cs(el), txt = (el.textContent || "").trim();
      if (!txt || el.closest("svg")) continue;
      const hx = (s.overflowX === "hidden" || s.overflowX === "clip") && el.scrollWidth > el.clientWidth + 1;
      const hy = (s.overflowY === "hidden" || s.overflowY === "clip") && el.scrollHeight > el.clientHeight + 1;
      if (hx || hy) add("clipped-text", el, hx ? "text cut off at the side" : "text cut off at the bottom");
    }

    // Gaps between siblings. In block flow the gap is the collapsed margin between two block boxes; in flex and
    // grid it is the gap property plus the margins. Both come from CSS, not from the text inside.
    const addGap = (c, A, B, gap, axis) => {
      gap = r1(gap);
      const joined = c.matches(JOINED) || [A, B].every(x => !x.textContent.trim() && !x.children.length);
      if (gap <= 0.5 && heading(A) && !boxy(A)) {
        add("heading-touching", A, `no space between the heading and ${name(B)}`);
      }
      else if (gap <= 0.5 && (boxy(A) || boxy(B)) && !joined) add("touching", B, `touches ${name(A)} (${axis} gap 0)`);
      else if (gap > 0.5 && gap < 120 && !onScale(gap)) {
        add("off-scale-gap", B, `${axis} gap of ${gap} px after ${name(A)}`, {gap});
      }
    };
    const NOGAP = /^(TABLE|THEAD|TBODY|TFOOT|TR|SELECT|P|H[1-6])$/;
    // An auto margin takes the free space, which the text decides; the typed OM still says "auto".
    const auto = (el, side) => {
      const v = el.computedStyleMap().get("margin-" + side);
      return v instanceof CSSKeywordValue && v.value === "auto";
    };
    for (const c of vis) {
      if (c.closest("svg") || inlineLevel(c) || NOGAP.test(c.tagName)) continue;
      const s = cs(c), d = s.display;
      const kids = [...c.children].filter(k => rect.has(k) && flowing(k) && cs(k).float === "none"
        && R(k).height > 0 && R(k).width > 0);
      if (kids.length < 2) continue;
      if (d.includes("flex")) {
        if (/space-|around|evenly/.test(s.justifyContent)) continue;
        const row = s.flexDirection.startsWith("row"), main = px(row ? s.columnGap : s.rowGap);
        for (let i = 1; i < kids.length; i++) {
          const A = kids[i - 1], B = kids[i], a = cs(A), b = cs(B);
          if (row ? auto(A, "right") || auto(B, "left") : auto(A, "bottom") || auto(B, "top")) continue;
          const m = row ? px(a.marginRight) + px(b.marginLeft) : px(a.marginBottom) + px(b.marginTop);
          addGap(c, A, B, main + m, row ? "horizontal" : "vertical");
        }
        const rg = r1(px(s.rowGap));
        if (row && s.flexWrap !== "nowrap" && rg > 0.5 && !onScale(rg)) {
          add("off-scale-gap", c, `row gap of ${rg} px between wrapped items`, {gap: rg});
        }
      } else if (d.includes("grid")) {
        for (const [g, axis] of [[r1(px(s.rowGap)), "row"], [r1(px(s.columnGap)), "column"]]) {
          if (g > 0.5 && !onScale(g)) add("off-scale-gap", c, `${axis} gap of ${g} px in the grid`, {gap: g});
        }
      } else if (!d.startsWith("table")) {
        const blocks = kids.filter(k => !inlineLevel(k));
        for (let i = 1; i < blocks.length; i++) {
          const A = blocks[i - 1], B = blocks[i];
          if (A.nextElementSibling === B) addGap(c, A, B, R(B).top - R(A).bottom, "vertical");
        }
      }
    }

    // Left edges that nearly line up, across the whole page. Only blocks whose left edge comes from CSS: not
    // after a sibling in a flex row, not in a later grid column, not in a table, not centred.
    const stableX = el => {
      for (let e = el; e && e !== app; e = e.parentElement) {
        const p = e.parentElement;
        if (!p) return false;
        const s = cs(p);
        if (s.display.startsWith("inline") || s.display.startsWith("table") || /^T[DHR]$/.test(e.tagName)) return false;
        const first = [...p.children].find(k => rect.has(k) && flowing(k)) === e;
        if (s.display.includes("flex")) {
          if (s.flexDirection.startsWith("row") && !first) return false;
          if (!s.flexDirection.startsWith("row") && /center|end/.test(s.alignItems)) return false;
        }
        const inset = R(p).left + px(s.borderLeftWidth) + px(s.paddingLeft);
        if (s.display.includes("grid") && R(e).left > inset + 1) return false;
        if (clipsX(p) && p !== app) return false;
      }
      return true;
    };
    const texts = vis.filter(el => app.contains(el) && !inlineLevel(el) && !el.closest("svg,table,pre") && ownText(el)
      && !/center|right|end/.test(cs(el).textAlign) && stableX(el));
    const edgeOf = el => r1(R(el).left + px(cs(el).borderLeftWidth) + px(cs(el).paddingLeft));
    const count = {};
    for (const el of texts) count[edgeOf(el)] = (count[edgeOf(el)] || 0) + 1;
    const edges = Object.keys(count).map(Number);
    for (const el of texts) {
      const e = edgeOf(el);
      const major = edges.filter(x => Math.abs(x - e) >= 1 && Math.abs(x - e) <= 7
        && (count[x] > count[e] || (count[x] === count[e] && x < e)));
      if (!major.length) continue;
      const m = major.sort((a, b) => count[b] - count[a])[0];
      add("near-miss-edge", el, `text starts ${r1(Math.abs(e - m))} px ${e > m ? "right" : "left"} of the edge `
        + `most text on the page shares`);
    }

    // Targets under 24 by 24 px, WCAG 2.2 success criterion 2.5.8 as written: an undersized target passes if a
    // 24 px circle centred on its bounding box intersects no other target and no other undersized target's
    // circle (centres 24 px apart or more), or if it is a link inside a sentence.
    const tsel = "a[href],button,input:not([type=hidden]),select,textarea,summary,[role=button],[role=link],"
      + "[role=tab],[tabindex]:not([tabindex='-1'])";
    const box = el => {
      const rs = [...el.getClientRects()];
      if (!rs.length) return R(el);
      const l = Math.min(...rs.map(r => r.left)), t = Math.min(...rs.map(r => r.top));
      const r = Math.max(...rs.map(r => r.right)), b = Math.max(...rs.map(r => r.bottom));
      return {left: l, top: t, right: r, bottom: b, width: r - l, height: b - t};
    };
    const tb = vis.filter(el => el.matches(tsel) && !el.closest("svg")).map(el => ({el, b: box(el)}));
    const small = tb.filter(({b}) => b.width < 24 || b.height < 24);
    const dist = (x, y, b) => Math.hypot(Math.max(b.left - x, 0, x - b.right), Math.max(b.top - y, 0, y - b.bottom));
    const mid = b => [(b.left + b.right) / 2, (b.top + b.bottom) / 2];
    for (const {el, b} of small) {
      if (cs(el).display === "inline") {
        // Inline: the link sits in a line of other text, so the line, not the author, sets its size.
        const blk = el.parentElement.closest("p,li,dd,td,figcaption,div");
        const own = (el.textContent || "").trim(), around = blk ? (blk.textContent || "").replace(own, "") : "";
        if (/[A-Za-z]{3,}.*\s.*[A-Za-z]{3,}/.test(around.trim())) continue;
      }
      const [x, y] = mid(b);
      const near = tb.find(o => o.el !== el && !o.el.contains(el) && !el.contains(o.el) && (dist(x, y, o.b) < 12
        || (small.includes(o) && Math.hypot(x - mid(o.b)[0], y - mid(o.b)[1]) < 24)));
      if (near) add("small-target", el, `${r1(b.width)} x ${r1(b.height)} px, its 24 px circle meets ${name(near.el)}`);
    }

    // Style attributes, in the markup and set by the page's script, SVG included, and <style> outside <head>.
    const styled = [...document.querySelectorAll("[style]")];
    res.styles = {};
    for (const el of document.querySelectorAll("body style")) {
      const k = `${region(el)} ${name(el)} {style element}`;
      res.styles[k] = (res.styles[k] || 0) + 1;
    }
    for (const el of styled) {
      const k = `${region(el)} ${name(el)} {${el.getAttribute("style").replace(/:[^;]+/g, "").replace(/\s+/g, "")}}`;
      res.styles[k] = (res.styles[k] || 0) + 1;
    }
    res.styled = styled.length;

    // Above the fold: boxes, pills and headings competing for attention (principle 4; reported).
    const fold = vis.filter(el => app.contains(el) && R(el).top < vh && R(el).bottom > 0);
    res.fold = {
      boxes: fold.filter(el => boxy(el) && !REPLACED.test(el.tagName)
        && !el.matches(".pill,.pill *,a,a *,code,kbd,.btn") && R(el).width > 60 && R(el).height > 30).length,
      pills: fold.filter(el => el.matches(".pill,.chip,.badge")).length,
      headings: fold.filter(heading).length,
    };
  }

  if (contrast) {
    // WCAG 1.4.3: 4.5:1, or 3:1 for large text. Text over an image or a gradient is left out.
    const cv = document.createElement("canvas").getContext("2d", {willReadFrequently: true});
    const rgba = c => {
      const m = /^rgba?\(([\d.]+),\s*([\d.]+),\s*([\d.]+)(?:,\s*([\d.]+))?\)$/.exec(c);
      if (m) return [+m[1], +m[2], +m[3], m[4] === undefined ? 1 : +m[4]];
      cv.clearRect(0, 0, 1, 1);
      cv.fillStyle = c;
      cv.fillRect(0, 0, 1, 1);
      const d = cv.getImageData(0, 0, 1, 1).data;
      return [d[0], d[1], d[2], d[3] / 255];
    };
    const over = (f, b) => [0, 1, 2].map(i => f[i] * f[3] + b[i] * (1 - f[3])).concat(1);
    const lin = v => { v /= 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
    const lum = c => 0.2126 * lin(c[0]) + 0.7152 * lin(c[1]) + 0.0722 * lin(c[2]);
    const backdrop = el => {
      const layers = [];
      for (let e = el; e; e = e.parentElement) {
        const s = cs(e);
        if (s.backgroundImage !== "none") return null;
        const c = rgba(s.backgroundColor);
        if (c[3] > 0) { layers.push(c); if (c[3] >= 1) break; }
      }
      let bg = [255, 255, 255, 1];
      for (const c of layers.reverse()) bg = over(c, bg);
      return bg;
    };
    const hex = c => "#" + c.slice(0, 3).map(v => Math.round(v).toString(16).padStart(2, "0")).join("");
    // HTML text by its colour; a chart's own text by its fill, against what is behind the chart.
    const svgText = [...document.querySelectorAll("main svg text, footer svg text")].filter(t => shown(t)
      && t.textContent.trim() && !t.closest("[aria-hidden=true]") && /^rgb/.test(cs(t).fill));
    for (const el of [...vis, ...svgText]) {
      const isSvg = el.tagName.toLowerCase() === "text";
      if (!isSvg && (el.closest("svg") || !el.closest("main,header,footer") || !ownText(el))) continue;
      if (el.matches(":disabled") || el.closest("[aria-hidden=true]")) continue;
      const bg = backdrop(isSvg ? el.closest("svg") : el);
      if (!bg) continue;
      const fg = over(rgba(isSvg ? cs(el).fill : cs(el).color), bg);
      const a = lum(fg), b = lum(bg), ratio = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
      const size = px(cs(el).fontSize), large = size >= 24 || (size >= 18.66 && +cs(el).fontWeight >= 700);
      if (ratio < (large ? 3 : 4.5) - 0.05) {
        add("low-contrast", el, `contrast ${ratio.toFixed(2)}:1, ${hex(fg)} on ${hex(bg)}`);
      }
    }
  }

  if (!text) return res;

  // Text, block by block, with code shown as a placeholder so sentences stay whole. A heading is one block,
  // whatever it holds. Content from the records (method notes, commit bodies, library entries, report bodies)
  // is marked, so it is counted apart from the site's own copy.
  const CODE = "code,pre,kbd,samp,.mono,.hash,.handle,var";
  // Data, narrowly, for the word gates: a table of records, code, a chart's own labels, a block that is mostly
  // numbers, and a list of records (most items link to a submission, solver, entry or report). Everything else
  // a reader sees is prose and counts.
  const DATA = "table,svg,pre";
  const RECORD = "a[href^='/s/'],a[href^='/solver/'],a[href^='/library/'],a[href^='/reports/']";
  // A generated list of records: three or more items, most linking to a record, or a card whose heading is
  // the record's link (a library item: its title and summary are the record's own).
  const recordList = b => {
    const li = b.closest("li"), list = li && li.parentElement;
    if (!list || !/^(UL|OL)$/.test(list.tagName)) return false;
    if (li.querySelector(`:is(h2,h3,h4) :is(${RECORD})`)) return true;
    const items = [...list.children].filter(x => x.tagName === "LI");
    return items.length >= 3 && items.filter(x => x.querySelector(RECORD)).length * 2 >= items.length;
  };
  const numeric = t => {
    const w = t.split(/\s+/).filter(Boolean);
    return w.length > 0 && w.filter(x => /\d/.test(x)).length * 10 >= w.length * 3;
  };
  // Not judged by the copy rules (they are labels, legends, statements whose wording is the definition, tiles),
  // though they count as words.
  const EXEMPT = "dl,.kpis,.rh-meta,.num,.plegend,.preadout,nav,.crumbs,.bar,.pill,.meta,.hist .hs,.ovt,.legi,"
    + ".legend,figcaption,.statement,.bigsteps";
  const lib = /^\/(library|reports)\//.test(location.pathname);
  const CONTENT = ".md,.hb,pre,.libitems li > div > p" + (lib ? ",.article > p.statement,p.lede" : "");
  const blocks = new Map(), order = [];
  let head = "", section = "";
  const headOf = new Map(), sectionOf = new Map();
  const htext = h => h.innerText.replace(/\s+/g, " ").trim();
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
  for (let n = walker.currentNode; n; n = walker.nextNode()) {
    if (n.nodeType === 1) {
      if (n.matches(SKIP) || !heading(n) || !app.contains(n)) continue;
      head = htext(n) || n.textContent.trim();
      if (/^H[23]$/.test(n.tagName) && !n.closest(".md") && !n.matches(".fname")) section = head;
      continue;
    }
    const p = n.parentElement;
    if (!p || p.closest(SKIP) || p.closest("[aria-hidden=true]") || !n.textContent.trim()) continue;
    const h = p.closest("h1,h2,h3,h4,h5,h6");
    let blk = h || p;
    if (!h) {
      while (blk.parentElement && blk !== document.body && (inlineLevel(blk) || blk.matches(CODE))) {
        blk = blk.parentElement;
      }
    }
    if (!blocks.has(blk)) {
      blocks.set(blk, []);
      order.push(blk);
      headOf.set(blk, heading(blk) ? htext(blk) : head);
      sectionOf.set(blk, section);
    }
    const parts = blocks.get(blk);
    if (p.closest(CODE) && !h) { if (parts.at(-1) !== "‹code›") parts.push("‹code›"); }
    else parts.push(n.textContent);
  }
  res.blocks = order.map(b => ({
    tag: b.tagName.toLowerCase(), el: name(b), region: region(b), heading: headOf.get(b), section: sectionOf.get(b),
    text: (heading(b) ? htext(b) : blocks.get(b).join("")).replace(/\s+/g, " ").replace(/\s+([.,;:])/g, "$1").trim(),
    hidden: !shown(b) || !!(b.closest("details:not([open])") && !b.closest("summary")),
    content: !!b.closest(CONTENT),
    data: !!b.closest(DATA) || recordList(b) || numeric(blocks.get(b).join("")),
    exempt: !!b.closest(EXEMPT) || /^(TD|TH|DT|DD|BUTTON|SUMMARY|LABEL|OPTION|A)$/.test(b.tagName) || heading(b),
    heading_el: heading(b),
  })).filter(b => b.text && b.text !== "‹code›");
  // The sections, charts and tiles a submission page shows (principle 6).
  const sect = el => {
    const panel = el.closest(".panel,section,figure,aside > div"), h = panel && panel.querySelector("h2,h3,h4");
    return (h ? htext(h) : headOf.get(el) || "").trim();
  };
  res.structure = {
    // Headings the submitter wrote (method notes, file names) and the page's own id are data, not the view;
    // a panel's heading is counted with the panel.
    headings: [...app.querySelectorAll("h1,h2,h3,h4")]
      .filter(h => shown(h) && !h.closest(".md,.panel") && !h.matches(".fname"))
      .map(h => h.tagName.toLowerCase() + " " + htext(h).replace(/\b(hf|S)-[0-9a-f]{12}\b/g, "‹id›")),
    charts: [...app.querySelectorAll("svg,canvas,figure.pchart")]
      .filter(el => shown(el) && !el.parentElement.closest("svg,figure.pchart") && R(el).width > 80
        && R(el).height > 60)
      .map(el => `${el.tagName.toLowerCase()}${el.classList.length ? "." + el.classList[0] : ""} in "${sect(el)}"`),
    panels: [...app.querySelectorAll(".panel")].filter(shown).map(p => {
      const h = p.querySelector("h2,h3,h4");
      return h ? htext(h).replace(/\b(hf|S)-[0-9a-f]{12}\b/g, "‹id›") : "panel." + [...p.classList].join(".");
    }),
    // Each section of the page with what it shows: its pills, the summaries of its details, its paragraphs,
    // whether it holds a definition list, a table or a chart. Parity compares these per kind of data.
    sections: [...app.querySelectorAll(".panel,section")].filter(shown).map(p => ({
      heading: htext(p.querySelector("h2,h3,h4") || p).slice(0, 80),
      text: [...p.querySelectorAll(".pill,summary,p")].filter(shown).map(htext).join(" | ").slice(0, 600),
      dl: !!p.querySelector("dl"), table: !!p.querySelector("table"), chart: !!p.querySelector("svg,canvas"),
    })),
    tables: [...app.querySelectorAll("table")].filter(t => shown(t) && !t.closest(".md")).map(t => `${sect(t)}: `
      + [...t.querySelectorAll("thead th, tr:first-child th")].map(th => htext(th)).join(" | ")),
    // A tile that shows 0 or a dash makes no comparison: "frontier moved 0" says nothing about the frontier.
    tiles: [...app.querySelectorAll(".kpis > div")].map(d => {
      const v = (d.querySelector("b") || {}).textContent || "", l = (d.querySelector("span") || {}).textContent || "";
      return l.trim() + (/^\s*([–-]|0|)\s*$/.test(v) ? " (no value)" : "");
    }),
  };
  const foot = document.querySelector("footer");
  res.footer = {words: foot ? (foot.innerText.match(/[A-Za-z0-9][\w'’.-]*/g) || []).length : 0,
    text: foot ? foot.innerText.replace(/\s+/g, " ").trim() : ""};
  res.title = document.title;
  res.path = location.pathname;
  return res;
}
