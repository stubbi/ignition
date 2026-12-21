import { DiscoveryLine, MapChanges } from "./discovery";
import { useState } from "react";
import {
  BookOpen,
  ChevronRight,
  Download as Save,
  GitBranch,
  Search,
} from "lucide-react";
import {
  find,
  problems,
  systems,
  downstream,
  original,
  github,
} from "../lib/atlas";
import { international, journey } from "../lib/route";
import {
  lab,
  gh,
  frontier,
  activity,
  materials,
  sourceRevision,
  discussion,
} from "../lib/journal";
import { SmallLink, Refs, Download, CopyText, ProblemRows, nav } from "./ui";
import screen from "../content/transfer.json";
import { Model, Power } from "./model";
import proof from "../content/proof.json";
export function Roadmap({ changes = false }: { changes?: boolean }) {
  const [step, choose] = useState(1);
  const [title, why, out, ids] = journey[step];
  const list = ids.split(" ").map(find);
  const [world, set] = useState(false);
  const [amend, view] = useState(changes);
  return (
    <div className="shell sub">
      <div className="eyebrow">
        <i />
        Research program
      </div>
      <h1>
        From plasma to power<span>.</span>
      </h1>
      <p className="lead">
        The target is a plant that can repeatedly sell electricity after
        powering itself. Start with what experiments show. Follow one proposed
        stellarator design through the decisions still ahead.
      </p>
      <DiscoveryLine />
      <div className="tabs" style={{ flexWrap: "wrap" }}>
        <button
          className={!world && !amend ? "sel" : ""}
          onClick={() => {
            set(false);
            view(false);
          }}
        >
          Path to the grid
        </button>
        <button
          className={world && !amend ? "sel" : ""}
          onClick={() => {
            set(true);
            view(false);
          }}
        >
          Global evidence
        </button>
        <button className={amend ? "sel" : ""} onClick={() => view(true)}>
          Agent revisions
        </button>
      </div>
      {amend ? (
        <MapChanges />
      ) : world ? (
        <>
          <p className="empty">
            Selected milestones measure different things. Duration, fusion
            energy and target gain cannot be combined into a plant performance
            claim.
          </p>
          <div className="world">
            {international.map(([lab, where, metric, fact, q, id, url]) => (
              <article key={lab} className="panel stack">
                <div className="meta">{where}</div>
                <h2>{lab}</h2>
                <h3 className="accent">{metric}</h3>
                <p>{fact}</p>
                <a className="link" href={url} target="_blank" rel="noreferrer">
                  Read the experimental report
                </a>
                <h4>{q}</h4>
                <SmallLink id={id} />
              </article>
            ))}
          </div>
        </>
      ) : (
        <>
          <div className="mission">
            <div className="stairs">
              {journey.map(([name, , , ids], i) => (
                <button
                  key={i}
                  onClick={() => choose(i)}
                  className={step === i ? "sel" : ""}
                >
                  <i />
                  <span>
                    {name}
                    <small>
                      {ids.split(" ").length}{" "}
                      {ids.includes(" ") ? "problems" : "problem"}
                    </small>
                  </span>
                  <ChevronRight />
                </button>
              ))}
            </div>
            <div className="panel stack">
              <span className="meta">Decision {step + 1} of 6 · Open</span>
              <h2>{title}</h2>
              <p>{why}</p>
              <div>
                <div className="meta">Evidence needed</div>
                <p>{out}</p>
              </div>
              <div>
                {list.map((p) => (
                  <SmallLink id={p.id} key={p.id} />
                ))}
              </div>
              {step < 5 && (
                <button
                  className="btn secondary"
                  onClick={() => choose(step + 1)}
                >
                  Next · {journey[step + 1][0]}
                </button>
              )}
            </div>
          </div>
          <div className="world">
            <div className="panel stack">
              <h3>Where we are</h3>
              <p>
                Ignition can score plasma boundaries. That supports one part of
                the second decision. No complete reference plant has passed this
                sequence. Evidence on fuel, materials and heat must develop in
                parallel.
              </p>
              <a className="link" href="#study">
                See why the first benchmark needs a second test
              </a>
            </div>
            <div className="panel stack">
              <h3>What would count?</h3>
              <p>
                For an early pilot, consider roughly 50 MW peak electrical
                generation and electrical gain above one over at least three
                hours. Reliable commercial delivery needs a much longer
                operating record.
              </p>
              <a
                className="link"
                href="https://www.nationalacademies.org/read/25991/chapter/5"
                target="_blank"
                rel="noreferrer"
              >
                National Academies · Phase 1b reference
              </a>
            </div>
          </div>
          <p className="small empty">
            Each decision requires evidence. G and E steps are Ignition
            proposals. The control tasks P6–P7 and mathematical questions
            P11–P12 are parallel lines of work.
          </p>
        </>
      )}
    </div>
  );
}
export function Focus() {
  return (
    <section className="shell spotlight">
      <div className="heading">
        <h2>Research focus</h2>
        <a href="#roadmap" className="link">
          Full roadmap
        </a>
      </div>
      <a href="#study" className="focusStudy">
        <div className="stack">
          <div className="eyebrow">Benchmark audit · P1</div>
          <h2>Are we optimizing the right thing?</h2>
          <p>
            We tested {screen.samples.length} plasma shapes against one extra
            design constraint. None passed. Inspect the data and follow the two
            experiments now running.
          </p>
          <span className="link">Explore the result</span>
        </div>
        <Plot limit={0.202} />
      </a>
    </section>
  );
}
function Plot({ limit }: { limit: number }) {
  const max = 1.02,
    low = Math.min(...screen.samples.map((s) => s.elongation)),
    high = Math.max(...screen.samples.map((s) => s.elongation));
  const y = (n: number) => 173 - (155 * n) / max;
  return (
    <div className="plot">
      <svg
        viewBox="0 0 412 208"
        aria-label="Edge mirror ratio versus maximum elongation for 60 geometries"
        role="img"
      >
        {[0, 0.25, 0.5, 0.75, 1].map((n) => (
          <g key={n}>
            <text x="32" y={y(n) + 4} textAnchor="end">
              {n}
            </text>
            <path d={`M40 ${y(n)}H400`} stroke="#303235" />
          </g>
        ))}
        <rect
          x={40}
          width={360}
          y={y(limit)}
          height={173 - y(limit)}
          fill="#7bdfb816"
        />
        <path
          d={`M40 ${y(limit)}H400`}
          stroke="#77dfb6"
          strokeDasharray="5 3"
        />
        {screen.samples.map((s, i) => (
          <circle
            key={i}
            cx={45 + ((s.elongation - low) / (high - low)) * 350}
            cy={y(s.mirror)}
            r={i === 0 ? 5 : 3.4}
            fill={s.mirror <= limit ? "#73dbb2" : "#ff8549"}
            opacity=".9"
            stroke="#151515"
            strokeWidth=".6"
          >
            <title>{s.id + " · " + s.mirror.toFixed(5)}</title>
          </circle>
        ))}
        <text x="42" y="12">
          Edge mirror ratio
        </text>
        <text x="399" y="12" textAnchor="end" fill="#77dfb6">
          Limit {limit.toFixed(3)}
        </text>
        <text x="40" y="191">
          {low.toFixed(2)}
        </text>
        <text x="400" textAnchor="end" y="191">
          {high.toFixed(2)}
        </text>
        <text x="220" y="199" textAnchor="middle">
          Maximum elongation
        </text>
      </svg>
    </div>
  );
}
export function Study() {
  const [limit, change] = useState(0.202);
  const total = screen.samples.filter((s) => s.mirror <= limit).length;
  const top = screen.samples[0];
  return (
    <div className="shell sub guide">
      <div className="eyebrow">
        <i />
        Research note 01 · Reproducible analysis
      </div>
      <h1>
        Are we optimizing the right thing<span>?</span>
      </h1>
      <p className="lead">
        None of {screen.samples.length} eligible S1 geometries cleared even the
        mirror-ratio requirement of S2. A method that finds a round plasma may
        still be valuable. The next test is whether it adapts when the objective
        changes.
      </p>
      <div className="columns">
        <article className="stack">
          <div className="prose">
            <h2>The question behind the result</h2>
            <p>
              In{" "}
              <a
                className="link"
                href={discussion}
                target="_blank"
                rel="noreferrer"
              >
                Proxima’s discussion #13
              </a>
              , stubbi asked what to do with a shape that already scores
              0.988364 on geometry. Its maximum elongation is{" "}
              {top.elongation.toFixed(6)}, with zero reported S1 constraint
              violation. That score leaves open how well it confines particles
              or behaves under pressure.
            </p>
          </div>
          <Model track={0} fixed />
          <p className="small">
            The submitted surface · {top.id} · stubbi. The orange grid is a mesh
            of the boundary.
          </p>
          <div className="prose">
            <h2>Try a second screen</h2>
            <p>
              The edge mirror ratio measures variation in magnetic field
              strength along the plasma edge. S2 caps it at 0.20, or 0.202 with
              the benchmark’s relative tolerance. The highlighted S1 record
              measures {top.mirror.toFixed(4)}. Even the lowest value in this
              sample is{" "}
              {Math.min(...screen.samples.map((s) => s.mirror)).toFixed(4)}.
            </p>
          </div>
          <div className="panel stack">
            <h3>
              {total} of {screen.samples.length} clear this threshold
            </h3>
            <Plot limit={limit} />
            <label className="slider">
              Explore a hypothetical limit · {limit.toFixed(3)}
              <input
                type="range"
                min="0.05"
                max=".9"
                step=".001"
                value={limit}
                onChange={(e) => change(+e.target.value)}
              />
            </label>
            <button className="btn secondary" onClick={() => change(0.202)}>
              Reset to S2 limit
            </button>
            <p className="small">
              Each dot is one unique boundary. Passing this one test does not
              imply S2 feasibility. The slider never changes official scores.
            </p>
          </div>
          <div className="prose">
            <h2>What this tells us</h2>
            <p>
              S1 rewards roundness under a particular set of constraints. An S1
              score by itself is weak evidence for choosing a starting geometry
              for S2. That conclusion is about this archived sample. It cannot
              rule out every possible design, a successful follow-up
              optimization or an effective search method.
            </p>
            <h2>Two follow-up experiments</h2>
            <p>
              <a className="link" href="#runs">
                Inspect the research log
              </a>
            </p>
            <p>
              <strong>Keep the geometry fixed.</strong> Compare pressure
              profiles at the same volume-averaged plasma beta, a measure of
              plasma pressure relative to magnetic pressure. Record stability
              and field quality across surfaces. Report solver failures,
              resolution sensitivity and changes in rank. The{" "}
              <a className="link" href="#note/pressure-grid-v1">
                follow-up on the original shape
              </a>{" "}
              found a fine-grid convergence failure.
            </p>
            <p>
              <strong>Keep the method fixed.</strong> Change the design
              objective and compare feasible yield, diversity and time to a
              usable result under equal budgets. Proxima has identified rapid
              reoptimization under new constraints as valuable in{" "}
              <a
                className="link"
                href="https://huggingface.co/datasets/proxima-fusion/constellaration/discussions/4"
                target="_blank"
                rel="noreferrer"
              >
                a separate discussion
              </a>
              .
            </p>
          </div>
        </article>
        <aside className="stack">
          <div className="panel stack">
            <h3>Reproduce the screen</h3>
            <p>
              We read archived S1 results from constellaration 0.2.6. For each
              boundary hash we kept the latest successful, feasible rerun with a
              matching second evaluation. This reuses stored metrics. It does
              not rerun VMEC.
            </p>
            <a className="btn primary" download href="/evidence/transfer.py">
              <Save />
              Python script
            </a>
            <a
              className="btn secondary"
              download
              href="/evidence/transfer.json"
            >
              <Save />
              All {screen.samples.length} data points
            </a>
            <code>python transfer.py ignition-records</code>
            <Refs
              refs={[
                [
                  "Records revision · " + sourceRevision.slice(0, 8),
                  github + "-records/tree/" + sourceRevision,
                ],
                [
                  "Original rerun receipt",
                  github + "-records/blob/" + sourceRevision + "/" + top.source,
                ],
                ["S1 submission", original + "/s/" + top.id],
                ["P1 rules and tolerance", original + "/problems/P1"],
              ]}
            />
          </div>
          <div className="panel stack">
            <h3>Open experiments</h3>
            <a className="smalllink" href="#note/pressure-sensitivity-v1">
              Test finite pressure
              <ChevronRight />
            </a>
            <a className="smalllink" href="#note/method-transfer-v1">
              Test method transfer
              <ChevronRight />
            </a>
            <a href="#note/s1-transfer-v1" className="link">
              Inspect the research trace
            </a>
          </div>
        </aside>
      </div>
    </div>
  );
}
export function Proof() {
  return (
    <div className="shell sub guide">
      <div className="eyebrow">
        <i />
        G1 · Formal result
      </div>
      <h1>
        When is export guaranteed<span>?</span>
      </h1>
      <p className="lead">
        Over one interval, take the smallest possible generation and subtract
        the largest possible loads and error. The remainder must be strictly
        positive. A zero margin is insufficient.
      </p>
      <div className="columns">
        <div className="stack">
          <h2>What Lean checked</h2>
          <p>
            This equivalence holds for integer energy readings with independent
            bounds and a common time window. The worst case is allowed by the
            model. The proof cannot establish whether the meters are calibrated
            or every load is counted.
          </p>
          <pre>{proof.source}</pre>
          <div className="actions">
            <a href="/evidence/NetExport.lean" download className="btn primary">
              <Save />
              Lean source
            </a>
            <a href="/evidence/lean-check.txt" className="link">
              Run receipt
            </a>
          </div>
          <pre>{proof.receipt}</pre>
          <p>
            Run <code>lean NetExport.lean</code> with Lean 4.36.0 and its
            standard library. This check was run locally. It covers the two
            named declarations.
          </p>
        </div>
        <aside className="stack">
          <Power />
          <SmallLink id="G1" />
          <a className="link" href="#note/export-rule-v1">
            Inspect the record
          </a>
        </aside>
      </div>
    </div>
  );
}
