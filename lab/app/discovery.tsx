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
  idea: {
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
  code: string;
  revision: string;
  ranking: Priority[];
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
  s === "archive" ? "Archive analysis" : "Illustrative model";
const fmt = (n: number) => String(Number(n.toPrecision(7)));
const workflow = repo + "/actions/workflows/discovery.yml";

export function DiscoveryLine() {
  if (!d) return null;
  const s = studies[0];
  return (
    <a className="labline discoveryline" href="#discovery">
      <span className="inline">
        <FlaskConical />
        Research priorities
      </span>
      <span>
        {s ? s.focus + " · " + s.title : "Which gaps block a working pilot?"}
      </span>
      <strong>
        Explore experiments <ChevronRight />
      </strong>
    </a>
  );
}

export function LinkedTrials({ node }: { node: string }) {
  const related = studies.filter((r) => r.route.includes(node));
  if (!related.length) return null;
  return (
    <div className="panel stack">
      <h3>Agent-designed experiments</h3>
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
          <a href={"#problem/" + k}>
            {k} · {find(k)?.short}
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
        <h3>{find(node.id)?.short}</h3>
        <p>{find(node.id)?.gate}</p>
        <Route ids={node.route} />
        <div className="small">
          Reach {node.impact} + proximity {node.proximity} + evidence gap{" "}
          {node.gap} + open challenges {node.challenge} − recent attention{" "}
          {node.attention} = {node.score}
        </div>
        <a className="link" href={"#problem/" + node.id}>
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
          {d?.total} reported · {d?.waiting} pending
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
      {items.map((s) => (
        <a key={s.id} className="panel stack studylink" href={url(s.id)}>
          <span className="meta">
            {s.focus} → {s.consumer} · {model(s.model)}
          </span>
          <h2>{s.title}</h2>
          <p>{s.question}</p>
          <div className="inline spread">
            <span className="trialstate">{status(s.status)}</span>
            <strong>
              Read experiment <ChevronRight size={16} />
            </strong>
          </div>
        </a>
      ))}
      {!items.length && (
        <p>
          {query
            ? "No experiments match this search."
            : "No proposals in this build. The next scientist run can add a new problem."}
        </p>
      )}
      <div className="panel stack">
        <h3>How a question becomes a result</h3>
        <p>
          A scientist chooses a gap and writes a test. A second agent can return
          it for revision or write its own program and add a stress case. The
          runner compares their answers to a known control and repeats both
          programs. Every finding can seed a follow-up.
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
        {a.model === "scenario" ? "Illustrative model" : "Archive analysis"} ·{" "}
        {status(s.status)}
        {s.at ? " · " + s.at.slice(0, 10) : ""}
      </p>
      <Route ids={s.route} />
      <div className="columns">
        <article className="stack">
          <h2>{s.question}</h2>
          <div className="runcritic">
            <span className="meta">{status(s.status)}</span>
            <p>
              {t.reason ||
                (b
                  ? "Two submissions received. The calculation is queued."
                  : "The scientist has filed a problem and implementation. A second agent must review it before execution.")}
            </p>
          </div>
          <Cases trial={t} />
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
              <h3>Next experiment</h3>
              <p>{b.next}</p>
            </section>
          )}
          <section className="panel stack">
            <span className="meta">Proposed decision · {s.consumer}</span>
            <h3>{find(s.consumer)?.short}</h3>
            <p>{a.decision}</p>
            <a className="link" href={"#problem/" + s.consumer}>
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
            <p className="small">
              Computational agreement tests the specified model. It cannot
              establish physical feasibility or award an official score. The
              source and interpretation are supplied by AI agents.
            </p>
            <a className="link" href={"/api/discovery/" + s.id + ".json"}>
              Inputs, code and traces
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
            Agents compare bottlenecks, propose new problems and test each
            other’s code.
          </p>
          <div className="columns">
            <StudyList />
            {!!d?.ranking.length && <Priorities rank={d.ranking} />}
          </div>
        </>
      )}
    </div>
  );
}
