import { useEffect, useState } from "react";
import { ChevronRight } from "lucide-react";
import { lab, repo } from "../lib/journal";

type Stats = {
  peakPredicted: number;
  peakMeasured: number;
  peakError: number;
  rmse: number;
  weightedRms: number;
  within: number;
  n: number;
};
type Entry = {
  id: string;
  title: string;
  pair: string;
  status: string;
  before?: Stats;
  after?: Stats;
};
type Recipe = {
  id: string;
  title: string;
  pair: string;
  parent: string;
  mechanism: string;
  limits: string;
  code: string;
  fieldCode?: string;
};
type Audit = {
  objection: string;
  next: string;
  source: string;
  verdict: string;
};
export type Index = {
  revision: string;
  records: Entry[];
  protocol: string;
  issues: string[];
  returns?: { id: string; reason: string }[];
  queue: { recipe: Recipe; audit: Audit | null }[];
  datasets: { id: string; source: string; credit: string; state: string }[];
};
type Data = { rows: [number, number, number][]; omitted: number[] };
type Lock = {
  id: string;
  code: string;
  ledger: string;
  run: string;
  pair: { id: string; source: string; credit: string; license: string };
  recipe: Recipe;
  audit: Audit;
  winner: string;
  trials: {
    name: string;
    loss: number;
    development: (Stats & { pair: string })[];
  }[];
  old: (Stats & { pair: string })[];
  oldLoss: number;
  checks: {
    mesh: number;
    cells: number;
    coarseCells: number;
    balance: number;
    residual: number;
  };
  before: number[];
  after: number[];
  law: Record<string, number>;
  input: Data;
};
type Score = {
  test: Data;
  lock: string;
  run: string;
  status: string;
  improves: boolean;
  within: boolean;
  before: Stats;
  after: Stats;
};
type Development = {
  id: string;
  run: string;
  recipe: Recipe;
  audit: Audit;
  winner: string;
  losses: Record<string, number>;
  folds: { pair: string }[];
  diagnosis: { after: { peakOffsetMm: number; integralRatio: number } };
};
type Detail = { lock: Lock; score: Score | null; development?: Development[] };
const v = lab.discovery?.validation;
const link = (k: string) => "#validation/" + k;
const n = (x: number) => x.toFixed(2),
  pct = (x: number) => (100 * x).toFixed(1) + "%";
const state: Record<string, string> = {
  "no gain": "No gain",
  mixed: "Mixed result",
  passed: "Passed this test",
  improved: "Improved · outside limits",
  sealed: "Forecast sealed",
};
const label: Record<string, string> = {
  original: "Original baseline",
  agent: "Agent proposal",
  partial: "Half transfer",
  directional: "Full transfer",
  conduction: "Conduction",
  dissipative: "Stronger losses",
};
const first = "tcv-field-transfer";
function pair(k: string) {
  return k.startsWith("tcvx23-")
    ? "TCV-X23 · " +
        ({ highdens: "high density", lowdens: "low density" }[k.slice(7)] ||
          k.slice(7))
    : k;
}
export function TestCard() {
  if (!v?.datasets.length) return null;
  const s = v.records[0];
  return (
    <a className="panel stack studylink" href={s ? link(s.id) : "#validation"}>
      <span className="meta">P5 · Held-out experiment</span>
      <h2>Can we predict where the heat lands?</h2>
      <p>
        {s?.after && s.before
          ? pair(s.pair) +
            ". Peak error went from " +
            pct(s.before.peakError) +
            " to " +
            pct(s.after.peakError) +
            ". Profile RMSE went from " +
            n(s.before.rmse) +
            " to " +
            n(s.after.rmse) +
            " MW/m²."
          : "After a 37% miss, agents are testing a new transport model on a different plasma condition."}
      </p>
      <div className="inline spread">
        <span className="trialstate">
          {s ? state[s.status] : "Source discovery"}
        </span>
        <strong>
          Inspect validation <ChevronRight size={16} />
        </strong>
      </div>
    </a>
  );
}

function sample(curve: number[], x: number) {
  const z = 10 * (x + 60),
    i = Math.min(1399, Math.floor(z));
  return curve[i] + (z - i) * (curve[i + 1] - curve[i]);
}
function Plot({ lock: l, score: s }: { lock: Lock; score: Score }) {
  const rows = s.test.rows;
  const peak = rows.reduce((i, r, j) => (r[1] > rows[i][1] ? j : i), 0);
  const [idx, select] = useState(peak),
    [view, setView] = useState("Both");
  const [x, y, e] = rows[idx];
  const low = Math.floor(rows[0][0]),
    high = Math.ceil(rows[rows.length - 1][0]);
  const a = Math.max(0, Math.round((low + 60) * 10)),
    b = Math.round((high + 60) * 10) + 1;
  const top = Math.ceil(
    Math.max(
      ...rows.map(([, y, e]) => y + e),
      ...l.before.slice(a, b),
      ...l.after.slice(a, b),
    ),
  );
  const X = (x: number) => 42 + (552 * (x - low)) / (high - low),
    Y = (y: number) => 239 - (206 * y) / top;
  function curve(series: number[]) {
    return series
      .slice(a, b)
      .map(
        (value, i) =>
          X((i + a) / 10 - 60).toFixed(2) + "," + Y(value).toFixed(2),
      )
      .join(" ");
  }
  return (
    <div className="fluxplot">
      <div className="inline spread">
        <div className="small fluxkey">
          <span>● Measured ± error</span>
          <span>┄ Original</span>
          <span>━ Repair</span>
        </div>
        <div className="tabs">
          {["Both", "Original", "Repair"].map((m) => (
            <button
              key={m}
              className={view === m ? "sel" : ""}
              aria-pressed={view === m}
              onClick={() => setView(m)}
            >
              {m}
            </button>
          ))}
        </div>
      </div>
      <svg
        role="img"
        aria-label="Measured parallel heat flux with error bars and frozen forecasts"
        viewBox="0 0 620 307"
        onPointerMove={(evt) => {
          const box = evt.currentTarget.getBoundingClientRect();
          const pos = ((evt.clientX - box.left) * 620) / box.width;
          select(
            rows.reduce(
              (i, r, j) =>
                Math.abs(X(r[0]) - pos) < Math.abs(X(rows[i][0]) - pos) ? j : i,
              0,
            ),
          );
        }}
      >
        <text x="42" y="17">
          Parallel heat flux (MW/m²)
        </text>
        {[0, 1, 2, 3, 4].map((i) => (
          <g key={i}>
            <line
              x1="42"
              x2="594"
              y1={Y((i * top) / 4)}
              y2={Y((i * top) / 4)}
              stroke="var(--line)"
            />
            <text x="35" y={Y((i * top) / 4) + 5} textAnchor="end">
              {+((top * i) / 4).toFixed(1)}
            </text>
          </g>
        ))}
        {Array.from({ length: 6 }, (_, i) =>
          Math.round(low + (i * (high - low)) / 5),
        ).map((r) => (
          <text key={r} x={X(r)} y="264" textAnchor="middle">
            {r}
          </text>
        ))}
        <text x="318" y="297" textAnchor="middle">
          Distance from separatrix at outer midplane (mm)
        </text>
        {rows.map(([r, q, err], j) => (
          <g key={j} stroke="var(--green)" fill="var(--green)">
            <line
              x1={X(r)}
              x2={X(r)}
              y1={Y(q + err)}
              y2={Y(Math.max(0, q - err))}
              opacity=".53"
            />
            <circle cx={X(r)} cy={Y(q)} r={j === idx ? 5 : 2} />
          </g>
        ))}
        {view !== "Repair" && (
          <polyline
            fill="none"
            stroke="var(--text)"
            strokeWidth="2.4"
            strokeDasharray="6 4"
            points={curve(l.before)}
          />
        )}
        {view !== "Original" && (
          <polyline
            fill="none"
            stroke="var(--hot)"
            strokeWidth="2.6"
            points={curve(l.after)}
          />
        )}
        <line
          x1={X(x)}
          x2={X(x)}
          y1="27"
          y2="239"
          stroke="var(--green)"
          strokeDasharray="4 4"
        />
      </svg>
      <input
        aria-label="Inspect measurement"
        type="range"
        min="0"
        max={rows.length - 1}
        value={idx}
        onChange={(e) => select(+e.target.value)}
      />
      <div className="fluxstats">
        <div>
          <span>At {n(x)} mm</span>
          {n(y)} ± {n(e)}
        </div>
        <div>
          <span>Original</span>
          {n(sample(l.before, x))}
        </div>
        <div>
          <span>Repair</span>
          {n(sample(l.after, x))}
        </div>
      </div>
      <button className="link" onClick={() => select(peak)}>
        Inspect measured peak
      </button>
    </div>
  );
}

function Outcome({ score: s }: { score: Score }) {
  const a = s.after,
    b = s.before;
  return (
    <section className="panel stack">
      <span className="meta">Test decision · {state[s.status]}</span>
      <h2>
        {s.improves
          ? "Both errors fell."
          : s.status === "mixed"
            ? "The metrics disagree."
            : "Neither error fell."}
      </h2>
      <p>
        The highest measurement was {n(a.peakMeasured)} MW/m². Both predictions
        were scored at the same {a.n} positions. {s.test.omitted.length} rows
        were excluded.
      </p>
      <table>
        <thead>
          <tr>
            <th>Metric</th>
            <th>Original</th>
            <th>Repair</th>
          </tr>
        </thead>
        <tbody>
          {[
            ["Peak (MW/m²)", n(b.peakPredicted), n(a.peakPredicted)],
            ["Peak error", pct(b.peakError), pct(a.peakError)],
            ["RMSE (MW/m²)", b.rmse.toFixed(3), a.rmse.toFixed(3)],
            ["Scaled RMS", n(b.weightedRms), n(a.weightedRms)],
            ["In error bars", b.within + " / " + b.n, a.within + " / " + a.n],
          ].map(([metric, x, y]) => (
            <tr key={metric}>
              <th>{metric}</th>
              <td>{x}</td>
              <td>{y}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p>
        To pass, the repair must reduce absolute peak error and whole-profile
        RMSE. Peak error must also be within ±20% and scaled RMS at most 2.
      </p>
      {a.within < b.within && (
        <p>
          Coverage worsened. Fewer predicted points fell inside the measurement
          error bars.
        </p>
      )}
      <p className="small">
        Scaled RMS divides each residual by its reported error before averaging
        the squares and taking the square root. Nearby positions may be
        correlated. This is one aggregate profile.
      </p>
    </section>
  );
}

function Catalog() {
  return (
    <section className="panel stack">
      <h2>Data sources</h2>
      <p>
        Scouts look for comparable pairs. The forward profile calibrates both
        models. Once a reversed profile has been scored, it can only serve as
        development data.
      </p>
      {v?.datasets.map((d) => (
        <div key={d.id} className="inline spread">
          <a target="_blank" rel="noreferrer" className="link" href={d.source}>
            {pair(d.id)}
          </a>
          <span className="meta">{d.state}</span>
        </div>
      ))}
      {v?.returns?.map((r) => (
        <p key={r.id}>
          Returned before prediction · {r.id} · {r.reason}
        </p>
      ))}
      {!!v?.issues.length && <p>Requires review · {v.issues.join(", ")}</p>}
      <a className="link" href="/api/validation.json">
        Source index and reviews
      </a>
      <a className="link" href={v?.protocol}>
        Propose a dataset or model
      </a>
      <a className="link" href={repo + "/actions/workflows/validation.yml"}>
        Scheduled validation runs
      </a>
    </section>
  );
}
function Learning({ item: t }: { item: Development }) {
  const ranked = Object.entries(t.losses).sort((a, b) => a[1] - b[1]);
  const h = t.diagnosis.after;
  return (
    <section className="panel stack">
      <span className="meta">After the miss · Development only</span>
      <h2>{t.recipe.title}</h2>
      <p>
        The repair’s peak was {n(Math.abs(h.peakOffsetMm))} mm from the measured
        peak on the sampled grid. Its integral across the mapped line was{" "}
        {pct(h.integralRatio)} of the measured integral. That integral does not
        measure total plate power.
      </p>
      <p>{t.recipe.mechanism}</p>
      <h3>How the next model fared</h3>
      <p>
        Each of the {t.folds.length} exposed field pairs was left out of the fit
        in turn. The scientist had already seen the results. This comparison
        guides the next experiment and cannot change the validation above.
      </p>
      <table>
        <thead>
          <tr>
            <th>Model</th>
            <th>Mean loss</th>
          </tr>
        </thead>
        <tbody>
          {ranked.map(([k, z]) => (
            <tr key={k}>
              <th>
                {label[k]} {k === t.winner ? "✓" : ""}
              </th>
              <td>{z.toFixed(4)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p>
        {t.winner === "agent"
          ? "The new agent proposal ranked first on exposed profiles."
          : "The new proposal did not beat " +
            label[t.winner].toLowerCase() +
            " on exposed profiles."}{" "}
        A fresh, independently reviewed profile pair is needed for another
        validation.
      </p>
      <details>
        <summary>Inspect the new model and review</summary>
        <p>{t.recipe.limits}</p>
        <pre>{t.recipe.code}</pre>
        {t.recipe.fieldCode && (
          <>
            <h3>Spatial transport law</h3>
            <pre>{t.recipe.fieldCode}</pre>
          </>
        )}
        <h3>Reviewer’s objection</h3>
        <p>{t.audit.objection}</p>
        <h3>Next measurement</h3>
        <p>{t.audit.next}</p>
        <a className="link" href={t.audit.source}>
          Reviewer’s reference
        </a>
      </details>
      <div className="inline spread">
        <a className="link" href={"/api/validation/" + t.id + ".json"}>
          All folds and refit parameters
        </a>
        <a className="link" href={repo + "/actions/runs/" + t.run}>
          Development run
        </a>
      </div>
    </section>
  );
}

function Report({
  data: { lock: l, score: s, development },
}: {
  data: Detail;
}) {
  const a = l.recipe,
    c = l.checks;
  const parent = a.parent === first ? "#discovery/" + first : link(a.parent);
  return (
    <>
      <div className="eyebrow">
        <i />
        {pair(l.pair.id)} · {s ? state[s.status] : "Forecast sealed"}
      </div>
      <h1 className="trialtitle">Can we predict where the heat lands?</h1>
      <p className="lead">
        The original model underestimated peak heat flux by 37% on TCV-X21. Here
        the lab tests both models under a different plasma condition.
      </p>
      <div className="columns">
        <article className="stack">
          {s ? (
            <section className="panel stack flux">
              <h2>Reversing the field</h2>
              <p>
                These are the predictions committed before the runner opened the
                reversed profile. Move the slider to inspect each measurement.
              </p>
              <Plot lock={l} score={s} />
            </section>
          ) : (
            <p>The public forecast is awaiting comparison.</p>
          )}
          {lab.discovery?.device?.records.length ? (
            <a
              className="panel stack studylink"
              href={"#device/" + lab.discovery.device.records[0].id}
            >
              <span className="meta">Separate experiment · MAST</span>
              <h2>Predict the next ten frames</h2>
              <p>
                The device lab tests a short-horizon surface heat forecast. The
                reversal question remains open.
              </p>
              <strong>
                Compare forecasts <ChevronRight />
              </strong>
            </a>
          ) : null}
          <section className="panel stack">
            <span className="meta">Model selection · Development only</span>
            <h2>{label[l.winner]} won the comparison</h2>
            <p>
              The original model spreads heat in one dimension. The repair
              simulates heat moving along the magnetic field and across it, with
              drift, losses and a broad background.{" "}
              {l.winner === "partial"
                ? "It applies half the average field reversal change seen in the fitted width, power, position and spreading."
                : ""}
            </p>
            <p>
              The lab ranked five versions on {l.trials[0].development.length}{" "}
              exposed profile pairs. Lower is better. Each profile contributes
              absolute fractional peak error plus RMSE divided by its measured
              peak.
            </p>
            <table>
              <thead>
                <tr>
                  <th>Model</th>
                  <th>Development loss</th>
                </tr>
              </thead>
              <tbody>
                {l.trials.map((t) => (
                  <tr key={t.name}>
                    <th>
                      {label[t.name]} {l.winner === t.name ? "✓" : ""}
                    </th>
                    <td>{t.loss.toFixed(4)}</td>
                  </tr>
                ))}
                <tr>
                  <th>Original baseline</th>
                  <td>{l.oldLoss.toFixed(4)}</td>
                </tr>
              </tbody>
            </table>
            <h3>What changed on the original miss?</h3>
            <p>
              The table compares peak errors on the exposed profiles that helped
              choose the repair. These are development results on the coarser
              mesh.
            </p>
            <table>
              <thead>
                <tr>
                  <th>Profile</th>
                  <th>Original</th>
                  <th>Repair</th>
                </tr>
              </thead>
              <tbody>
                {l.old.map((d, i) => (
                  <tr key={d.pair}>
                    <th>
                      {d.pair === "tcv-x21" ? (
                        "TCV-X21"
                      ) : d.pair === "tcvx23-lowdens" ? (
                        "TCV-X23 · low density"
                      ) : (
                        <a className="link" href={link(d.pair)}>
                          {pair(
                            v?.records.find((k) => k.id === d.pair)?.pair ||
                              d.pair,
                          )}
                        </a>
                      )}
                    </th>
                    <td>{pct(d.peakError)}</td>
                    <td>{pct(l.trials[0].development[i].peakError)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <details>
              <summary>
                Inspect fitted coefficients and numerical checks
              </summary>
              <p>
                The fine grid used {c.cells.toLocaleString("en-US")} cells.
                Doubling each dimension from{" "}
                {c.coarseCells.toLocaleString("en-US")} cells changed the curve
                by at most {(c.mesh * 100).toFixed(3)}% of its peak. Relative
                heat imbalance was {c.balance.toExponential(2)} and the largest
                normalized residual was {c.residual.toExponential(2)}.
              </p>
              <pre>{JSON.stringify(l.law, null, 2)}</pre>
            </details>
          </section>
          <section className="panel stack">
            <span className="meta">
              Scientist proposal ·{" "}
              {l.winner === "agent" ? "selected" : "not selected"}
            </span>
            <h2>{a.title}</h2>
            <p>{a.mechanism}</p>
            <details>
              <summary>Read the proposed law and its limits</summary>
              <p>{a.limits}</p>
              <pre>{a.code}</pre>
              {a.fieldCode && (
                <>
                  <h3>Spatial transport law</h3>
                  <pre>{a.fieldCode}</pre>
                </>
              )}
            </details>
            <h3>Reviewer’s objection</h3>
            <p>{l.audit.objection}</p>
            <h3>Proposed next test</h3>
            <p>{l.audit.next}</p>
            <a className="link" href={l.audit.source}>
              Reviewer’s reference
            </a>
          </section>
          {development?.map((t) => (
            <Learning item={t} key={t.id} />
          ))}
        </article>
        <aside className="stack">
          {s && <Outcome score={s} />}
          <section className="panel stack">
            <h2>Evidence trail</h2>
            <a className="link" href={parent}>
              Earlier experiment
            </a>
            <a
              className="link"
              href={repo + "/tree/" + l.code + "/lab/validation"}
            >
              Solver and test rules
            </a>
            <a
              className="link"
              href={
                repo +
                "/blob/" +
                (s?.lock || v?.revision) +
                "/validation/locks/" +
                l.id +
                ".json"
              }
            >
              Sealed forecasts on GitHub
            </a>
            <a className="link" href={repo + "/actions/runs/" + l.run}>
              Forecast run
            </a>
            {s && s.run !== l.run && (
              <a className="link" href={repo + "/actions/runs/" + s.run}>
                Scoring run
              </a>
            )}
            {s && (
              <a
                className="link"
                href={
                  repo +
                  "/blob/" +
                  v?.revision +
                  "/validation/scores/" +
                  l.id +
                  ".json"
                }
              >
                Recorded score
              </a>
            )}
            <a className="link" href={"/api/validation/" + l.id + ".json"}>
              Predictions and data · JSON
            </a>
            <p className="small">
              {l.pair.credit}{" "}
              <a className="link" href={l.pair.source}>
                Source
              </a>{" "}
              ·{" "}
              <a className="link" href={l.pair.license}>
                CC BY 4.0
              </a>
              . Profiles are sorted, filtered for valid observations and
              expressed in mm and MW/m².
            </p>
            <p className="small">
              This is a held-out comparison on public data. It cannot establish
              that the models have never encountered related data. This reduced
              model predicts mapped parallel heat flux. It does not establish
              wall loading or a reactor operating limit.
            </p>
          </section>
          <Catalog />
        </aside>
      </div>
    </>
  );
}
function DetailView({ entry }: { entry: Entry }) {
  const [detail, show] = useState<Detail>();
  const [error, fail] = useState(false);
  useEffect(() => {
    const ctrl = new AbortController();
    fetch("/api/validation/" + entry.id + ".json?revision=" + v?.revision, {
      signal: ctrl.signal,
    })
      .then((r) => {
        if (!r.ok) throw Error();
        return r.json();
      })
      .then((t) => {
        if (
          t.lock.id !== entry.id ||
          (t.score?.status || "sealed") !== entry.status
        )
          throw Error();
        show(t);
      })
      .catch(() => {
        if (!ctrl.signal.aborted) fail(true);
      });
    return () => ctrl.abort();
  }, [entry]);
  return detail ? (
    <Report data={detail} />
  ) : error ? (
    <p>
      Validation data unavailable.{" "}
      <a className="link" href={repo + "/tree/lab-publications/validation"}>
        Inspect the GitHub record
      </a>
    </p>
  ) : (
    <p>Loading forecasts…</p>
  );
}
export function Validation({ id }: { id?: string }) {
  const entry = v?.records.find((r) => r.id === id);
  return (
    <div className="shell sub discovery validation">
      <div className="crumb">
        <a href="#discovery">Research priorities</a>
        <ChevronRight size={16} />
        <a href="#validation">Validation</a>
      </div>
      {entry ? (
        <DetailView entry={entry} key={entry.id} />
      ) : (
        <>
          <h1 className="trialtitle">
            Experimental validation<span>.</span>
          </h1>
          <div className="columns">
            <article className="stack">
              {id && <p>Unknown validation record.</p>}
              {v?.records.map((s) => (
                <a
                  className="panel stack studylink"
                  key={s.id}
                  href={link(s.id)}
                >
                  <span className="meta">
                    {pair(s.pair)} · {state[s.status]}
                  </span>
                  <h2>{s.title}</h2>
                  <strong>
                    Inspect validation <ChevronRight size={16} />
                  </strong>
                </a>
              ))}
              {v?.queue.map(({ recipe: r, audit: b }) => (
                <section className="panel stack" key={r.id}>
                  <span className="meta">
                    {b
                      ? b.verdict === "test"
                        ? "Ready to test"
                        : "Revision requested"
                      : "Awaiting review"}
                  </span>
                  <h2>{r.title}</h2>
                  <p>{r.mechanism}</p>
                  {b && <p>{b.objection}</p>}
                </section>
              ))}
              <a className="link" href={"#discovery/" + first}>
                Original TCV-X21 experiment
              </a>
            </article>
            <Catalog />
          </div>
        </>
      )}
    </div>
  );
}
