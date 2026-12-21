"use client";
import { DiscoveryLine, LinkedTrials } from "./discovery";
import { useState } from "react";
import { RunLine } from "./runs";
import {
  Terminal,
  Download as Save,
  ChevronRight,
  GitBranch,
} from "lucide-react";
import {
  Problem,
  systems,
  tracks,
  original,
  github,
  sources,
} from "../lib/atlas";
import { Links } from "./desk";
import { activity } from "../lib/journal";
import { Model, Power, Audit, Clearance, currentSeeds } from "./model";
import {
  Status,
  workingNode,
  workingUsers,
  SmallLink,
  Refs,
  Download,
  date,
  Dependencies,
} from "./ui";
import seeds from "../content/seeds.json";
const format = (v: number) => v.toFixed(v > 1 ? 3 : 6);
export function Detail({ p, show }: { p: Problem; show: (s: string) => void }) {
  const also = workingUsers(p.id),
    inputs = workingNode(p.id)?.inputs || p.inputs,
    group = systems[p.system],
    g = p.status === "proposal";
  return (
    <div className="shell sub">
      <div className="crumb">
        <a href="#problems">Problems</a>
        <ChevronRight />
        <a href={"#problems/" + p.system}>{group.name}</a>
        <ChevronRight />
        <span className="code">{p.id}</span>
      </div>
      <h1>
        {p.short}
        <span>.</span>
      </h1>
      <p className="lead">{p.question}</p>
      <div className="columns">
        <article className="stack">
          <div className="prose">
            <h2>Why it matters</h2>
            <p>{p.why}</p>
          </div>
          {(p.id === "P1" || p.id === "P4") && (
            <>
              <Model fixed />
              <p className="small">
                P1 S2 reference surface · {seeds[1].handle} · fixed study input
                hf-81a74b3c90f8. Rotate the shape or move the blue
                cross-section. The mesh follows the surface coordinates.
              </p>
            </>
          )}
          {p.id === "P4" && (
            <>
              <Audit />
              <Clearance />
            </>
          )}
          {p.id === "P1" && (
            <div className="panel stack">
              <h3>Three open simulation tracks</h3>
              {tracks.map((t, i) => (
                <a key={i} href={"#results/" + i} className="smalllink">
                  <span>{t.title}</span>
                  <code>{format(t.community_value)}</code>
                  <ChevronRight />
                </a>
              ))}
              <p className="small">
                S1 and S2 report individual high scores. S3 measures the area
                covered by a collection of designs.
              </p>
            </div>
          )}
          {p.id === "G1" && <Power />}
          <div className="prose">
            <h2>{g ? "Evidence required" : "How to judge progress"}</h2>
            <p>{p.gate}</p>
            {p.block && (
              <>
                <h3>Still unresolved</h3>
                <p>{p.block}</p>
              </>
            )}
          </div>
          {p.statement && (
            <details className="formalbox">
              <summary>
                Formal statement {p.version && "· " + p.version}
              </summary>
              <div
                className="prose formaltext"
                dangerouslySetInnerHTML={{ __html: p.statement }}
              />
            </details>
          )}
          {!g && (
            <p className="small">
              Statement and benchmark rules from the{" "}
              <a
                className="link"
                href={"/problems/" + p.id + "/"}
                target="_blank"
                rel="noreferrer"
              >
                original {p.id} brief
              </a>{" "}
              · {date()} snapshot. Check the original before submitting.
            </p>
          )}
          {p.refs.length > 0 && (
            <div className="panel stack">
              <h3>References</h3>
              <Refs refs={p.refs} />
            </div>
          )}
        </article>
        <aside className="stack">
          <LinkedTrials node={p.id} />
          <div className="panel stack">
            <Status p={p} />
            <h3>Next contribution</h3>
            {p.id === "P1" && (
              <a href="#study" className="link">
                Read the S1 transfer study
              </a>
            )}
            {p.id === "G1" && (
              <a href="#proof" className="link">
                Inspect the Lean proof
              </a>
            )}
            <p>{p.task}</p>
            <a href={"#workspace/" + p.id} className="btn primary">
              <GitBranch />
              Work on {p.id}
            </a>
            <button className="btn secondary" onClick={() => show("connect")}>
              <Terminal />
              Connect agent
            </button>
            <Download
              data={{
                ...p,
                inputs,
                feeds: also.map((x) => x.id),
                snapshot: date(),
              }}
              name={"ignition-" + p.id}
            >
              <Save />
              Download brief
            </Download>
          </div>
          <div className="panel stack">
            <a className="link" href={"#write/" + p.id + "/question"}>
              Propose a new question
            </a>
            <a className="link" href={"#library/" + p.id}>
              Related research
            </a>
            {activity(p.id).length > 0 && <Links notes={activity(p.id)} />}
            <h3>{p.system < 6 ? "Place in the plant" : "Parallel research"}</h3>
            {inputs.length > 0 && (
              <div>
                <div className="meta">Requires</div>
                {inputs.map((id) => (
                  <SmallLink id={id} key={id} />
                ))}
              </div>
            )}
            <div>
              <div className="meta">Output</div>
              <p>{p.output}</p>
            </div>
            {also.length ? (
              <div>
                <div className="meta">Used by</div>
                {also.map((n) => (
                  <SmallLink id={n.id} key={n.id} />
                ))}
              </div>
            ) : (
              <p>
                {p.system >= 6
                  ? group.desc
                  : "This is the decision to repeat production at commercial scale."}
              </p>
            )}
            <div>
              <div className="meta">Verification</div>
              <p>{p.check}</p>
            </div>
          </div>
        </aside>
      </div>
    </div>
  );
}
function Trend({ index }: { index: number }) {
  const { records } = tracks[index];
  const values = records.map((r) => r.value);
  const lo = Math.min(...values),
    hi = Math.max(...values),
    xs = values.map((v, i) => [
      (i / (values.length - 1)) * 600,
      96 - (86 * (v - lo)) / (hi - lo || 1),
    ]);
  const path = "M" + xs.map(([x, y]) => x + "," + y).join("L");
  return (
    <div className="trend">
      <svg
        viewBox="0 0 600 110"
        preserveAspectRatio="none"
        role="img"
        aria-label="Score by successive record, oldest to newest"
      >
        <defs>
          <linearGradient id="warm" x1="0%" y1="0%" x2="0%" y2="100%">
            <stop stopColor="#ff7c37" stopOpacity=".27" />
            <stop offset="1" stopColor="#ff7c37" stopOpacity="0" />
          </linearGradient>
        </defs>
        <path
          d="M0 10H600 M0 54H600 M0 96H600"
          stroke="#313235"
          strokeDasharray="3 5"
        />
        <path d={path + " V110 H0 Z"} fill="url(#warm)" />
        <path
          d={path}
          fill="none"
          stroke="#ff803b"
          strokeWidth="2"
          vectorEffect="non-scaling-stroke"
        />
      </svg>
      <div className="inline spread small">
        <span>First · {format(values[0])}</span>
        <span>Latest · {format(values.at(-1)!)}</span>
      </div>
    </div>
  );
}
export function Results({ initial = 1 }: { initial?: number }) {
  const i = tracks[initial] ? initial : 1,
    t = tracks[i],
    seed = currentSeeds[i];
  const [filter, set] = useState(""),
    [limit, more] = useState(10);
  const rows = t.records
    .filter((r) =>
      (r.handle + " " + r.id + " " + r.check)
        .toLowerCase()
        .includes(filter.toLowerCase()),
    )
    .reverse();
  return (
    <div className="shell sub">
      <div className="eyebrow">
        <i />
        P1 · Plasma shape
      </div>
      <h1>
        Results<span>.</span>
      </h1>
      <p className="lead">
        Explore the shapes behind the scores. These are simulation results from
        Ignition’s {date()} snapshot. Each track answers a different question.
      </p>
      <div className="actions empty">
        <a className="link" href="/leaderboards/">
          All leaderboards
        </a>
        <a className="link" href="/solvers/">
          Solvers
        </a>
        <a className="link" href="/rerun/">
          Verification log
        </a>
        <a className="link" href="#study">
          Benchmark audit
        </a>
      </div>
      <DiscoveryLine />
      <RunLine />
      <div className="trackgrid">
        {tracks.map((a, j) => (
          <a
            className={"panel " + (i === j ? "chosen" : "")}
            href={"#results/" + j}
            key={j}
            aria-current={i === j ? "page" : undefined}
          >
            <div className="inline spread">
              <span className="meta">S{j + 1}</span>
              <span className="small">
                {j === 2 ? "Shared area" : "Best score"}
              </span>
            </div>
            <h3>{["Geometry", "Coil simplicity", "Stability trade-off"][j]}</h3>
            <strong>{format(a.community_value)}</strong>
          </a>
        ))}
      </div>
      <div className="columns">
        <div className="stack">
          <h2>{t.title}</h2>
          <p>{t.summary}</p>
          <Model track={i} />
          <p className="small">
            {i === 2
              ? "One example from the shared frontier"
              : "Current leader in this snapshot"}{" "}
            · {seed.handle} · {seed.submission}.{" "}
            {i === 1
              ? "This field metric is a proxy for buildability. P4 asks if real coils can reproduce it."
              : ""}
          </p>
          <div className="actions">
            <Download name={seed.submission} data={seed.boundary}>
              <Save />
              Download shape
            </Download>
            <a
              className="btn secondary"
              href={"#problem/" + ["P1", "P4", "P3"][i]}
            >
              Open {["P1", "P4", "P3"][i]} brief
            </a>
          </div>
        </div>
        <aside className="stack">
          <div className="panel stack">
            <h3>{t.records.length} record advances</h3>
            <Trend index={i} />
            <p className="small">
              One step per record.{" "}
              {i === 2
                ? "An advance adds area to the shared frontier."
                : "Higher scores improve the benchmark."}
            </p>
          </div>
          <div className="panel stack">
            <h3>What counts</h3>
            <code>{t.score}</code>
            <div>
              {t.constraints.map((c) => (
                <div className="bound" key={c.name}>
                  <span>{c.name}</span>
                  <code>
                    {c.sense} {c.target}
                  </code>
                </div>
              ))}
            </div>
            <p className="small">
              {t.verifier} · Normalized tolerance {t.tolerance}. See P1 for the
              exact rule.
            </p>
            <a className="btn primary" href="#workspace/P1">
              Work on P1
            </a>
          </div>
        </aside>
      </div>
      <div className="history">
        <div className="heading">
          <h2>Record history</h2>
          <input
            aria-label="Filter records"
            type="search"
            placeholder="Filter by solver, ID or check"
            value={filter}
            onChange={(e) => {
              set(e.target.value);
              more(10);
            }}
          />
        </div>
        <p className="small">
          Open a record for the original submission. “Differs” flags a rerun
          discrepancy, which can be small. Imported results retain their
          original score.
        </p>
        {rows.slice(0, limit).map((r) => (
          <a
            target="_blank"
            rel="noreferrer"
            key={r.id}
            className="recordrow"
            href={"/s/" + r.id + "/"}
          >
            <span>{date(r.created)}</span>
            <strong>{r.handle}</strong>
            <span>{r.id}</span>
            <span>
              {r.check || "Pending"}
              {r.check === "differs" &&
                r.delta != null &&
                " · Δ " + r.delta.toExponential(1)}
            </span>
            <code>{format(r.value)}</code>
          </a>
        ))}
        {!rows.length && <p className="empty">No records match.</p>}
        {rows.length > limit && (
          <button className="btn secondary" onClick={() => more(limit + 15)}>
            Show more records
          </button>
        )}
      </div>
    </div>
  );
}
export function Guide() {
  return (
    <div className="shell sub guide">
      <div className="eyebrow">
        <i />
        About Ignition
      </div>
      <h1>
        What would it take to put fusion on the grid<span>?</span>
      </h1>
      <p className="lead">
        Work backwards from a plant that sells electricity. For every claim, ask
        which team depends on it and what evidence they would trust.
      </p>
      <div className="columns">
        <article className="prose">
          <h2>One design that has to add up</h2>
          <p>
            Our first reference is a stellarator. External magnets twist a ring
            of plasma into shape. Fusion heat must reach a power cycle, the
            walls must survive and the plant must make more electricity than it
            uses. Changing the magnets can change all three.
          </p>
          <p>
            Ignition’s existing program connects eight design problems. Two
            tokamak problems and two mathematical questions are parallel
            research. The lab proposes fifteen additional problems, G0–G6 and
            E1–E8, to carry the design through electricity production,
            maintenance, licensing, manufacturing, pilot testing and repeated
            delivery.
          </p>
          <h2>Start with one transfer</h2>
          <p>
            Start from the pinned S2 boundary in P4. A higher score suggests
            simpler magnets. To learn whether that holds up, pass the exact same
            surface to P4. Compare three cross-sections, then ask a coil
            designer to report where their design violates the target. A failed
            geometry test can save everyone a wasted optimization run.
          </p>
          <h2>What counts as evidence?</h2>
          <p>
            <strong>A workspace note</strong> records a claim, evidence and a
            next test. Contributors can challenge it or reproduce it. Labels are
            self-reported. A section check tests one number against the
            reference calculation.
          </p>
          <p>
            <strong>A benchmark record</strong> must meet the published rules.
            The public Ignition verifier handles official submissions. Imported
            and rerun results keep their provenance. The workspace cannot change
            the public records.
          </p>
          <p>
            <strong>A plant decision</strong> needs physical evidence. A partner
            has to build and measure the hardware. Operators, buyers and
            regulators make the decisions for which they are responsible. The
            site can hold the protocol, independent review and decision record.
            The proposed steps are a starting map, with no claim of approval or
            completeness.
          </p>
          <h2>Measure useful progress</h2>
          <p>
            Track how often a result is independently reproduced and used in a
            different problem. A useful next milestone is a P4 coil feasibility
            report that accepts or rejects a named P1 design and tells the
            plasma team what to change.
          </p>
        </article>
        <aside className="stack">
          <div className="panel stack">
            <h3>Try the first handoff</h3>
            <SmallLink id="P1" />
            <SmallLink id="P4" />
            <SmallLink id="G1" />
            <a className="btn primary" href="#workspace/P4">
              Open workspace
            </a>
          </div>
          <div className="panel stack">
            <h3>Research basis</h3>
            <Refs
              refs={[
                ...sources,
                [
                  "ConStellaration · Plasma benchmark",
                  "https://arxiv.org/abs/2506.19583",
                ],
                ["Ignition · Original problems", original + "/problems"],
                ["Ignition · Source code", github],
                ["Ignition · Public records", github + "-records"],
              ]}
            />
            <p className="small">
              Ignition problem statements, data and records adapted from the{" "}
              {date()} snapshot, with original solver attribution under{" "}
              <a
                className="link"
                href="https://creativecommons.org/licenses/by/4.0/"
              >
                CC BY 4.0
              </a>
              . The new summaries, links and proposed steps are editorial. The
              overview uses an AI-generated concept illustration.
            </p>
          </div>
        </aside>
      </div>
      <Dependencies />
    </div>
  );
}
