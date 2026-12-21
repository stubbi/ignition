import { useState } from "react";
import { repo } from "../lib/journal";

type Direction = "forward" | "reversed";
type Profile = {
  rows: [number, number, number][];
  url: string;
  excluded: number[];
};
export type Profiles = {
  fields: Record<Direction, Profile>;
  credit: string;
  license: string;
  paper: string;
};
export type Plan = {
  train: Direction;
  fit: string;
  shiftMm: number;
  decayRatio: number;
  spreadRatio: number;
};
type Run = {
  checks: {
    gridDelta: number;
    kernelDelta: number;
    massDrift: number;
    ok: boolean;
  };
  metrics: {
    weightedRms: number;
    within: number;
    peakMeasured: number;
    peakPredicted: number;
    peakError: number;
    rmse: number;
  };
  params: {
    decayMm: number;
    spreadMm: number;
    centerMm: number;
    amplitude: number;
    background: number;
  };
  values: number[];
};
const variants = {
  prediction: "Transfer",
  calibration: "Calibration",
  baseline: "Unchanged",
  stress: "Stress test",
};
type View = keyof typeof variants;
export type Evidence = Record<View, Run> & {
  train: Direction;
  test: Direction;
  sha256: string;
};
const num = (x: number) => x.toFixed(2);
const pct = (x: number) => (x * 100).toFixed(1) + "%";
const error = (x: number) => (x * 100).toPrecision(3) + "%";

function Chart({ field, run }: { field: Profile; run: Run }) {
  const rows = field.rows;
  const peak = rows.reduce((i, r, j) => (r[1] > rows[i][1] ? j : i), 0);
  const [idx, select] = useState(peak);
  const [x, y, e] = rows[idx];
  const pred = run.values;
  const max = Math.ceil(Math.max(6, ...rows.map((r) => r[1] + r[2]), ...pred));
  const X = (x: number) => 43 + (x + 30) * 7.9;
  const Y = (y: number) => 243 - (214 * y) / max;
  const text =
    "TCV data with reported errors and the numerical prediction. Peak of " +
    num(run.metrics.peakMeasured) +
    " measured versus " +
    num(run.metrics.peakPredicted) +
    " simulated MW per square metre.";
  return (
    <div className="fluxplot">
      <div className="small fluxkey">
        <span>● TCV ± reported error</span>
        <span>━ Simulation</span>
      </div>
      <svg
        role="img"
        aria-label={text}
        viewBox="0 0 620 312"
        onPointerMove={(evt) => {
          const at =
            (((evt.clientX - evt.currentTarget.getBoundingClientRect().left) *
              620) /
              evt.currentTarget.getBoundingClientRect().width -
              43) /
              7.9 -
            30;
          select(
            rows.reduce(
              (i, r, j) =>
                Math.abs(r[0] - at) < Math.abs(rows[i][0] - at) ? j : i,
              0,
            ),
          );
        }}
      >
        <text x="43" y="16">
          Parallel heat flux (MW/m²)
        </text>
        {Array.from({ length: Math.floor(max / 2) + 1 }, (_, i) => i * 2).map(
          (y) => (
            <g key={y}>
              <path d={"M43 " + Y(y) + "h553"} stroke="var(--line)" />
              <text x="29" y={Y(y) + 5} textAnchor="end">
                {y}
              </text>
            </g>
          ),
        )}
        {[-30, -20, -10, 0, 10, 20, 30, 40].map((x) => (
          <text key={x} x={X(x)} y="267" textAnchor="middle">
            {x}
          </text>
        ))}
        <text x="320" y="303" textAnchor="middle">
          Distance from the separatrix (mm)
        </text>
        <path
          d={"M" + X(0) + " 29V243"}
          stroke="var(--faint)"
          strokeDasharray="4 5"
        />
        {rows.map(([x, y, e], i) => (
          <g key={i}>
            <line
              x1={X(x)}
              x2={X(x)}
              y1={Y(y - e)}
              y2={Y(y + e)}
              stroke="var(--green)"
              strokeOpacity=".56"
              strokeWidth="1.5"
            />
            <circle cx={X(x)} cy={Y(y)} fill="var(--green)" r="2.6" />
          </g>
        ))}
        <polyline
          fill="none"
          stroke="var(--hot)"
          strokeWidth="3"
          points={rows.map(([x], i) => X(x) + "," + Y(pred[i])).join(" ")}
        />
        <line
          x1={X(x)}
          x2={X(x)}
          y1={29}
          y2={243}
          stroke="white"
          opacity=".6"
        />
        <circle
          r="5"
          cx={X(x)}
          cy={Y(y)}
          fill="var(--green)"
          stroke="var(--bg)"
        />
        <circle
          r="5"
          cx={X(x)}
          cy={Y(pred[idx])}
          fill="var(--hot)"
          stroke="var(--bg)"
        />
      </svg>
      <input
        type="range"
        min="0"
        max={rows.length - 1}
        aria-label="Inspect measurement"
        aria-valuetext={num(x) + " mm"}
        value={idx}
        onChange={(ev) => select(+ev.target.value)}
      />
      <div className="inputpanel">
        <h3>
          {num(x)} mm · Point {idx + 1} of {rows.length}
        </h3>
        <div>
          Measured
          <code>
            {num(y)} ± {num(e)} MW/m²
          </code>
        </div>
        <div>
          Simulated<code>{num(pred[idx])} MW/m²</code>
        </div>
        <div>
          Difference<code>{num(pred[idx] - y)} MW/m²</code>
        </div>
        <button className="link" onClick={() => select(peak)}>
          Inspect measured peak
        </button>
      </div>
    </div>
  );
}

export function Transfer({
  data,
  plan,
  evidence,
  stress,
  code,
}: {
  data: Profiles;
  plan: Plan;
  evidence?: Evidence | null;
  stress?: number | null;
  code: string;
}) {
  const [view, set] = useState<View>("prediction");
  const field =
    view === "calibration"
      ? plan.train
      : plan.train === "forward"
        ? "reversed"
        : "forward";
  const profile = data.fields[field],
    run = evidence?.[view];
  const p = run?.params,
    m = run?.metrics,
    c = run?.checks;
  return (
    <section className="panel stack flux">
      <span className="meta">TCV-X21 · Outer divertor</span>
      <h2>Does the heat footprint transfer?</h2>
      <p>
        The solver spreads heat across magnetic field lines. It fits the{" "}
        {plan.train} field profile, then predicts the opposite direction without
        refitting. The camera data show where the heat concentrates.
      </p>
      {run && p && m && c && (
        <>
          <div className="tabs">
            {(Object.keys(variants) as View[]).map((k) => (
              <button
                key={k}
                className={view === k ? "sel" : ""}
                aria-pressed={view === k}
                onClick={() => set(k)}
              >
                {variants[k]}
              </button>
            ))}
          </div>
          <h3>
            {field === "forward" ? "Forward" : "Reversed"} field ·{" "}
            {profile.rows.length} points
          </h3>
          <p className="small">
            {view === "stress"
              ? "Reviewer’s additional shift of " + stress + " mm."
              : view === "baseline"
                ? "The fitted parameters are unchanged."
                : view === "calibration"
                  ? "Only these measurements were used for fitting."
                  : "The proposed transfer uses the parameters declared before the hosted run."}
          </p>
          <div className="fluxstats">
            {[
              ["Peak error", pct(m.peakError)],
              ["Scaled RMS", num(m.weightedRms)],
              ["Within error", m.within + " / " + profile.rows.length],
            ].map(([k, v]) => (
              <div key={k}>
                <span>{k}</span>
                <b>{v}</b>
              </div>
            ))}
          </div>
          <Chart field={profile} run={run} key={view} />
          <p className="small">
            The sampled peak is {num(m.peakPredicted)} MW/m² in the simulation
            and {num(m.peakMeasured)} MW/m² in the measurements. The lab
            requires a peak error within 20% and a root mean square error of at
            most 2 after dividing each residual by its reported uncertainty.
          </p>
          <details className="formalbox">
            <summary>
              {c.ok ? "Numerical checks passed" : "Numerical checks failed"}
            </summary>
            <p>
              The finite-volume solver used 0.10 and 0.05 mm cells. Refinement
              changed the profile by {error(c.gridDelta)} of the reference peak.
              The fine grid differed from the analytical heat kernel by{" "}
              {error(c.kernelDelta)}.
            </p>
            <p>
              Decay length {num(p.decayMm)} mm · spreading width{" "}
              {num(p.spreadMm)} mm · centre {num(p.centerMm)} mm · RMSE{" "}
              {num(m.rmse)} MW/m².
            </p>
            <a
              className="link"
              href={repo + "/blob/" + code + "/lab/discovery/transport.py"}
            >
              Inspect the solver
            </a>
          </details>
        </>
      )}
      <details className="formalbox">
        <summary>Simulation plan and data</summary>
        <p>
          Fit weighting · {plan.fit}. Shift {plan.shiftMm} mm. Decay length ×
          {plan.decayRatio}. Spreading width ×{plan.spreadRatio}.{" "}
          {stress != null ? "Additional stress shift " + stress + " mm." : ""}
        </p>
        <p>
          Both public profiles were available to the researchers. This
          retrospective comparison tests a reduced diffusion model. The reported
          errors can be correlated. The measured quantity is inferred parallel
          heat flux on a tokamak, so this test cannot qualify stellarator
          plates.
        </p>
        <p>{data.credit}</p>
        <div className="actions">
          <a className="link" href={data.paper}>
            Paper
          </a>
          <a className="link" href={data.license}>
            CC BY 4.0
          </a>
          <a className="link" href={"/api/tcv-profiles.json"}>
            Data and errors
          </a>
          <a className="link" href={data.fields.forward.url}>
            Forward NetCDF
          </a>
          <a className="link" href={data.fields.reversed.url}>
            Reversed NetCDF
          </a>
          <a
            className="link"
            href={repo + "/blob/" + code + "/lab/discovery/tcv/README.md"}
          >
            Methods
          </a>
        </div>
      </details>
    </section>
  );
}
