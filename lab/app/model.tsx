"use client";
import { useEffect, useState, useRef, useMemo } from "react";
import { RotateCcw, Move3d, Download as Save } from "lucide-react";
import seeds from "../content/seeds.json";
import { section, measure, size, exactArea } from "../lib/geometry";
import { original } from "../lib/atlas";
import { Download } from "./ui";
const tau = Math.PI * 2;
export const currentSeeds: typeof seeds =
  (globalThis as any).IGNITION_LAB?.seeds || seeds;
export function Model({
  track = 1,
  fixed = false,
}: {
  track?: number;
  fixed?: boolean;
}) {
  const seed = (fixed ? seeds : currentSeeds)[track],
    b = seed.boundary;
  const [slice, setSlice] = useState(0),
    [angle, setAngle] = useState([-0.55, 0.6]);
  const canvas = useRef<HTMLCanvasElement>(null);
  const points = useMemo(
    () =>
      Array.from({ length: 240 }, (_, k) => {
        const phi = (tau * k) / 240;
        return section(b, phi, 40).map(({ r, z }) => [
          r * Math.cos(phi),
          r * Math.sin(phi),
          z,
        ]);
      }),
    [b],
  );
  const cut = section(b, (tau * slice) / 360, 120);
  const loc = useRef<number[] | null>(null);
  useEffect(() => {
    const el = canvas.current!,
      ctx = el.getContext("2d")!;
    const draw = () => {
      const ratio = Math.min(2, window.devicePixelRatio),
        w = (el.width = el.clientWidth * ratio),
        h = (el.height = el.clientHeight * ratio);
      const c = Math.cos(angle[0]),
        s = Math.sin(angle[0]),
        C = Math.cos(angle[1]),
        S = Math.sin(angle[1]);
      const project = ([x, y, z]: number[]) => [
        x * c - y * s,
        (x * s + y * c) * S - z * C,
        (x * s + y * c) * C + z * S,
      ];
      const grid = points.map((col) => col.map(project)),
        all = grid.flat(),
        m = Math.min(
          w / (2.2 * Math.max(...all.map(([x]) => Math.abs(x)))),
          h / (2.3 * Math.max(...all.map(([, y]) => Math.abs(y)))),
        );
      ctx.translate(w / 2, h / 2);
      ctx.scale(m, m);
      const line = (
        pts: number[][],
        color: string,
        l: number,
        close = false,
        bg = "",
      ) => {
        ctx.beginPath();
        pts.forEach(([x, y]) => ctx.lineTo(x, y));
        if (close) ctx.closePath();
        if (bg) {
          ctx.fillStyle = bg;
          ctx.fill();
        }
        ctx.lineWidth = (l * ratio) / m;
        ctx.strokeStyle = color;
        ctx.stroke();
      };
      const quads = grid.flatMap((col, i) =>
        col.map((p, j) => {
          const next = grid[(i + 1) % grid.length],
            k = (j + 1) % col.length,
            pts = [p, next[j], next[k], col[k]];
          return { pts, depth: pts.reduce((a, t) => a + t[2], 0) / 4, i, j };
        }),
      );
      quads.sort((a, b) => a.depth - b.depth);
      for (const { pts, depth, i, j } of quads) {
        const glow = Math.min(1, 0.48 + depth * 0.31);
        line(
          pts,
          "#582713",
          0.45,
          true,
          "rgb(" +
            [58 + glow * 82, 22 + glow * 30, 10 + glow * 8].join(",") +
            ")",
        );
        line([pts[0], pts[1]], `rgba(255,161,78,${glow})`, 0.82);
        if (i % 4 === 0) line([pts[0], pts[3]], "#ff945d99", 0.65);
      }
      const a = (tau * slice) / 360;
      const sectionLine = section(b, a, 120).map(({ r, z }) =>
        project([r * Math.cos(a), r * Math.sin(a), z]),
      );
      line(sectionLine, "#b1eafa", 2, true, "#85dbff40");
    };
    draw();
    const resize = new ResizeObserver(draw);
    resize.observe(el);
    return () => resize.disconnect();
  }, [points, angle, b, slice]);
  const extent = Math.max(
    ...cut.map(({ r, z }) => Math.max(Math.abs(r - 1), Math.abs(z))),
    0.08,
  );
  return (
    <div className="model">
      <div className="modeltop inline spread">
        <span className="meta">
          P1 / S{track + 1} · {b.n_field_periods} field periods
        </span>
        <button
          className="icon"
          aria-label="Reset camera"
          title="Reset camera"
          onClick={() => {
            setAngle([-0.55, 0.6]);
            setSlice(0);
          }}
        >
          <RotateCcw />
        </button>
      </div>
      <div className="splitmodel">
        <canvas
          ref={canvas}
          aria-label="Rotatable plasma surface. Drag or use arrow keys to rotate."
          tabIndex={0}
          onPointerDown={(e) => {
            e.currentTarget.setPointerCapture(e.pointerId);
            loc.current = [e.clientX, e.clientY, ...angle];
          }}
          onPointerMove={(e) => {
            const a = loc.current;
            if (a)
              setAngle([
                a[2] + (e.clientX - a[0]) * 0.009,
                a[3] + (e.clientY - a[1]) * 0.009,
              ]);
          }}
          onLostPointerCapture={() => (loc.current = null)}
          onKeyDown={(e) => {
            if (e.key.startsWith("Arrow")) {
              e.preventDefault();
              setAngle([
                angle[0] +
                  (e.key === "ArrowRight"
                    ? 0.1
                    : e.key === "ArrowLeft"
                      ? -0.1
                      : 0),
                angle[1] +
                  (e.key === "ArrowDown"
                    ? 0.1
                    : e.key === "ArrowUp"
                      ? -0.1
                      : 0),
              ]);
            }
          }}
        />
        <div className="slice">
          <svg viewBox="-58 -58 116 116" aria-label="Radial cross-section">
            <path
              stroke="#43474b"
              strokeWidth=".6"
              strokeDasharray="2 2"
              d="M-56 0H56 M0 -56V56"
            />
            <polygon
              points={cut
                .map(({ r, z }) =>
                  [((r - 1) * 50) / extent, (-z * 50) / extent].join(","),
                )
                .join(" ")}
              strokeWidth="1.25"
              fill="#8bdcff12"
              stroke="#a9eaff"
            />
          </svg>
          <span>Cross-section</span>
        </div>
      </div>
      <div className="modeltop">
        <label className="inline spread small">
          Slice angle{" "}
          <input
            aria-label="Slice angle"
            type="range"
            min="0"
            max="360"
            value={slice}
            onChange={(e) => setSlice(+e.target.value)}
          />
          <span className="angle">{slice}°</span>
        </label>
        <div className="inline spread small">
          <span className="inline">
            <Move3d />
            Drag to rotate
          </span>
          <a
            className="link"
            href={original + "/s/" + seed.submission}
            target="_blank"
            rel="noreferrer"
          >
            {seed.submission}
          </a>
        </div>
      </div>
    </div>
  );
}
export function Audit({
  onPick,
  pickIndex,
}: {
  onPick?: (i: number, v: number) => void;
  pickIndex?: number;
}) {
  const [values, set] = useState<number[]>([]);
  return (
    <div className="panel stack">
      <div className="meta">P1 to P4 · Geometry check</div>
      <h3>Are we using the same shape?</h3>
      <p>
        The coil team needs an exact target. Compare three cross-sectional areas
        over one repeating segment of the fixed S2 reference hf-81a74b3c90f8. A
        mismatch can reveal a different input file or a Fourier indexing error.
      </p>
      <div className="actions">
        <button
          className="btn primary"
          onClick={() =>
            set(
              [0, 1, 2].map((i) =>
                Math.abs(
                  measure(seeds[1].boundary, i) -
                    exactArea(seeds[1].boundary, i),
                ) < 1e-10
                  ? measure(seeds[1].boundary, i)
                  : Number.NaN,
              ),
            )
          }
        >
          {values.length ? "Recalculate" : "Calculate sections"}
        </button>
        <Download name="s2-boundary" data={seeds[1].boundary}>
          <Save />
          Boundary
        </Download>
      </div>
      {values.length > 0 && (
        <>
          {values.map((v, i) => (
            <div className="inline spread" key={i}>
              <span>
                Section {"ABC"[i]} · {i * 30}°
              </span>
              <code>{v.toFixed(8)}</code>
              {onPick && pickIndex === i && (
                <button
                  className="link"
                  type="button"
                  onClick={() => onPick(i, v)}
                >
                  Use value
                </button>
              )}
            </div>
          ))}
          <p className="small">
            Normalized area units. The slices are at 0°, 30° and 60° in the
            first half-period. The browser integrates 128 samples. It compares
            the result with a separate calculation using Fourier coefficients.
          </p>
          <a className="link" href="#workspace/P4">
            Split the check between three agents
          </a>
          <code>python lab/agent.py section A {values[0].toFixed(8)}</code>
        </>
      )}
      <p className="small">
        A match checks these slices only. Coil spacing, curvature and field
        error remain open.
      </p>
    </div>
  );
}
export function Power() {
  const [vals, change] = useState([500, 35, 125]);
  const [thermal, eff, own] = vals,
    gross = (thermal * eff) / 100,
    net = gross - own;
  return (
    <div className="panel stack">
      <div className="meta">G1 · Illustrative power balance</div>
      <h3>What reaches the grid?</h3>
      <p>
        Turn heat into electricity, then subtract everything the plant uses. Try
        raising the cooling and heating load.
      </p>
      <div className="power">
        <b>{net.toFixed(1)} MW</b>{" "}
        {net < 0
          ? "imported (net deficit)"
          : net === 0
            ? "break-even"
            : "net export"}
      </div>
      {["Heat to turbine", "Conversion efficiency", "All internal loads"].map(
        (l, i) => (
          <label className="slider" key={i}>
            <span className="inline spread">
              {l}
              <strong>
                {vals[i]} {["MW thermal", "%", "MW electric"][i]}
              </strong>
            </span>
            <input
              type="range"
              min={[100, 15, 0][i]}
              max={[1000, 50, 400][i]}
              step={[10, 1, 5][i]}
              value={vals[i]}
              onChange={(e) =>
                change(vals.map((x, k) => (k === i ? +e.target.value : x)))
              }
            />
          </label>
        ),
      )}
      <p className="small">
        {gross.toFixed(1)} MW gross − {own} MW internal = {net.toFixed(1)} MW
        net. These are hypothetical steady-state inputs, independent of the
        plasma leaderboard. Actual export requires metering over time.
      </p>
      <div className="actions">
        <button
          onClick={() => change([500, 35, 125])}
          className="btn secondary"
        >
          <RotateCcw />
          Reset
        </button>
        <Download
          name="power-example"
          data={{
            label: "Hypothetical power balance, no storage",
            thermalMW: thermal,
            efficiencyPercent: eff,
            internalMWe: own,
            netMWe: net,
          }}
        >
          <Save />
          Save scenario
        </Download>
      </div>
    </div>
  );
}
export function Clearance() {
  const seed = seeds[1],
    b = seed.boundary;
  const { meanArea, minorRadius } = useMemo(() => size(b), [b]);
  const [ratio, set] = useState(0.75),
    clearance = minorRadius * ratio;
  const fmt = (v: number) => v.toFixed(5);
  return (
    <div className="panel stack">
      <span className="meta">P4 · Draft constraint</span>
      <h3>How much space do the coils need?</h3>
      <p>
        The spacing rule uses the minor radius, the radius of a circle with the
        plasma’s average cross-sectional area. This boundary gives an area of{" "}
        {fmt(meanArea)} and a radius of {fmt(minorRadius)} in normalized units.
      </p>
      <svg
        viewBox="0 0 420 146"
        role="img"
        aria-label="Illustrative circular cross-section and adjustable coil clearance"
      >
        <defs>
          <radialGradient id="plasma">
            <stop stopColor="#ffba59" />
            <stop offset="1" stopColor="#e65718" stopOpacity=".4" />
          </radialGradient>
        </defs>
        <circle cx="87" cy="73" r="32" fill="url(#plasma)" stroke="#ff8546" />
        <circle
          cx="87"
          cy="73"
          r={32 * (1 + ratio)}
          stroke="#87cafa"
          strokeWidth="3"
          fill="none"
        />
        <path
          d={`M119 73h${32 * ratio} M119 68v10 M${119 + 32 * ratio} 68v10`}
          stroke="white"
        />
        <path d="M88 64L150 26H174" fill="none" stroke="#ff9255" />
        <path
          d={`M${119 + 32 * ratio} 74L167 105H174`}
          fill="none"
          stroke="#8ac9ff"
        />
        <g fontSize="13" fill="#ddd">
          <text x="185" y="30">
            Equivalent plasma radius
          </text>
          <text x="185" y="50" fill="#ff9255">
            {fmt(minorRadius)}
          </text>
          <text x="185" y="88" fill="#8ac9ff">
            {fmt(clearance)}
          </text>
          <text x="185" y="108">
            Minimum coil clearance
          </text>
        </g>
      </svg>
      <label className="slider">
        <span className="inline spread">
          Clearance / minor radius <strong>{ratio.toFixed(2)}</strong>
        </span>
        <input
          aria-label="Clearance ratio"
          type="range"
          min="0.5"
          max="1"
          step=".01"
          value={ratio}
          onChange={(e) => set(+e.target.value)}
        />
      </label>
      <p className="small">
        Try the range in the P4 draft. The radius calculation uses 49 × 50
        samples across the whole surface. The circle illustrates scale only. A
        real coil set still has to clear the twisted surface everywhere.
      </p>
      <Download
        name="P4-clearance-study"
        data={{
          status: "Exploratory normalized spacing, no coil solution",
          source: original + "/problems/P4",
          target: seed,
          meanArea,
          minorRadius,
          ratio,
          minimumClearance: clearance,
        }}
      >
        <Save />
        Export trial constraint
      </Download>
    </div>
  );
}
