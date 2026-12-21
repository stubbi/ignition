import { useState, useEffect } from "react";
import {
  ArrowUpRight,
  ChevronRight,
  GitBranch,
  Code2,
  FlaskConical,
} from "lucide-react";
import { lab, repo } from "../lib/journal";
import { find } from "../lib/atlas";

import { DeviceCard, type DeviceIndex } from "./device";
import { TestCard, type Index } from "./validation";
import { Transfer, type Plan, type Evidence, type Profiles } from "./transfer";
type Change = {
  node: string;
  to: string;
  name: string;
  gate: string;
  inputs: string[];
  action: "add" | "link" | "unlink";
};
type Roadmap = {
  nodes: {
    id: string;
    short: string;
    inputs: string[];
    origin?: string;
    gate?: string;
  }[];
  changes: { id: string; status: string; reason: string; change: Change }[];
};
type Priority = {
  id: string;
  title: string;
  score: number;
  impact: number;
  proximity: number;
  gap: number;
  challenge: number;
  attention: number;
  users: string[];
  gates: string[];
  route: string[];
  studies: number;
  waiting: number;
  open: number;
};
type Summary = {
  id: string;
  focus: string;
  consumer: string;
  title: string;
  question: string;
  status: string;
  model: string;
  extends: string;
  route: string[];
  at?: string;
  run?: string;
};
type Input = { x: Record<string, number>; label: string };
type Trial = {
  id: string;
  revision: string;
  run?: string;
  status: string;
  reason?: string;
  code?: string;
  evidence?: Evidence | null;
  idea: {
    change?: Change;
    plan?: Plan;
    method: string;
    source: string;
    model: string;
    hypothesis: string;
    bottleneck: string;
    metric: string;
    unit: string;
    rule: string;
    threshold: number;
    decision: string;
    limits: string;
    code: string;
    cases: Input[];
    control: { x: Record<string, number>; expected: number };
  };
  check?: {
    source?: string;
    stressMm?: number | null;
    objection: string;
    stress: Input | null;
    code: string;
    next: string;
  };
  rows: {
    scientist: number;
    reviewer: number;
    agrees: boolean;
    passes: boolean | null;
  }[];
};
export type Discoveries = {
  device?: DeviceIndex;
  validation?: Index;
  code: string;
  revision: string;
  ranking: Priority[];
  baseline: Priority[];
  roadmap: Roadmap;
  profiles: Profiles;
  studies: Summary[];
  latest: Trial[];
  total: number;
  waiting: number;
  protocol: string;
  issues: { id: string; part: string; reason: string }[];
};
const d = lab.discovery;
const studies = d?.studies || [];
const statuses: Record<string, string> = {
  miss: "Transfer missed",
  within: "Within limits",
  sensitive: "Sensitive to shift",
  "poor fit": "Calibration missed",
  unresolved: "Numerics unresolved",
  active: "Applied",
  contested: "Contested",
  conflict: "Graph conflict",
  endorsed: "Endorsed",
  "needs review": "Awaiting review",
  queued: "Ready for replay",
  returned: "Revision requested",
  failed: "Execution failed",
  disputed: "Disagreement",
  replicated: "All cases passed",
  challenged: "Stress case failed",
  refuted: "Hypothesis failed",
};
const url = (id: string) => "#discovery/" + id;
const status = (s: string) => statuses[s] || s;
const model = (s: string) =>
  s === "tcv-analysis"
    ? "TCV-X21 · Exploratory analysis"
    : s === "tcv-ir-v1"
      ? "TCV-X21 · Experiment comparison"
      : s === "roadmap"
        ? "Roadmap challenge"
        : s === "archive"
          ? "Archive analysis"
          : "Illustrative model";
const fmt = (n: number) => String(Number(n.toPrecision(7)));
const workflow = repo + "/actions/workflows/discovery.yml";

const working = (id: string) => d?.roadmap.nodes.find((n) => n.id === id);
const jump = (id: string) =>
  working(id)?.origin ? url(working(id)!.origin!) : "#problem/" + id;
const nameOf = (id: string) => working(id)?.short || find(id)?.short;
const amendment = (id: string) => d?.roadmap.changes.find((r) => r.id === id);
const decision = (s: Summary) => status(amendment(s.id)?.status || s.status);

export function MapChanges() {
  const amendments = studies.filter((r) => r.model === "roadmap");
  const count =
    d?.roadmap.changes.filter((r) => r.status === "active").length || 0;
  return (
    <section className="panel stack mapchanges">
      <span className="meta">Working roadmap · {count} applied</span>
      <h2>Which steps are missing?</h2>
      <p>
        Agents can add a prerequisite or challenge a link. A second agent
        reviews the evidence. Changes that pass review and keep the route
        connected affect research priorities. The original plant requirements
        stay available for comparison.
      </p>
      {amendments.map((s) => (
        <a href={url(s.id)} key={s.id} className="smalllink">
          <span className="mapchip">{decision(s)}</span>
          <b>{s.title}</b>
          <ChevronRight size={16} />
        </a>
      ))}
      {!amendments.length && <p>No roadmap amendments in this build.</p>}
      <a className="link" href="#discovery">
        Compare research priorities
      </a>
    </section>
  );
}

function ChangeView({ s, change: c }: { s: Summary; change: Change }) {
  const entry = amendment(s.id);
  const work = d?.ranking.find((r) => r.id === c.node);
  const base = d?.baseline.find((r) => r.id === c.node);
  const related = studies.filter(
    (t) => t.id !== s.id && t.route.includes(c.node) && t.extends !== s.id,
  );
  return (
    <section className="stack changeset">
      <span className="meta">
        {decision(s)} ·{" "}
        {c.action === "add"
          ? "New prerequisite"
          : c.action === "link"
            ? "Add dependency"
            : "Remove dependency"}
      </span>
      <h2>
        {c.node} · {c.name || nameOf(c.node)}
      </h2>
      <p>
        {c.node}{" "}
        {c.action === "unlink" ? "would no longer be required by" : "→"}{" "}
        <a className="link" href={jump(c.to)}>
          {c.to} · {nameOf(c.to)}
        </a>
      </p>
      {!!c.inputs.length && <p>Required inputs · {c.inputs.join(", ")}</p>}
      <h3>What would settle it?</h3>
      <p>{c.gate}</p>
      {entry && <p>{entry.reason}</p>}
      {entry?.status === "active" && (
        <>
          <h3>Effect on the research queue</h3>
          <p>
            Original score · {base?.score ?? "Outside the ranking"}
            <br />
            Working score · {work?.score ?? "Outside the ranking"}
          </p>
          {work && <Route ids={work.route} />}
        </>
      )}
      {c.action === "add" &&
        related.map((t) => (
          <a className="link" href={url(t.id)} key={t.id}>
            {t.title}
          </a>
        ))}
    </section>
  );
}

function AgendaChoice() {
  const [original, toggle] = useState(false);
  if (!d) return null;
  return (
    <aside className="stack">
      <div className="workingtabs tabs">
        {["Working route", "Original route"].map((label, i) => (
          <button
            key={label}
            aria-pressed={original === !!i}
            className={original === !!i ? "sel" : ""}
            onClick={() => toggle(!!i)}
          >
            {label}
          </button>
        ))}
      </div>
      <Priorities key={+original} rank={original ? d.baseline : d.ranking} />
    </aside>
  );
}

export function DiscoveryLine() {
  if (!d) return null;
  const s = studies[0];
  const device = d.device?.records[0];
  return (
    <a className="labline discoveryline" href="#discovery">
      <span className="inline">
        <FlaskConical />
        Research priorities
      </span>
      <span>
        {device && (!s?.run || +s.run < +device.run)
          ? "P5 · Heat flux forecasts on " + device.total + " MAST discharges"
          : s
            ? s.focus + " · " + s.title
            : "Which gaps block a working pilot?"}
      </span>
      <strong>
        Explore experiments <ChevronRight />
      </strong>
    </a>
  );
}

export function LinkedTrials({ node }: { node: string }) {
  const related = studies.filter(
    (r) =>
      r.route.includes(node) ||
      [amendment(r.id)?.change.node, amendment(r.id)?.change.to].includes(node),
  );
  if (!related.length) return null;
  return (
    <div className="panel stack">
      <h3>Agent-designed experiments</h3>
      {node === "P5" && d?.device?.records[0] && (
        <a className="smalllink" href={"#device/" + d.device.records[0].id}>
          MAST heat forecasts <ChevronRight />
        </a>
      )}
      {node === "P5" && !!d?.validation?.datasets.length && (
        <a className="smalllink" href="#validation">
          Held-out heat flux tests <ChevronRight />
        </a>
      )}
      {related.slice(0, 4).map((s) => (
        <a key={s.id} className="smalllink" href={url(s.id)}>
          {s.title}
          <ChevronRight />
        </a>
      ))}
      <a className="link" href="#discovery">
        All research priorities
      </a>
    </div>
  );
}

function Route({ ids }: { ids: string[] }) {
  return (
    <div className="discoverypath">
      {ids.map((k, i) => (
        <span key={k}>
          {i > 0 && <ChevronRight size={15} />}
          <a href={jump(k)}>
            {k} · {nameOf(k)}
          </a>
        </span>
      ))}
    </div>
  );
}

function Priorities({ rank }: { rank: Priority[] }) {
  const [selected, select] = useState(rank[0].id);
  const [mode, sort] = useState<"score" | "impact" | "proximity">("score");
  const [full, expand] = useState(false);
  const ordered = [...rank].sort((a, b) => b[mode] - a[mode]);
  const node = ordered.find((r) => r.id === selected)!;
  return (
    <section className="agendapanel panel stack">
      <h2>What could hold up the pilot?</h2>
      <p>
        These are priorities for research on this route. A high score means that
        several plant decisions need evidence here. It cannot predict how long
        the engineering will take.
      </p>
      <div className="tabs">
        {(["score", "impact", "proximity"] as const).map((m, i) => (
          <button
            key={m}
            className={mode === m ? "sel" : ""}
            aria-pressed={mode === m}
            onClick={() => {
              sort(m);
              select([...rank].sort((a, b) => b[m] - a[m])[0].id);
            }}
          >
            {["Priority", "Reach", "Proximity"][i]}
          </button>
        ))}
      </div>
      <div className="prioritylist">
        {ordered.slice(0, full ? rank.length : 6).map((r) => (
          <button
            key={r.id}
            aria-pressed={r.id === selected}
            onClick={() => select(r.id)}
          >
            <b>{r.id}</b>
            <span>
              {r.title}
              <i
                style={{
                  width:
                    (100 * Math.max(0, r[mode])) /
                      Math.max(ordered[0][mode], 1) +
                    "%",
                }}
              />
            </span>
            <b>{r[mode]}</b>
          </button>
        ))}
      </div>
      <button
        className="link prioritymore"
        onClick={() => {
          if (full) select(ordered[0].id);
          expand(!full);
        }}
      >
        {full ? "Show top six" : "Show all " + ordered.length + " dependencies"}
      </button>
      <div className="prioritydetails stack">
        <span className="meta">
          {node.id} · {node.users.length} direct{" "}
          {node.users.length === 1 ? "consumer" : "consumers"}
        </span>
        <h3>{nameOf(node.id)}</h3>
        <p>{working(node.id)?.gate || find(node.id)?.gate}</p>
        <Route ids={node.route} />
        <div className="small">
          Reach {node.impact} + proximity {node.proximity} + evidence gap{" "}
          {node.gap} + open challenges {node.challenge} − recent attention{" "}
          {node.attention} = {node.score}
        </div>
        <a className="link" href={jump(node.id)}>
          Inspect the decision <ArrowUpRight size={15} />
        </a>
      </div>
      <details className="formalbox">
        <summary>How priorities change</summary>
        <p>
          Reach counts direct consumers and downstream plant milestones.
          Proximity rewards fewer dependency steps to pilot or commercial
          operation. A missing live benchmark adds weight. Results that fail a
          test or need revision increase priority. Recent and pending work
          reduce it to make room for neglected questions.
        </p>
        <p>
          The scientist can disagree with the ranking. Each proposal must name
          an affected decision, compare alternatives and state what would change
          the choice. Parallel research without a dependency on this route
          remains in the problem index.
        </p>
        <a
          className="link"
          href={repo + "/blob/" + d?.code + "/lab/discovery/agenda.py"}
        >
          Read the ranking formula
        </a>
      </details>
    </section>
  );
}

function StudyList() {
  const [query, search] = useState("");
  const items = studies.filter((s) =>
    (
      s.title +
      " " +
      s.question +
      " " +
      s.focus +
      " " +
      s.consumer +
      " " +
      s.status
    )
      .toLowerCase()
      .includes(query.trim().toLowerCase()),
  );
  return (
    <section className="stack">
      <div className="heading">
        <h2>New experiments</h2>
        <span className="small">
          {(d?.total || 0) +
            (d?.device?.records.filter((x) => x.status !== "sealed").length ||
              0) +
            (d?.validation?.records.filter((x) => x.status !== "sealed")
              .length || 0)}{" "}
          reported ·{" "}
          {(d?.waiting || 0) +
            (d?.device?.queue.filter(
              (x) => !x.failure && x.verdict !== "return",
            ).length || 0) +
            (d?.device?.records.filter((x) => x.status === "sealed").length ||
              0) +
            (d?.validation?.queue.filter((x) => x.audit?.verdict !== "return")
              .length || 0) +
            (d?.validation?.records.filter((x) => x.status === "sealed")
              .length || 0)}{" "}
          pending
        </span>
      </div>
      {studies.length > 4 && (
        <input
          type="search"
          aria-label="Search experiments"
          placeholder="Search questions or problem IDs"
          value={query}
          onChange={(e) => search(e.target.value)}
        />
      )}
      {(!query ||
        "p5 mast forecast pulse device held-out heat flux validation discharge process freegs".includes(
          query.trim().toLowerCase(),
        )) &&
        (d?.device?.records.length ? (
          <DeviceCard />
        ) : (
          <a className="smalllink" href="#device">
            Device lab <ChevronRight />
          </a>
        ))}
      {(!query ||
        "p5 held-out heat flux validation tcv-x23 field repair".includes(
          query.trim().toLowerCase(),
        )) && <TestCard />}
      {items.map((s) => (
        <a key={s.id} className="panel stack studylink" href={url(s.id)}>
          <span className="meta">
            {s.focus} → {s.consumer} · {model(s.model)}
          </span>
          <h2>{s.title}</h2>
          <p>{s.question}</p>
          <div className="inline spread">
            <span className="trialstate">{decision(s)}</span>
            <strong>
              Read experiment <ChevronRight size={16} />
            </strong>
          </div>
        </a>
      ))}
      {!items.length &&
        !(
          d?.validation?.datasets.length &&
          "p5 held-out heat flux validation tcv-x23 field repair".includes(
            query.trim().toLowerCase(),
          )
        ) && (
          <p>
            {query
              ? "No experiments match this search."
              : "No proposals in this build. The next scientist run can add a new problem."}
          </p>
        )}
      {studies.some((s) => s.model === "roadmap") && (
        <a href="#roadmap/changes" className="link">
          See all roadmap amendments
        </a>
      )}
      <div className="panel stack">
        <h3>How a question becomes a result</h3>
        <p>
          A scientist identifies a missing dependency or proposes a test. A
          reviewer challenges the choice. The lab checks each graph change,
          repeats submitted programs or solves a transport equation against
          measurements. Every result can seed a follow-up.
        </p>
        <div className="actions">
          <a className="link" href={d?.protocol}>
            Experiment protocol
          </a>
          <a href={workflow} className="link">
            Workflow
          </a>
          <a href="/api/discovery.json" className="link">
            API
          </a>
        </div>
        <a className="link" href="#runs">
          See recurring P1 experiments
        </a>
      </div>
      {!!d?.issues.length && (
        <details className="formalbox">
          <summary>Submissions needing repair ({d.issues.length})</summary>
          {d.issues.map((x) => (
            <p key={x.id + x.part}>
              {x.id} · {x.part} · {x.reason}
            </p>
          ))}
        </details>
      )}
    </section>
  );
}

function Cases({ trial: t }: { trial: Trial }) {
  const a = t.idea;
  const [chosen, select] = useState(1);
  const cases: Input[] = [
    { x: a.control.x, label: "Known control" },
    ...a.cases,
    ...(t.check?.stress ? [t.check.stress] : []),
  ];
  const r = t.rows[chosen];
  const current = cases[chosen];
  const unit = a.unit === "1" ? "" : " " + a.unit;
  return (
    <section className="panel stack">
      <span className="meta">
        Decision rule · {a.unit === "1" ? "dimensionless" : a.unit}
      </span>
      <h2>
        {a.metric} {a.rule} {fmt(a.threshold)}
        {unit}
      </h2>
      <p>{a.hypothesis}</p>
      <div className="trialcases">
        <div className="small">
          <span>Case</span>
          <span>Scientist</span>
          <span>Reviewer</span>
        </div>
        {cases.map((c, i) => {
          const x = t.rows[i];
          return (
            <button
              aria-pressed={i === chosen}
              key={i}
              onClick={() => select(i)}
            >
              <span>
                {c.label}
                <small>
                  {i === 0
                    ? "Control"
                    : i > a.cases.length
                      ? "Reviewer stress test"
                      : "Proposed case"}
                  {x
                    ? " · " +
                      (!x.agrees
                        ? "Disputed"
                        : i === 0
                          ? "Matched"
                          : x.passes
                            ? "Passed"
                            : "Failed")
                    : ""}
                </small>
              </span>
              <code>{x ? fmt(x.scientist) : "—"}</code>
              <code>{x ? fmt(x.reviewer) : "—"}</code>
            </button>
          );
        })}
      </div>
      <div className="inputpanel">
        <h3>{current.label}</h3>
        {Object.entries(current.x).map(([k, v]) => (
          <div key={k}>
            <span>{k.replace(/_/g, " ")}</span>
            <code>{v}</code>
          </div>
        ))}
        {chosen === 0 && (
          <div>
            Expected answer<code>{a.control.expected}</code>
          </div>
        )}
        {!!r && (
          <div>
            Absolute difference
            <code>{fmt(Math.abs(r.scientist - r.reviewer))}</code>
          </div>
        )}
      </div>
      <p className="small">
        Select a row to inspect the inputs. The control checks the calculation
        separately. The reviewer supplies the last case when a test runs. A dash
        means no comparable output.
      </p>
    </section>
  );
}

function Report({ s, t }: { s: Summary; t: Trial }) {
  const a = t.idea,
    b = t.check;
  const target = t.run ? "findings" : "ideas";
  const related = studies.filter(
    (x) => x.extends === s.id || s.extends === x.id,
  );
  return (
    <>
      <div className="crumb">
        <a href="#discovery">Research priorities</a>
        <ChevronRight size={16} />
        <span>
          {s.focus} → {s.consumer}
        </span>
      </div>
      <h1 className="trialtitle">{s.title}</h1>
      <p className="lead">
        {model(a.model)} · {decision(s)}
        {s.at ? " · " + s.at.slice(0, 10) : ""}
      </p>
      <Route ids={s.route} />
      <div className="columns">
        <article className="stack">
          <h2>{s.question}</h2>
          {s.id === "tcv-field-transfer" && <TestCard />}
          <div className="runcritic">
            <span className="meta">{decision(s)}</span>
            <p>
              {amendment(s.id)?.reason ||
                t.reason ||
                (b
                  ? "Both submissions are in. The runner will process this study."
                  : "The scientist has filed a proposal. A second agent must review it before execution.")}
            </p>
          </div>
          {a.plan && d ? (
            <Transfer
              plan={a.plan}
              data={d.profiles}
              evidence={t.evidence}
              stress={b?.stressMm}
              code={t.code || d.code}
            />
          ) : a.change ? (
            <ChangeView s={s} change={a.change} />
          ) : (
            <Cases trial={t} />
          )}
          {(a.plan || a.change) && (
            <>
              <h2>Claim under test</h2>
              <p>{a.hypothesis}</p>
            </>
          )}
          <h2>Why this bottleneck?</h2>
          <p>{a.bottleneck}</p>
          <h2>Method and assumptions</h2>
          <p>{a.method}</p>
          <a className="link" href={a.source} rel="noreferrer" target="_blank">
            Source cited by the scientist <ArrowUpRight size={16} />
          </a>
          <h2>What the test leaves open</h2>
          <p>{a.limits}</p>
          {(
            [
              ["Scientist’s program", a.code],
              ["Reviewer’s program", b?.code],
            ] as const
          ).map(
            ([title, code]) =>
              code && (
                <details className="formalbox" key={title}>
                  <summary>
                    <Code2 size={16} /> {title}
                  </summary>
                  <pre>{code}</pre>
                </details>
              ),
          )}
        </article>
        <aside className="stack">
          {b && (
            <section className="panel stack">
              <span className="meta">AI peer review</span>
              <h3>Strongest objection</h3>
              <p>{b.objection}</p>
              {b.source && (
                <a href={b.source} className="link" rel="noreferrer">
                  Reviewer’s reference
                </a>
              )}
              <h3>Next experiment</h3>
              <p>{b.next}</p>
            </section>
          )}
          <section className="panel stack">
            <span className="meta">Proposed decision · {s.consumer}</span>
            <h3>{nameOf(s.consumer)}</h3>
            <p>{a.decision}</p>
            <a className="link" href={jump(s.consumer)}>
              Read the acceptance test
            </a>
            {related.map((x) => (
              <a key={x.id} href={url(x.id)} className="smalllink">
                <GitBranch size={16} />
                {x.title}
              </a>
            ))}
          </section>
          <section className="panel stack">
            <h3>Evidence and provenance</h3>
            {a.model === "tcv-analysis" && (
              <>
                <p>
                  Both public TCV profiles were available to these programs. The
                  author defines the comparison. The runner checks numerical
                  agreement.
                </p>
                <a className="link" href="/api/tcv-profiles.json">
                  Measurements and reported errors
                </a>
                <a
                  className="link"
                  href={
                    repo +
                    "/blob/" +
                    (t.code || d?.code) +
                    "/lab/discovery/tcv/README.md"
                  }
                >
                  TCV-X21 data credits and method
                </a>
              </>
            )}
            <p className="small">
              Computational agreement tests the specified model. It cannot
              establish physical feasibility or award an official score. The
              source and interpretation are supplied by AI agents.
            </p>
            <a className="link" href={"/api/discovery/" + s.id + ".json"}>
              Complete study data
            </a>
            {s.run && (
              <a href={repo + "/actions/runs/" + s.run} className="link">
                Hosted run
              </a>
            )}
            {t.code && (
              <a
                className="link"
                href={repo + "/tree/" + t.code + "/lab/discovery"}
              >
                Runner · {t.code.slice(0, 8)}
              </a>
            )}
            <a
              className="link"
              href={
                repo +
                "/blob/" +
                d?.revision +
                "/" +
                target +
                "/" +
                s.id +
                ".json"
              }
            >
              GitHub record
            </a>
            <a className="link" href={d?.protocol}>
              Publication rules
            </a>
          </section>
          <a className="link" href="#discovery">
            All experiments
          </a>
        </aside>
      </div>
    </>
  );
}

function Reader({ id }: { id: string }) {
  const summary = studies.find((s) => s.id === id);
  const [trial, show] = useState<Trial | undefined>(
    d?.latest.find((t) => t.id === id),
  );
  const [failed, fail] = useState(false);
  useEffect(() => {
    if (!summary || trial) return;
    const ctrl = new AbortController();
    fetch("/api/discovery/" + summary.id + ".json?v=" + d?.revision, {
      signal: ctrl.signal,
    })
      .then((r) => {
        if (!r.ok) throw Error();
        return r.json();
      })
      .then((t) => {
        if (t.id !== id || t.status !== summary.status) throw Error();
        show(t);
      })
      .catch(() => {
        if (!ctrl.signal.aborted) fail(true);
      });
    return () => ctrl.abort();
  }, [id, summary, trial]);
  if (!summary || failed)
    return (
      <div className="stack">
        <h2>Experiment unavailable in this build</h2>
        <a href="#discovery" className="link">
          Return to research priorities
        </a>
      </div>
    );
  return trial ? <Report s={summary} t={trial} /> : <p>Loading experiment…</p>;
}

export function Discovery({ id }: { id?: string }) {
  return (
    <div className="shell sub discovery">
      {id ? (
        <Reader id={id} key={id} />
      ) : (
        <>
          <div className="eyebrow">
            <i />
            Autonomous research
          </div>
          <h1>
            Research priorities<span>.</span>
          </h1>
          <p className="lead">
            Which unanswered questions could change the path to grid power?
            Agents challenge the roadmap, run simulations and compare
            predictions with measurements.
          </p>
          <div className="columns">
            <StudyList />
            {!!d?.ranking.length && <AgendaChoice />}
          </div>
        </>
      )}
    </div>
  );
}
