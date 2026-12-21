import { useEffect, useState } from "react";
import { ChevronRight } from "lucide-react";
import { repo } from "../lib/journal";
type Row = {
  shot: number;
  fluxPeak: number;
  channels: number;
  rank: number;
  saturationSamples: number;
  saturated: number;
  temperaturePeak: number;
  peakRadius: number;
  baseline: number;
  hot: number;
  flux: number;
  start: number;
  end: number;
  local: number[][];
  study: string;
};
type Study = { rows: Row[]; reference: string; license: string };
export function PeakLink() {
  return (
    <a className="panel stack studylink" href="#device/peak">
      <span className="meta">Camera investigation · 32 shots</span>
      <h2>Why does the same radius light up?</h2>
      <p>
        Compare the temperature before heating with the infrared profile at
        998.65 mm.
      </p>
      <strong>
        Inspect the signal <ChevronRight size={16} />
      </strong>
    </a>
  );
}
function Plot({ row: r }: { row: Row }) {
  const [temp, set] = useState(true);
  const local = r.local,
    series = temp ? [2, 3] : [1],
    values = local.flatMap((v) => series.map((i) => v[i]));
  const max = Math.max(...values),
    min = Math.min(...values);
  const high = max + (max - min) * 0.09 + 0.001,
    low = min - (max - min) * 0.09 - 0.001;
  const X = (i: number) => 80 + i * 42,
    Y = (x: number) => 260 - (224 * (x - low)) / (high - low);
  return (
    <div className="fluxplot">
      <div className="small fluxkey">
        {temp ? (
          <>
            <span>━ Before time zero</span>
            <span>━ Test window</span>
          </>
        ) : (
          <span>━ Surface heat flux</span>
        )}
      </div>
      <svg
        viewBox="0 0 640 325"
        role="img"
        aria-label={
          (temp ? "Temperature" : "Heat flux") +
          " near 998.65 millimetres on MAST " +
          r.shot
        }
      >
        <text x="78" y="21">
          {temp ? "°C" : "MW/m²"}
        </text>
        <text x="332" y="21" textAnchor="middle">
          Bin 124
        </text>
        <rect
          x={X(6) - 18}
          y="35"
          width="36"
          height="225"
          fill="var(--hot)"
          opacity=".085"
        />
        {[0, 1, 2, 3, 4].map((i) => {
          const v = low + ((high - low) * i) / 4;
          return (
            <g key={i}>
              <path d={"M80 " + Y(v) + "H584"} stroke="var(--line)" />
              <text x="69" y={Y(v) + 5} textAnchor="end">
                {v.toFixed(temp ? 1 : 2)}
              </text>
              <text x={X(i * 3)} y="284" textAnchor="middle">
                {local[i * 3][0].toFixed(1)}
              </text>
            </g>
          );
        })}
        {series.map((j) => (
          <g key={j} stroke={j === 2 ? "var(--hot)" : "var(--green)"}>
            <polyline
              fill="none"
              strokeWidth="2.5"
              points={local.map((p, i) => X(i) + "," + Y(p[j])).join(" ")}
            />
            {local.map((p, i) => (
              <circle
                cx={X(i)}
                cy={Y(p[j])}
                key={i}
                r={i === 6 ? 6 : 3}
                fill="var(--panel)"
                strokeWidth="2.7"
              />
            ))}
          </g>
        ))}
        <text x="332" y="319" textAnchor="middle">
          Target radius (mm)
        </text>
      </svg>
      <div className="tabs" style={{ gridTemplateColumns: "1fr 1fr" }}>
        {["Temperature", "Heat flux"].map((s, i) => (
          <button
            key={i}
            onClick={() => set(i === 0)}
            aria-pressed={temp === (i === 0)}
            className={temp === (i === 0) ? "sel" : ""}
          >
            {s}
          </button>
        ))}
      </div>
    </div>
  );
}
function Replication({ rows }: { rows: Row[] }) {
  const all = rows.filter((v) => v.study === "mast-air-thermal");
  function median(key: "hot" | "baseline") {
    const series = all.map((v) => v[key]).sort((a, b) => a - b);
    return (series[3] + series[4]) / 2;
  }
  const baseline = median("baseline"),
    hot = median("hot");
  return (
    <section className="panel stack">
      <span className="meta">Third cohort · Separate test</span>
      <h2>
        {Math.abs(baseline) < 1 && hot > 5
          ? "The local signal recurred"
          : "The new data challenged the pattern"}
      </h2>
      <p>
        Before inspecting these eight discharges, we predicted a median local
        temperature difference within 1 °C of zero before the pulse and above 5
        °C during heating. The observed medians were {baseline.toFixed(2)} °C
        and {hot.toFixed(2)} °C. This test has no effect on the forecast score.
      </p>
      <div className="fluxstats">
        {[
          [all.filter((r) => r.rank === 1).length, "Top contrast"],
          [all.filter((r) => r.fluxPeak === 124).length, "Flux peak"],
          [all.filter((r) => r.hot > 5).length, "Above 5 °C"],
        ].map(([n, k]) => (
          <div key={k}>
            <b>{n} / 8</b>
            <span>{k}</span>
          </div>
        ))}
      </div>
      <p>
        The first count compares bin 124 with every other interior channel by
        temperature difference from its neighbours. The second counts how often
        the maximum heat flux occurred there. Of{" "}
        {all.reduce((a, r) => a + r.saturationSamples, 0)} saturation readings
        in these windows, {all.reduce((a, r) => a + r.saturated, 0)} were
        positive.
      </p>
      <p>
        Only shots 29593 and 29625 exceeded 5 °C. These were also the only two
        where the adjacent channels warmed by over 10 °C on average. In the
        other six, the neighbours warmed by at most 4.1 °C. We found this
        association after scoring. It suggests that local heating matters, and
        leaves the physical cause open.
      </p>
      <a
        className="smalllink"
        href={repo + "/blob/e4d356d/lab/device/REPLICATION.md"}
      >
        Read the prediction ↗
      </a>
      <a className="smalllink" href="#device/mast-air-thermal">
        Compare the eight forecasts <ChevronRight />
      </a>
    </section>
  );
}
function Results({ s }: { s: Study }) {
  const [shot, pick] = useState(29581),
    row = s.rows.find((r) => r.shot === shot)!;
  return (
    <div className="columns">
      <article className="stack">
        <section className="panel stack flux" id="peak-chart">
          <div className="inline spread">
            <h2>Discharge {row.shot}</h2>
            <select
              aria-label="Select camera discharge"
              value={shot}
              onChange={(e) => pick(+e.target.value)}
            >
              {s.rows.map((r) => (
                <option key={r.shot} value={r.shot}>
                  MAST {r.shot}
                </option>
              ))}
            </select>
          </div>
          <p>
            The heat profile peaked at {row.peakRadius.toFixed(2)} mm. The graph
            zooms in on 13 channels centred at 998.65 mm, even when the peak
            lies elsewhere.
          </p>
          <Plot row={row} />
          <div className="fluxstats">
            {[
              [row.baseline.toFixed(2) + "°", "Before zero"],
              [row.hot.toFixed(2) + "°", "Test window"],
              [row.flux.toFixed(3), "Flux · MW/m²"],
            ].map(([v, k]) => (
              <div key={k}>
                <b>{v}</b>
                <span>{k}</span>
              </div>
            ))}
          </div>
          <p className="small">
            Each number measures the centre channel minus the average of its two
            immediate neighbours. The first 32 complete frames before zero set
            the baseline. The ten test frames span{" "}
            {(row.start * 1000).toFixed(2)} to {(row.end * 1000).toFixed(2)} ms.
            Temperature differences are in °C. During the test window, this
            channel ranked {row.rank} of {row.channels} by local temperature
            difference.
          </p>
          <a className="smalllink" href={"#device/" + row.study}>
            Open the original forecast <ChevronRight />
          </a>
        </section>
        <Replication rows={s.rows} />
        <section className="panel stack">
          <span className="meta">First 24 discharges · After scoring</span>
          <h2>The local spike survives a moving peak</h2>
          <p>
            The temperature difference at bin 124 rose from a median of −0.03 °C
            before time zero to +11.05 °C during the test windows. In 11 of the
            15 shots whose highest heat flux fell elsewhere, this channel still
            exceeded its neighbours by more than 5 °C.
          </p>
          <p>
            The radial coordinate agrees with AIR’s separate radius vector. No
            positive saturation count appears in the 217 available samples
            during the windows. The contrast is visible in the temperature
            profile used to derive heat flux, which weakens explanations based
            on a constant offset or the heat-flux calculation alone.
          </p>
          <p>
            Temperature and heat flux come from the same camera. The AIT view in
            the second study was 1.825 m above the midplane. AIR was 1.825 m
            below it. The two cameras cannot independently confirm a feature on
            the same tile.
          </p>
        </section>
        <section className="panel stack">
          <h2>What would distinguish the causes?</h2>
          <p>
            A surface feature such as local deposition or emissivity could heat
            or appear brighter than its surroundings. The response could also
            depend on a particular camera channel. A second calibrated view of
            the same lower target, or a shift in the camera mapping, would tell
            us whether the spike follows the surface or the detector.
          </p>
          <p>
            Earlier MAST experiments found that dust and hot spots on the lower
            outer target could affect infrared measurements. Simultaneous images
            at two wavelengths would test that explanation here.
          </p>
          <a
            className="smalllink"
            href="https://scientific-publications.ukaea.uk/wp-content/uploads/Published/PPCFVOL52p095005.pdf"
          >
            De Temmerman et al. · Two-camera comparison ↗
          </a>
          <p>
            A published MAST image for a different discharge marks a tile gap
            near 1.05 m. That location alone cannot explain this channel at
            0.999 m. All profiles retain their original signed values.
          </p>
          <a className="smalllink" href={s.reference}>
            Thornton et al. · Figure 3 ↗
          </a>
          <a
            className="smalllink"
            href="https://ukaea.github.io/fair-mast/index.html"
          >
            UKAEA FAIR-MAST · Level 1 AIR and AIT ↗
          </a>
          <a className="smalllink" href={s.license}>
            Adapted observations · CC BY-SA 4.0 ↗
          </a>
          <a className="smalllink" href="/api/mast-peak.json">
            Data and source hashes ↗
          </a>
          <a
            className="smalllink"
            href={repo + "/blob/main/lab/device/diagnosis.py"}
          >
            Reproduce the comparison ↗
          </a>
        </section>
      </article>
      <aside className="panel stack">
        <h2>All 32 discharges</h2>
        <p>
          Orange marks a heat maximum at bin 124. Select a shot to inspect the
          local signal.
        </p>
        <p className="small">The third cohort begins with shot 29593.</p>
        <div className="pulse-list">
          <div>
            <span>Shot</span>
            <span>Peak mm</span>
            <span>Local Δ°C</span>
          </div>
          {s.rows.map((r) => (
            <button
              key={r.shot}
              aria-pressed={r.shot === shot}
              onClick={() => {
                pick(r.shot);
                document.getElementById("peak-chart")?.scrollIntoView();
              }}
            >
              <span>
                <i className={r.fluxPeak === 124 ? "miss" : "pass"} />
                {r.shot}
              </span>
              <span>{r.peakRadius.toFixed(2)}</span>
              <span>{r.hot.toFixed(2)}</span>
            </button>
          ))}
        </div>
      </aside>
    </div>
  );
}
export function Peak() {
  const [data, show] = useState<Study>(),
    [error, fail] = useState(false);
  useEffect(() => {
    const ctrl = new AbortController();
    fetch("/api/mast-peak.json", { signal: ctrl.signal })
      .then((r) => {
        if (!r.ok) throw Error();
        return r.json();
      })
      .then((v) => {
        if (v.rows.length !== 32) throw Error();
        show(v);
      })
      .catch(() => {
        if (!ctrl.signal.aborted) fail(true);
      });
    return () => ctrl.abort();
  }, []);
  return (
    <>
      <div className="eyebrow">
        <i />
        MAST · Camera investigation
      </div>
      <h1 className="trialtitle">Why does the same radius light up?</h1>
      <p className="lead">
        Nine of the first 24 discharges peaked at 998.65 mm. None of the next
        eight did. The temperature spike at that radius was strongest when the
        nearby surface heated up.
      </p>
      {data ? (
        <Results s={data} />
      ) : error ? (
        <p>
          Camera data unavailable.{" "}
          <a className="link" href={repo + "/blob/main/lab/device/peak.json"}>
            Read the archived data ↗
          </a>
        </p>
      ) : (
        <p>Loading camera windows…</p>
      )}
    </>
  );
}
