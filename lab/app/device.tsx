import { Peak, PeakLink } from "./peak";
import { useEffect, useMemo, useState } from "react";
import { ChevronRight } from "lucide-react";
import { lab, repo } from "../lib/journal";

type Method = "original" | "persistence" | "repair";
type Control = Method | "incumbent" | "challenger";
type Values = { peak: number; rmse: number; scaled: number | null };
type Entry = {
  id: string;
  title: string;
  status: string;
  total: number;
  passed?: number;
  unscorable?: number[];
  within?: number;
  improved?: number;
  beats?: number;
  beatPrior?: number;
  winner: string;
  run: string;
  medians?: Record<Control, Values>;
};
export type DeviceIndex = {
  revision: string;
  records: Entry[];
  available: number;
  protocol: string;
  issues: string[];
  queue: {
    id: string;
    title: string;
    verdict: string;
    failure?: { reason: string; run: string };
    shots: number[];
  }[];
};
type Pulse = {
  shot: number;
  end: number;
  dt: number;
  x: number[];
  rows?: number[][];
  times?: number[];
  incumbent?: number[];
  challenger?: number[];
  beatsPersistence?: boolean;
  zeroScatterBins?: number[];
  status?: string;
  stats?: Record<
    Control,
    {
      peakMeasured: number;
      peakError: number;
      rmse: number;
      weightedRms: number | null;
    }
  >;
} & Record<Method, number[]>;
type Mesh = {
  mesh: number;
  volumeM3: number;
  axis: number;
  edge: number;
  iterations: number;
  relativeChange: number;
  betaP: number;
};
type GS = {
  native: { coarse: Mesh; fine: Mesh };
  value: { observable: string; value: number; reference: number };
  revision: string;
  diagnostics: { volumeChange: number };
  grid: number[][];
};
type Extension = {
  name: string;
  repo: string;
  revision: string;
  license: string;
  notice: string;
  language: string;
  tau: number;
  equation: string;
  driver: string;
};
type Check = {
  count: number;
  maxError: number;
  balance: number;
  grids: { n: number; error: number }[];
};
type Plugin = {
  image: string;
  files: Record<string, string>;
  development: Check;
  forecast: Check;
};
type Report = {
  plugin?: Plugin;
  id: string;
  code: string;
  sealed: string;
  revision: string;
  scoreRun?: string;
  entry: Entry;
  pulses: Pulse[];
  credit: string;
  license: string;
  plan: {
    native?: Extension;
    hypothesis: string;
    limitations: string;
    source: string;
    observer: string;
    adapter: { layout: string; decode: string };
    engines: {
      name: string;
      configure: string;
      reduce: string;
      quantity: string;
      unit: string;
    }[];
  };
  audit: { objection: string; next: string };
  model: { losses: Record<string, number>; folds: { shot: number }[] };
  engines: {
    freegs: GS;
    process: {
      revision: string;
      native: { netMW: number; grossMW: number; recircMW: number };
      value: { observable: string; value: number; reference: number };
      diagnostics: { errors: number; messages: string[]; numeric: string[] };
    };
  };
};
const index = lab.discovery?.device;
const pct = (x: number) => (x * 100).toFixed(1) + "%";
const fmt = (x: number) => x.toFixed(3);
const scaled = (x: number | null) =>
  x === null
    ? "—"
    : x > 2 && x < 2.005
      ? x < 2.0005
        ? ">2.000"
        : x.toFixed(3)
      : x.toFixed(2);
const names = {
  incumbent: "Prior model",
  challenger: "Agent",
  repair: "Forecast",
  original: "1D model",
  persistence: "No change",
};
const methods: Method[] = ["original", "persistence", "repair"];
const comparisons = (d: Record<Control, unknown>): Control[] =>
  d.incumbent ? [...methods, "incumbent", "challenger"] : methods;
const href = (id: string) => "#device/" + id;
const status = (a: Entry) =>
  a.status === "sealed"
    ? "Forecast sealed"
    : a.passed + " of " + a.total + " passed";
const models: Record<string, string> = {
  agent: "Agent proposal",
  assimilation: "Residual assimilation",
  coherent: "Adaptive memory",
  thermal: "Thermal response",
  trend16: "16-frame trend",
  learned: "Ridge regression",
  memory: "Blended memory",
  lag16: "16-frame mean",
  local: "Recent average",
  transport: "2D transport",
  observer: "Local residual",
  damped: "Damped trend",
  ...names,
};

export function DeviceCard() {
  const a = index?.records[0];
  if (!a) return null;
  return (
    <a className="panel stack studylink" href={href(a.id)}>
      <span className="meta">P5 · MAST · Target heat flux</span>
      <h2>Can we forecast the next ten frames?</h2>
      <p>
        {a.medians
          ? "Across " +
            a.total +
            " discharges, median absolute peak error went from " +
            pct(a.medians.original.peak) +
            " to " +
            pct(a.medians.repair.peak) +
            ". The forecast beat a no-change prediction on both metrics in " +
            a.beats +
            " cases."
          : "The lab committed forecasts for " +
            a.total +
            " discharges before opening the next measurements."}
      </p>
      <div className="inline spread">
        <span className="trialstate">{status(a)}</span>
        <strong>
          Inspect the shots <ChevronRight size={16} />
        </strong>
      </div>
    </a>
  );
}

function Table({
  data,
  absolute,
}: {
  data: Record<Control, Values>;
  absolute?: boolean;
}) {
  return (
    <table>
      <thead>
        <tr>
          <th>Model</th>
          <th>{absolute ? "|Peak|" : "Peak"} error</th>
          <th>RMSE</th>
          <th>Scaled RMS</th>
        </tr>
      </thead>
      <tbody>
        {comparisons(data).map((k) => (
          <tr key={k}>
            <th scope="row">{names[k]}</th>
            <td>{pct(data[k].peak)}</td>
            <td>{fmt(data[k].rmse)}</td>
            <td>{scaled(data[k].scaled)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Chart({ p }: { p: Pulse }) {
  const [base, compare] = useState<
    "original" | "persistence" | "both" | "incumbent" | "challenger"
  >("both");
  const pair = base === "incumbent" || base === "challenger";
  const extra = pair ? p[base] || [] : [];
  const [point, pick] = useState(p.repair.indexOf(Math.max(...p.repair)));
  const x = p.x,
    rows = p.rows || [],
    means = rows.map((r) => r[1]),
    hi = rows.map((r) => r[1] + r[2]),
    lo = rows.map((r) => r[1] - r[2]);
  const top = Math.max(
      ...hi,
      ...p.repair,
      ...p.original,
      ...p.persistence,
      ...extra,
      0.001,
    ),
    bottom = Math.min(
      0,
      ...lo,
      ...p.repair,
      ...p.original,
      ...p.persistence,
      ...extra,
    );
  const X = (i: number) =>
      70 + (518 * (x[i] - x[0])) / (x[x.length - 1] - x[0]),
    Y = (v: number) => 255 - (220 * (v - bottom)) / (top - bottom);
  const path = (a: number[]) =>
    a.map((v, i) => X(i).toFixed(2) + "," + Y(v).toFixed(2));
  return (
    <div className="fluxplot">
      <div className="small fluxkey">
        {rows.length > 0 && <span>━ Measured ± SD</span>}
        {(base === "both" || base === "original") && (
          <span style={{ color: "var(--light)" }}>┄ 1D model</span>
        )}
        {(base === "both" || base === "persistence") && (
          <span style={{ color: "#a798ff" }}>┄ No change</span>
        )}
        {pair && <span style={{ color: "#a798ff" }}>┄ {names[base]}</span>}
        <span>━ Forecast</span>
      </div>
      <svg
        viewBox="0 0 640 314"
        role="img"
        aria-label={
          "Target heat flux in megawatts per square metre for discharge " +
          p.shot
        }
        onPointerMove={(e) => {
          const box = e.currentTarget.getBoundingClientRect();
          const pos = ((e.clientX - box.left) * 640) / box.width;
          pick(
            x.reduce(
              (i, _, j) =>
                Math.abs(X(j) - pos) < Math.abs(X(i) - pos) ? j : i,
              0,
            ),
          );
        }}
      >
        <text x="69" y="19">
          MW/m²
        </text>
        {[0, 0.25, 0.5, 0.75, 1].map((t) => {
          const v = bottom + (top - bottom) * t,
            i = Math.round(t * (x.length - 1));
          return (
            <g key={t}>
              <path d={"M70 " + Y(v) + "H588"} stroke="var(--line)" />
              <text x="59" y={Y(v) + 6} textAnchor="end">
                {v.toFixed(2)}
              </text>
              <text x={X(i)} y="279" textAnchor="middle">
                {x[i].toFixed(0)}
              </text>
            </g>
          );
        })}
        <text x="329" y="309" textAnchor="middle">
          Target radius (mm)
        </text>
        {rows.length > 0 && (
          <polygon
            points={[...path(hi), ...path(lo).reverse()].join(" ")}
            fill="var(--green)"
            opacity=".15"
          />
        )}
        {[
          ["original", p.original, "var(--light)"],
          ["persistence", p.persistence, "#a798ff"],
          ...(pair ? [[base, extra, "#a798ff"]] : []),
          ["measured", means, "var(--green)"],
          ["repair", p.repair, "var(--hot)"],
        ].map(
          ([key, v, color]) =>
            (key === base ||
              base === "both" ||
              key === "repair" ||
              key === "measured") && (
              <polyline
                key={key as string}
                points={path(v as number[]).join(" ")}
                fill="none"
                stroke={color as string}
                strokeWidth={key === "repair" ? 2.7 : 2}
                strokeDasharray={
                  key === "original"
                    ? "7 4"
                    : key === "persistence" ||
                        key === "challenger" ||
                        key === "incumbent"
                      ? "3 3"
                      : undefined
                }
              />
            ),
        )}
        <path
          d={"M" + X(point) + " 34V255"}
          stroke="var(--light)"
          opacity=".65"
        />
        <circle cx={X(point)} cy={Y(p.repair[point])} r="5" fill="var(--hot)" />
      </svg>
      <input
        type="range"
        min={0}
        max={x.length - 1}
        aria-label="Target radius"
        value={point}
        onChange={(e) => pick(+e.currentTarget.value)}
      />
      <div className="small">
        {x[point].toFixed(1)} mm · Forecast {fmt(p.repair[point])}
        {means.length > 0 && " · Measured " + fmt(means[point])}
        {base !== "both" &&
          p[base] &&
          " · " + names[base] + " " + fmt(p[base]![point])}{" "}
        MW/m²
      </div>
      {means.length > 0 && (
        <p className="small">
          Peak radius · Forecast{" "}
          {x[p.repair.indexOf(Math.max(...p.repair))].toFixed(2)} mm · Measured{" "}
          {x[means.indexOf(Math.max(...means))].toFixed(2)} mm
        </p>
      )}
      <div className="tabs">
        {(["both", "original", "persistence"] as const).map((k) => (
          <button
            key={k}
            className={base === k ? "sel" : ""}
            aria-pressed={base === k}
            onClick={() => compare(k)}
          >
            {k === "both" ? "Both baselines" : names[k]}
          </button>
        ))}
      </div>
      {p.incumbent && p.challenger && (
        <div
          className="tabs"
          style={{ gridTemplateColumns: "1fr 1fr", marginTop: 0 }}
        >
          {(["incumbent", "challenger"] as const).map((k) => (
            <button
              key={k}
              className={base === k ? "sel" : ""}
              aria-pressed={base === k}
              onClick={() => compare(k)}
            >
              {names[k]}
            </button>
          ))}
        </div>
      )}
      {p.stats && (
        <Table
          data={
            Object.fromEntries(
              comparisons(p.stats).map((k) => [
                k,
                {
                  peak: p.stats![k].peakError,
                  rmse: p.stats![k].rmse,
                  scaled: p.stats![k].weightedRms,
                },
              ]),
            ) as Record<Control, Values>
          }
        />
      )}
    </div>
  );
}

// Interpolate the actual free-boundary solver grid in R and Z.
function Equilibrium({ g }: { g: GS }) {
  const { coarse: c, fine: f } = g.native;
  const paths = useMemo(() => {
    const a = g.grid,
      n = a.length - 1;
    return Array.from({ length: 13 }, (_, i) => {
      const h = f.edge + ((f.axis - f.edge) * (i - 2)) / 11;
      let d = "";
      for (let u = 0; u < n; u++)
        for (let v = 0; v < n; v++) {
          const vertices = [
            [u, v],
            [u + 1, v],
            [u + 1, v + 1],
            [u, v + 1],
          ];
          const hits: string[] = [];
          vertices.forEach(([x, y], j) => {
            const [s, t] = vertices[(j + 1) % 4],
              b = a[x][y],
              e = a[s][t];
            if (b < h !== e < h) {
              const w = (h - b) / (e - b);
              hits.push(
                (((x + w * (s - x)) * 190) / n).toFixed(2) +
                  "," +
                  (((n - y - w * (t - y)) * 400) / n).toFixed(2),
              );
            }
          });
          if (
            hits.length === 4 &&
            vertices.reduce((sum, [x, y]) => sum + a[x][y], 0) / 4 < h ===
              a[u][v] < h
          )
            hits.push(hits.shift()!);
          for (let i = 1; i < hits.length; i += 2)
            d += "M" + hits[i - 1] + "L" + hits[i];
        }
      return d;
    });
  }, [g, f]);
  return (
    <section className="panel stack">
      <span className="meta">FreeGS · Reference equilibrium</span>
      <h2>Where does the plasma sit?</h2>
      <div className="devicegrid">
        <svg
          viewBox="0 0 190 400"
          role="img"
          aria-label="Poloidal magnetic flux contours on the fine MAST equilibrium grid"
        >
          {paths.map((d, i) => (
            <path
              key={i}
              d={d}
              fill="none"
              stroke={i === 2 ? "var(--hot)" : "var(--green)"}
              opacity={i < 2 ? 0.32 : i === 2 ? 1 : 0.76}
              strokeWidth={i === 2 ? 2.8 : 1.55}
            />
          ))}
        </svg>
        <div className="stack">
          <p>
            The orange contour follows the boundary flux in a free-boundary MAST
            reference calculation. Green lines trace other surfaces of equal
            magnetic flux.
          </p>
          <p>
            The enclosed volume changed by{" "}
            <b>{pct(g.diagnostics.volumeChange)}</b> between grids. This checks
            the calculation at finer resolution. It does not reconstruct the
            selected discharge.
          </p>
        </div>
      </div>
      <table>
        <thead>
          <tr>
            <th>Grid</th>
            <th>Volume</th>
            <th>Poloidal β</th>
            <th>Iterations</th>
          </tr>
        </thead>
        <tbody>
          {[c, f].map((m) => (
            <tr key={m.mesh}>
              <th>{m.mesh}²</th>
              <td>{fmt(m.volumeM3)} m³</td>
              <td>{m.betaP.toFixed(4)}</td>
              <td>{m.iterations}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {g.value.observable === "betaP" && (
        <p>
          The agent checked poloidal beta, the ratio of plasma pressure to
          poloidal magnetic pressure. It changed by{" "}
          {pct(Math.abs(g.value.value / g.value.reference - 1))} between grids.
        </p>
      )}
      <a
        className="link"
        href={"https://github.com/freegs-plasma/freegs/tree/" + g.revision}
      >
        FreeGS source ↗
      </a>
    </section>
  );
}
function Outcome({ p }: { p: Pulse }) {
  if (!p.stats) return null;
  const { original: b, repair: r, persistence: c } = p.stats;
  const failures = [
    Math.abs(r.peakError) >= Math.abs(b.peakError) &&
      "the 1D peak estimate was at least as accurate",
    r.rmse >= b.rmse && "the 1D profile had equal or lower RMSE",
    Math.abs(r.peakError) > 0.2 && "the peak error exceeded 20%",
    r.weightedRms === null
      ? "scaled RMS is undefined at " +
        p.zeroScatterBins?.length +
        " radii with zero temporal variation"
      : r.weightedRms > 2 && "scaled RMS exceeded 2",
  ].filter(Boolean);
  const peak = Math.abs(r.peakError) < Math.abs(c.peakError),
    shape = r.rmse < c.rmse;
  return (
    <p className="small">
      {p.status === "passed"
        ? "This discharge passed all four checks."
        : "This discharge missed because " + failures.join(" and ") + ". "}{" "}
      {peak && shape
        ? "The forecast also beat the no-change baseline on both measures."
        : peak
          ? "The forecast beat the no-change baseline only on peak error."
          : shape
            ? "The forecast beat the no-change baseline only on profile RMSE."
            : "Repeating the previous profile did as well or better on both measures."}
    </p>
  );
}

function Native({ m, proof }: { m: Extension; proof: Plugin }) {
  const url = "https://github.com/" + m.repo;
  const stages = [proof.development, proof.forecast];
  const worst = Math.max(...stages.map((s) => s.maxError)),
    balance = Math.max(...stages.map((s) => s.balance));
  return (
    <section className="panel stack">
      <span className="meta">
        Native integration · {m.language === "cpp" ? "C++" : "C"}
      </span>
      <h2>{m.name}</h2>
      <p>
        The scientist supplied a driver and a pinned set of source files. The
        runner compiled them twice in isolated, offline containers for each
        batch. Both runs produced identical numerical results.
      </p>
      <p>
        The solver diffuses the six-frame mean across neighbouring radial
        samples with reflecting boundaries
        {m.equation === "leak-neumann" ? " and uniform loss" : ""}. The
        integration time is {m.tau} in grid units. This calculation separates a
        smooth footprint from sharp local features. It has no calibrated
        material transport coefficient.
      </p>
      <div className="fluxstats">
        <div>
          <b>{stages.reduce((n, x) => n + x.count, 0)}</b>
          <span>Profiles</span>
        </div>
        <div>
          <b>{worst.toExponential(1)}</b>
          <span>Max error</span>
        </div>
        <div>
          <b>{balance.toExponential(1)}</b>
          <span>Balance error</span>
        </div>
      </div>
      <p>
        The host checks each output against an independent solution of the same
        discretised equation. It tests a constant profile, a rapidly alternating
        signal, an edge impulse and a cosine mode on three grids.
      </p>
      <table>
        <thead>
          <tr>
            <th>Grid points</th>
            <th>Cosine mode error</th>
          </tr>
        </thead>
        <tbody>
          {proof.forecast.grids.map((x) => (
            <tr key={x.n}>
              <th>{x.n}</th>
              <td>{x.error.toExponential(3)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <details>
        <summary>Driver and build provenance</summary>
        <pre>{m.driver}</pre>
        <pre>
          {proof.image +
            "\n\n" +
            Object.entries(proof.files)
              .map(([k, v]) => k + "  " + v)
              .join("\n")}
        </pre>
      </details>
      <a className="smalllink" href={url + "/tree/" + m.revision}>
        {m.repo} · {m.revision.slice(0, 8)} ↗
      </a>
      <a
        className="smalllink"
        href={url + "/blob/" + m.revision + "/" + m.notice}
      >
        Source licence · {m.license} ↗
      </a>
    </section>
  );
}
function Study({ r }: { r: Report }) {
  const [i, choose] = useState(0),
    p = r.pulses[i],
    a = r.entry,
    gs = r.engines.freegs,
    plant = r.engines.process,
    h = plant.native,
    d = plant.diagnostics;
  const records = (rev: string, folder: string) =>
    "https://raw.githubusercontent.com/stubbi/ignition/" +
    rev +
    "/device/" +
    folder +
    "/" +
    r.id +
    ".json";
  const [filtered, filter] = useState(false);
  const failed = r.pulses.filter((x) => x.status && x.status !== "passed");
  const label =
    a.status === "sealed"
      ? "Awaiting measurements"
      : a.status === "passed"
        ? "All discharges passed"
        : "Cohort did not pass";
  return (
    <>
      <div className="eyebrow">
        <i />
        MAST · {label}
      </div>
      <h1 className="trialtitle">Can we forecast the next ten frames?</h1>
      <p className="lead">
        {a.medians
          ? "The forecast passed " +
            a.passed +
            " of " +
            a.total +
            " unseen discharges. Median absolute peak error was " +
            pct(a.medians.repair.peak) +
            " for the forecast, " +
            pct(a.medians.original.peak) +
            " for the 1D model and " +
            pct(a.medians.persistence.peak) +
            " for a repeat of the last ten frames."
          : "Predictions are public. The independent job will compare them with the next ten infrared frames."}{" "}
        This test uses recent observations of the same pulse to predict heat
        arriving at the outer divertor target.
      </p>
      <div className="columns">
        <article className="stack">
          <section className="panel stack flux" id="device-pulse">
            <div className="inline spread">
              <span className="meta">Outer strike point · AIR</span>
              <select
                aria-label="Select discharge"
                value={i}
                onChange={(e) => choose(+e.target.value)}
              >
                {r.pulses.map((q, j) => (
                  <option value={j} key={q.shot}>
                    MAST {q.shot}
                  </option>
                ))}
              </select>
            </div>
            <h2>Discharge {p.shot}</h2>
            <p>
              History ends at {(p.end * 1000).toFixed(2)} ms.
              {p.times &&
                " The target is the mean from " +
                  (1000 * p.times[0]).toFixed(2) +
                  " to " +
                  (1000 * p.times[9]).toFixed(2) +
                  " ms."}{" "}
            </p>
            <Chart key={i} p={p} />
            <Outcome p={p} />
            {p.zeroScatterBins && (
              <p className="small">
                All ten frames agree at{" "}
                {p.zeroScatterBins.map((j) => p.x[j].toFixed(2)).join(", ")} mm.
                These channels remain in every profile and in the RMSE. The
                discharge cannot pass.
              </p>
            )}
            <p className="small">
              Peak error is signed. RMSE uses MW/m² at every radius. The shaded
              band shows one sample standard deviation over the next ten frames.
              Scaled RMS divides each residual by that local variation, which
              includes changes in the plasma as well as measurement noise.
            </p>
          </section>
          {a.medians && (
            <section className="panel stack">
              <span className="meta">All {a.total} discharges · Medians</span>
              <h2>{label}</h2>
              <div className="fluxstats">
                {[
                  [a.passed, "Passed"],
                  [a.improved, "Beat 1D"],
                  [a.beats, "Beat no change"],
                ].map(([value, name]) => (
                  <div key={name}>
                    <b>
                      {value} / {a.total}
                    </b>
                    <span>{name}</span>
                  </div>
                ))}
              </div>
              <Table data={a.medians} absolute />
              {a.unscorable && (
                <p>
                  Scaled RMS is undefined for {a.unscorable.join(", ")} because
                  some channels have zero variation. This prevents a cohort
                  pass. The dash marks an unavailable metric. All discharges
                  remain in the comparison.
                </p>
              )}
              {r.id === "mast-air-recurrence" &&
                r.pulses.every(
                  (q) =>
                    q.incumbent &&
                    q.challenger &&
                    q.incumbent.every((v, j) => v === q.challenger![j]),
                ) && (
                  <>
                    <h2>The correction left every forecast unchanged</h2>
                    <p>
                      The proposed observer and the prior model returned the
                      same values at all{" "}
                      {r.pulses
                        .reduce((n, q) => n + q.x.length, 0)
                        .toLocaleString("en-US")}{" "}
                      positions. The replay on the earlier shots did not
                      transfer.
                    </p>
                    <p>
                      The largest location errors came in 29639 and 29640. The
                      forecast placed the peak near 870–875 mm. Both measured
                      profiles peaked at 907.33 mm, over 30 mm farther out. A
                      future study could compare these shifts with an
                      independently reconstructed strike point.
                    </p>
                    <p>
                      Four channels in 29641 had a constant value across all ten
                      frames. That discharge also missed the peak limit. In
                      29642 the scaled RMS was 2.002, just over the limit of 2.
                      This concludes the planned test series.
                    </p>
                    <a className="smalllink" href={repo + "/commit/aade3df"}>
                      How zero variation was handled ↗
                    </a>
                  </>
                )}
              {a.beatPrior !== undefined && (
                <p>
                  The selected forecast beat{" "}
                  {r.id === "mast-air-recurrence"
                    ? "the previous thermal model"
                    : r.plugin
                      ? "adaptive memory"
                      : "the first study’s winner"}{" "}
                  on both metrics in {a.beatPrior} of {a.total} shots. The final
                  two rows show that earlier method and the agent’s proposal on
                  these same shots. The lab froze both before opening any test
                  frames.{" "}
                  {a.winner === "agent" &&
                    "The agent won on development data, so its row is identical to the forecast."}
                </p>
              )}
              <p>
                To pass, a forecast must beat the 1D model on both absolute peak
                error and profile RMSE, stay within 20% of the measured peak and
                have scaled RMS at most 2. Every discharge must pass for a
                cohort pass.
              </p>
              <p>
                The no-change comparison repeats the preceding ten-frame mean.
                It tests how much the model adds when the target is already
                being observed. Beating this baseline on both metrics is
                reported separately.
              </p>
            </section>
          )}
          {r.id === "mast-air-thermal" && a.status === "incomplete" && (
            <section className="panel stack">
              <span className="meta">Failure analysis · After scoring</span>
              <h2>One moving peak and one fading signal</h2>
              <p>
                In 29593, the peak moved outward. It went from 1017.87 to
                1021.08 mm in the last two four-frame windows. The forecast
                stayed at 1021.08 mm while the measurement reached 1025.88 mm.
                All five methods missed the scaled RMS limit of 2. The selected
                model scored 2.51.
              </p>
              <p>
                In 29615, the previous ten frames peaked near 0.114 MW/m². The
                next ten averaged to a profile peaking at 0.090 MW/m². The
                forecast of 0.119 MW/m² was 32.7% too high. All five methods
                fell outside the 20% limit.
              </p>
              <p>
                Across all eight discharges, repeating the last ten-frame mean
                gave a lower median peak error and a lower median profile RMSE
                than the selected forecast. A follow-up should test peak motion
                and signal decay separately.
              </p>
              <div className="tabs" style={{ gridTemplateColumns: "1fr 1fr" }}>
                {[29593, 29615].map((n) => (
                  <button
                    key={n}
                    onClick={() => {
                      choose(r.pulses.findIndex((x) => x.shot === n));
                      document.querySelector(".device .flux")?.scrollIntoView();
                    }}
                  >
                    Inspect {n}
                  </button>
                ))}
              </div>
            </section>
          )}
          <section className="panel stack">
            <span className="meta">
              Development · {r.model.folds.length} discharges
            </span>
            <h2>
              {r.id === "mast-air-recurrence" && a.winner === "agent"
                ? "Background recurrence"
                : models[a.winner]}{" "}
              won on development data
            </h2>
            <p>
              The calibrated 1D model spreads heat from a fitted source. The 2D
              model also accounts for conduction and losses. Both use a surface
              coordinate calibrated on past frames.
            </p>
            {r.id === "mast-air-recurrence" && (
              <>
                <h2>Does the background repeat?</h2>
                <p>
                  In the previous test one peak moved outward and a second one
                  faded. We tested whether some of the error came from the whole
                  profile rising and falling together.
                </p>
                <p>
                  The proposed correction looks for a repeating pattern in the
                  median across all radii. It acts only when a delay of 21
                  frames has strong support in recent readings. It also checks
                  for a weak, stationary peak that is fading. Otherwise the
                  forecast starts from the previous thermal model.
                </p>
                <p>
                  This correction passed all eight previous discharges in replay
                  after we saw their measurements. That result helped design the
                  study. Only the next eight discharges count toward this test.
                </p>
                <a className="smalllink" href="#device/mast-air-thermal">
                  Inspect the two original misses <ChevronRight />
                </a>
                <a
                  className="smalllink"
                  href={repo + "/blob/db0a4b1/lab/device/PROTOCOL.md"}
                >
                  Read the preregistered stopping rule ↗
                </a>
              </>
            )}
            {a.winner === "thermal" && (
              <p>
                The winning method estimates how much of a sharp local signal
                survives diffusion. It uses the difference between the observed
                and diffused profiles to decide where to follow a short-term
                trend. The broader heat footprint starts from the
                adaptive-memory estimate.
              </p>
            )}
            {a.winner === "coherent" && (
              <p>
                The winning statistical forecast uses the last six frames to
                track a moving heat footprint and 12 frames to estimate its
                peak. If nearby readings disagree, it places more weight on a
                16-frame estimate. A large fluctuation near the peak reduces the
                trend correction. This method uses the camera history directly.
              </p>
            )}
            {a.winner === "assimilation" && (
              <p>
                The winning method corrects the 2D profile using the average
                discrepancy over 16 frames. A short-term trend carries more
                weight where it rises above recent fluctuations. Most of the
                signal comes from recent observations.
              </p>
            )}
            <p>
              Each candidate had access to 32 past frames. The selection loss
              adds absolute fractional peak error to profile RMSE divided by the
              measured peak, averaged over development shots. Lower is better.
              Baselines are listed for comparison.
            </p>
            <details>
              <summary>Compare candidate losses</summary>
              <table>
                <tbody>
                  {Object.entries(r.model.losses)
                    .sort((a, b) => a[1] - b[1])
                    .map(([k, v]) => (
                      <tr key={k}>
                        <th scope="row">{models[k]}</th>
                        <td>{v.toFixed(4)}</td>
                      </tr>
                    ))}
                </tbody>
              </table>
              <p>
                Development only · {r.model.folds.map((f) => f.shot).join(", ")}
              </p>
            </details>
            <details>
              <summary>Agent hypothesis and review</summary>
              <p>{r.plan.hypothesis}</p>
              <p>{r.plan.limitations}</p>
              <h3>Reviewer’s challenge</h3>
              <p>{r.audit.objection}</p>
              <p>{r.audit.next}</p>
            </details>
            <details>
              <summary>Inspect the agent’s adapter and bindings</summary>
              {Object.entries(r.plan.adapter).map(([k, v]) => (
                <div key={k}>
                  <p>AIR · {k}</p>
                  <pre>{v}</pre>
                </div>
              ))}
              {r.plan.engines.map((e) => (
                <div key={e.name}>
                  <p>
                    {e.name} · {e.quantity} ({e.unit})
                  </p>
                  <pre>{e.configure}</pre>
                  <pre>{e.reduce}</pre>
                </div>
              ))}
              <p>Candidate forecast</p>
              <pre>{r.plan.observer}</pre>
            </details>
          </section>
          {r.plugin && r.plan.native && (
            <Native m={r.plan.native} proof={r.plugin} />
          )}
          <Equilibrium g={gs} />
          <section className="panel stack">
            <span className="meta">UKAEA PROCESS · Reference plant</span>
            <h2>How much power stays in the plant?</h2>
            <p>
              The integrated systems model evaluated a published large tokamak
              example once. The electrical balance closes arithmetically. The
              model logged <b>{d.errors} errors</b>. This run cannot establish a
              viable design or predict the performance of MAST.
            </p>
            <div className="fluxstats">
              {[
                [h.grossMW, "Gross"],
                [h.recircMW, "Recirculated"],
                [h.netMW, "Net"],
              ].map(([v, k]) => (
                <div key={k}>
                  <b>{Number(v).toFixed(1)}</b>
                  <span>{k} MW</span>
                </div>
              ))}
            </div>
            {plant.value.observable === "fraction" && (
              <p>
                The agent calculated a recirculated fraction of{" "}
                {pct(plant.value.value)}. Dividing internal demand by gross
                power agrees with subtracting the net fraction from one.
              </p>
            )}
            <details>
              <summary>Read solver diagnostics</summary>
              <pre>
                {[...d.messages, ...d.numeric].join("\n\n") ||
                  "No native warnings recorded."}
              </pre>
            </details>
            <a
              className="link"
              href={"https://github.com/ukaea/PROCESS/tree/" + plant.revision}
            >
              PROCESS source ↗
            </a>
          </section>
        </article>
        <aside className="stack">
          <section className="panel stack">
            <div className="inline spread">
              <h2>Discharge log</h2>
              {failed.length > 0 && (
                <button
                  className="link"
                  aria-pressed={filtered}
                  onClick={() => filter(!filtered)}
                >
                  {filtered ? "Show all" : "Only misses"}
                </button>
              )}
            </div>
            <div className="pulse-list">
              <div>
                <span>Shot</span>
                <span>Peak error</span>
                <span>Scaled RMS</span>
              </div>
              {r.pulses.map((q, j) =>
                filtered && q.status === "passed" ? null : (
                  <button
                    key={q.shot}
                    aria-pressed={i === j}
                    aria-label={
                      "Show discharge " + q.shot + ", " + (q.status || "sealed")
                    }
                    onClick={() => {
                      choose(j);
                      document
                        .getElementById("device-pulse")
                        ?.scrollIntoView({ block: "start" });
                    }}
                  >
                    <span>
                      <i
                        className={
                          q.status === "passed"
                            ? "pass"
                            : q.status
                              ? "miss"
                              : ""
                        }
                      />
                      {q.shot}
                    </span>
                    <span>{q.stats ? pct(q.stats.repair.peakError) : "—"}</span>
                    <span>
                      {q.stats ? scaled(q.stats.repair.weightedRms) : "—"}
                    </span>
                  </button>
                ),
              )}
            </div>
            {a.medians && (
              <div className="small">
                <i className="pass" />
                Pass &nbsp; <i className="miss" />
                Miss · Select a row to compare profiles
              </div>
            )}
          </section>
          <PeakLink />
          {index && index.records.length > 1 && (
            <section className="panel stack">
              <h2>Compare cohorts</h2>
              {index.records.map((e) => (
                <a className="smalllink" key={e.id} href={href(e.id)}>
                  {e.id === r.id ? "Current · " : ""}
                  {models[e.winner]} · {status(e)} <ChevronRight />
                </a>
              ))}
              <p>
                Each cohort uses different discharges. Only comparisons on the
                same measurements isolate a change in the model.
              </p>
            </section>
          )}
          <section className="panel stack">
            <h2>What this tests</h2>
            <p>
              Each discharge comes from an experimental archive. The lab
              committed its forecasts to GitHub before retrieving the next time
              block. The test measures short-term prediction with access to the
              pulse history.
            </p>
            <p>
              FreeGS and PROCESS run as separate reference calculations. Neither
              supplies the heat forecast. The original 37% miss on TCV involved
              a different quantity, parallel heat flux after magnetic field
              reversal. That question remains open.
            </p>
            <a className="smalllink" href="#validation">
              TCV field reversal <ChevronRight />
            </a>
            <a className="smalllink" href="#problem/P5">
              P5 · Exhaust heat <ChevronRight />
            </a>
          </section>
          <section className="panel stack">
            <h2>Reproduce the study</h2>
            <p>
              {r.credit} The runner converts radius to millimetres and averages
              target frames. Derived profiles share the source licence.
            </p>
            <a
              className="smalllink"
              href="https://ukaea.github.io/fair-mast/index.html"
            >
              FAIR-MAST archive ↗
            </a>
            <a className="smalllink" href={r.license}>
              CC BY-SA 4.0 ↗
            </a>
            <a
              className="smalllink"
              href={repo + "/tree/" + r.code + "/lab/device"}
            >
              Study code and protocol ↗
            </a>
            <a className="smalllink" href={records(r.sealed, "locks")}>
              Frozen predictions · JSON ↗
            </a>
            {r.scoreRun && (
              <a className="smalllink" href={records(r.revision, "scores")}>
                Observations and scores · JSON ↗
              </a>
            )}
            <a className="smalllink" href={repo + "/actions/runs/" + a.run}>
              Forecast run ↗
            </a>
            {r.scoreRun && r.scoreRun !== a.run && (
              <a
                className="smalllink"
                href={repo + "/actions/runs/" + r.scoreRun}
              >
                Scoring run ↗
              </a>
            )}
            <a className="smalllink" href={"/api/device/" + r.id + ".json"}>
              Report data · JSON ↗
            </a>
          </section>
        </aside>
      </div>
    </>
  );
}
function Load({ a }: { a: Entry }) {
  const [record, show] = useState<Report>(),
    [error, fail] = useState(false);
  useEffect(() => {
    const ctrl = new AbortController();
    fetch("/api/device/" + a.id + ".json?rev=" + index?.revision, {
      signal: ctrl.signal,
    })
      .then((response) => {
        if (!response.ok) throw Error();
        return response.json();
      })
      .then((data) => {
        if (data.id !== a.id || data.entry.status !== a.status) throw Error();
        show(data);
      })
      .catch(() => {
        if (!ctrl.signal.aborted) fail(true);
      });
    return () => ctrl.abort();
  }, [a]);
  return record ? (
    <Study r={record} />
  ) : error ? (
    <p>
      Unable to load the report.{" "}
      <a className="link" href={repo + "/tree/lab-publications/device"}>
        View evidence on GitHub ↗
      </a>
    </p>
  ) : (
    <p>Loading predictions and measurements…</p>
  );
}
export function Device({ id }: { id?: string }) {
  const a = index?.records.find((q) => q.id === id);
  return (
    <div className="shell sub discovery validation device">
      <div className="crumb">
        <a href="#discovery">Research priorities</a>
        <ChevronRight size={16} />
        <a href="#device">Device lab</a>
      </div>
      {id === "peak" ? (
        <Peak />
      ) : a ? (
        <Load key={a.id} a={a} />
      ) : (
        <>
          <h1 className="trialtitle">
            Device lab<span>.</span>
          </h1>
          <p className="lead">
            Agents write data adapters and connect physics models. An
            independent review comes before the run. The lab publishes the
            forecasts before opening the test observations.
          </p>
          <div className="columns">
            <article className="stack">
              {id && <p>Unknown device study.</p>}
              {index?.records.map((e) => (
                <a
                  className="panel stack studylink"
                  key={e.id}
                  href={href(e.id)}
                >
                  <span className="meta">MAST · {status(e)}</span>
                  <h2>{e.title}</h2>
                  <strong>
                    Inspect study <ChevronRight />
                  </strong>
                </a>
              ))}
              <PeakLink />
              {index?.queue.map((q) => (
                <a
                  className="panel stack studylink"
                  key={q.id}
                  href={
                    q.failure
                      ? repo + "/actions/runs/" + q.failure.run
                      : repo +
                        "/blob/lab-publications/device/plans/" +
                        q.id +
                        ".json"
                  }
                >
                  <span className="meta">
                    {q.failure
                      ? "Forecast stopped · " + q.failure.reason
                      : q.verdict === "review"
                        ? "Awaiting review"
                        : q.verdict === "return"
                          ? "Returned"
                          : "Queued"}
                  </span>
                  <h2>{q.title}</h2>
                  <p>
                    {q.shots.length} discharges
                    {q.failure ? " · Read the run log ↗" : ""}
                  </p>
                </a>
              ))}
            </article>
            <aside className="panel stack">
              <h2>{index?.available || 0} candidate discharges</h2>
              <p>
                The inventory uses UKAEA FAIR-MAST metadata only. The runner
                checks measurements after a plan is approved. A compatible
                header alone cannot guarantee usable data.
              </p>
              <a className="smalllink" href="/api/device.json">
                Candidate metadata ↗
              </a>
              <a className="smalllink" href={index?.protocol}>
                Study protocol ↗
              </a>
              <a
                className="smalllink"
                href={repo + "/actions/workflows/device.yml"}
              >
                Execution history ↗
              </a>
            </aside>
          </div>
        </>
      )}
    </div>
  );
}
