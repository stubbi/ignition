import { useState } from "react";
import { ChevronRight, Activity, ArrowUpRight } from "lucide-react";
import { lab, repo } from "../lib/journal";
import { nav } from "./ui";

type Compare = { mean: number; interval: [number, number] };
type Transfer = {
  axis: string;
  threshold: number;
  size: number;
  eligible: number;
  removed: number;
  decision: string;
  cold: Compare;
  stress: Compare;
  outcomes: Record<
    string,
    { hits: Record<string, number>; misses: number; authors: number }
  >;
};
type Pressure = {
  decision: string;
  available: number;
  reasons: string[];
  missing: string[];
  sampled_sign_changes: number;
  max_drift: number | null;
  worst: Array<{ id: string; ns: number; profile: number; worst: number }>;
};
type Forecast = {
  trained: number;
  same_axis: number;
  estimate: number;
  challenge: number;
  choice: string;
};
type Score = {
  absolute_error: number;
  critic_error: number;
  zero_error: number;
  regret: number;
};
type Influence = {
  intervals: [number, number, number, number][];
  parent: string;
  axis: string;
  threshold: number;
  count: number;
  positive: number;
  negative: number;
  min: number;
  max: number;
};
type Block = {
  influence?: Influence | null;
  forecast_score?: Score;
  run: string;
  at: string;
  code: string;
  plan: {
    forecast?: Forecast;
    reason: string;
    previous: string | null;
    weights: Record<string, number>;
    pressure?: { pair: string[]; beta: number; refine: boolean } | null;
    reviews: string[];
  };
  transfer: Transfer;
  pressure: Pressure | null;
  seconds: number;
};
type Review = {
  run: string;
  role: string;
  priority: string;
  observation: string;
  objection: string;
  test: string;
  source: string;
};
export type Research = {
  revision: string;
  total: number;
  scorecard?: (Score & { count: number }) | null;
  blocks: Block[];
  reviews: Review[];
  archive: string;
  protocol: string;
  hourly_interval: number;
};
const feed = lab.research;
const latest = feed?.blocks[0];
const site = repo + "/actions/workflows/research.yml";
const time = (s: string) =>
  new Date(s).toISOString().slice(0, 16).replace("T", " ") + " UTC";
const metric: Record<string, string> = {
  gradient: "Minimum gradient length",
  mirror: "Edge mirror ratio",
  elongation: "Maximum elongation",
};
const method: Record<string, string> = {
  transfer: "S1 prior",
  cold: "Cold start",
  uniform: "Random",
  shuffled: "Shuffled prior",
};
const signed = (n: number) => (n > 0 ? "+" : "") + n.toFixed(2);
const late = () =>
  !!latest && Date.now() - Date.parse(latest.at) > 7 * 3600 * 1000;
const receipt = (b: Block) =>
  repo + "/blob/" + feed?.revision + "/runs/" + b.run + ".json";
export function RunLine() {
  if (!latest) return null;
  return (
    <a className="labline" href="#runs">
      <span className="inline">
        <Activity /> Research log
      </span>
      <span>
        {late() ? "Check scheduler · " : ""}Last publication · {time(latest.at)}
      </span>
      <strong>
        See agent results <ChevronRight />
      </strong>
    </a>
  );
}

function Methods({ t }: { t: Transfer }) {
  const [cap, set] = useState(16);
  const best = Math.max(
    ...Object.values(t.outcomes).map((x) => x.hits[cap]),
    0.01,
  );
  return (
    <article className="panel stack">
      <span className="meta">01 / Method transfer · Archive replay</span>
      <h2>Does the S1 prior help?</h2>
      <p>
        The search agent learns which shapes are round from S1. It then tries to
        find feasible S2 designs that pass one extra test. Each policy starts
        with the same two shapes and sees a result only when it selects a
        candidate.
      </p>
      <div className="limitline">
        <strong>
          {metric[t.axis]} {t.axis === "gradient" ? "≥" : "≤"} {t.threshold}
        </strong>
        <span>
          {t.eligible} of {t.size} designs qualify
        </span>
      </div>
      <div className="heading">
        <h3>Mean hits</h3>
        <div className="tabs">
          {[4, 8, 16].map((k) => (
            <button
              key={k}
              className={cap === k ? "sel" : ""}
              aria-pressed={cap === k}
              onClick={() => set(k)}
            >
              {k} calls
            </button>
          ))}
        </div>
      </div>
      <div className="labchart">
        {Object.entries(t.outcomes).map(([id, v]) => (
          <div key={id}>
            <span>{method[id]}</span>
            <div>
              <i style={{ width: (100 * v.hits[cap]) / best + "%" }} />
            </div>
            <code>{v.hits[cap].toFixed(2)}</code>
          </div>
        ))}
      </div>
      <p className="small">
        Each hit is a distinct qualifying design within one search. The bars
        show the mean over 24 paired starts. The decision always uses 16 calls.
      </p>
      <h3 className="labverdict">{t.decision}</h3>
      <p>
        At 16 calls, the S1 prior changed the mean hit count by{" "}
        {signed(t.cold.mean)} compared with a cold start. The paired 95%
        bootstrap interval was [{t.cold.interval.map(signed).join(", ")}].
      </p>
      <div className="runcritic">
        <span className="meta">Critic · Remove the dominant author</span>
        <p>
          After removing {t.removed} designs, the difference was{" "}
          {signed(t.stress.mean)} hits [
          {t.stress.interval.map(signed).join(", ")}]. An advantage must survive
          every comparison in both pools.
        </p>
      </div>
      <p className="small">
        These intervals describe search variation in a selected public archive.
        This tests a ranking method. It cannot establish how the original
        optimizer would perform on new shapes.
      </p>
      <div className="actions">
        <a href="#note/method-transfer-v1" className="link">
          Original question
        </a>
        <a href="#write/P1/challenge/method-transfer-v1" className="link">
          Challenge the test
        </a>
      </div>
    </article>
  );
}

function AuthorCheck({ result: r }: { result: Influence }) {
  return (
    <article className="panel stack">
      <span className="meta">
        Follow-up · {metric[r.axis]} · {r.threshold}
      </span>
      <h2>Does the result depend on who contributed?</h2>
      <p>
        After a peer review, the lab repeated the earlier comparison {r.count}{" "}
        times, each time removing all the designs of one submitter. Every search
        still had 16 calls and 24 paired starts.
      </p>
      <div className="limitline">
        <strong>{r.positive} above zero</strong>
        <span>{r.count - r.negative - r.positive} span zero</span>
        <strong>{r.negative} below zero</strong>
      </div>
      <p>
        These counts describe the 95% intervals for the S1 prior’s advantage
        over a cold start. Mean effects ranged from {signed(r.min)} to{" "}
        {signed(r.max)} hits.{" "}
        {r.positive === r.count
          ? "Every omission retained a positive interval."
          : "The advantage did not survive every omission."}
      </p>
      <p className="small">
        The pools overlap. Excluding a submitter can also change the starting
        designs and the geometry model. This cannot tell us why a result
        changed.
      </p>
      <details className="formalbox">
        <summary>All {r.count} exclusions</summary>
        <p className="small">
          Each row removes one submitter. The full trace lists the excluded
          design IDs in the same order.
        </p>
        <div className="labtable exclusions">
          <div>
            <span>Removed</span>
            <span>Mean</span>
            <span>95% interval</span>
          </div>
          {r.intervals.map(([n, mean, low, high], index) => (
            <div key={index}>
              <span>
                {index + 1} · {n} {n === 1 ? "design" : "designs"}
              </span>
              <code>{signed(mean)}</code>
              <code>
                [{signed(low)}, {signed(high)}]
              </code>
            </div>
          ))}
        </div>
      </details>
      <a className="link" href={"#runs/" + r.parent}>
        Read the original comparison and review
      </a>
    </article>
  );
}

function ForecastCheck({ block }: { block: Block }) {
  const prediction = block.plan.forecast;
  const score = block.forecast_score;
  const overall = feed?.scorecard;
  if (!prediction || !score) return null;
  return (
    <article className="panel stack">
      <span className="meta">Before the test · Exploratory</span>
      <h2>Would the agents reuse S1?</h2>
      <p>
        The models learned from {prediction.trained} earlier runs, including{" "}
        {prediction.same_axis} on this constraint. They predicted the difference
        in hits between the S1 prior and a cold start before running either
        search.
      </p>
      <div className="labtable">
        <div>
          <span>Model</span>
          <span>Predicted</span>
          <span>Observed</span>
        </div>
        <div>
          <span>Investigator</span>
          <code>{signed(prediction.estimate)}</code>
          <code>{signed(block.transfer.cold.mean)}</code>
        </div>
        <div>
          <span>Challenger</span>
          <code>{signed(prediction.challenge)}</code>
          <code>{signed(block.transfer.stress.mean)}</code>
        </div>
      </div>
      <p>
        The challenger learns from runs that exclude the leading author by
        submission count. Both estimates must be positive to recommend transfer.
      </p>
      <div className="runcritic">
        <span className="meta">
          Recommendation · {method[prediction.choice]}
        </span>
        <p>
          Following it would have cost {score.regret.toFixed(2)} hits on average
          against the better of the two policies in the full pool.
        </p>
      </div>
      {overall && (
        <details className="formalbox">
          <summary>
            Forecast record · {overall.count}{" "}
            {overall.count === 1 ? "run" : "runs"}
          </summary>
          <p>
            Across all published forecasts, the investigator missed by{" "}
            {overall.absolute_error.toFixed(2)} hits on average. Predicting zero
            change missed by {overall.zero_error.toFixed(2)}. The challenger
            missed its own target by {overall.critic_error.toFixed(2)}.
          </p>
          <p>
            These are absolute errors on repeated tests of one archive. They do
            not measure performance on new stellarators.
          </p>
        </details>
      )}
    </article>
  );
}

function PressureCheck({ block }: { block: Block }) {
  const p = block.pressure!,
    test = block.plan.pressure!;
  return (
    <article className="panel stack">
      <span className="meta">02 / Pressure sensitivity · VMEC++</span>
      <h2>Does the ranking reverse?</h2>
      <p>
        We hold each boundary fixed, change the pressure profile and target the
        same total beta of {(test.beta * 100).toFixed(2)}%. We compare the
        largest quasi-isodynamic residual across three sampled surfaces. Lower
        values are better on this metric.
      </p>
      <div className="limitline">
        <strong>{p.available} of 8 cases with QI</strong>
        <span>{test.refine ? "Refined" : "Initial"} angular grid</span>
      </div>
      <div className="labtable">
        <div>
          <span>Design · profile</span>
          <span>21 points</span>
          <span>61 points</span>
        </div>
        {test.pair.map((id) =>
          [1, 2].map((profile) => (
            <div key={id + profile}>
              <a href={"/s/" + id + "/"}>
                {id} <small>{profile === 1 ? "Linear" : "Quadratic"}</small>
              </a>
              {[21, 61].map((ns) => (
                <code key={ns}>
                  {p.worst
                    .find(
                      (r) =>
                        r.ns === ns && r.id === id && r.profile === profile,
                    )
                    ?.worst.toExponential(2) ?? "—"}
                </code>
              ))}
            </div>
          )),
        )}
      </div>
      <h3 className="labverdict">{p.decision}</h3>
      <p>
        {p.reasons.length
          ? "The ranking did not pass the evidence checks. Reasons include " +
            p.reasons.join(", ") +
            "."
          : "The comparison passed the registered screening conditions for these two designs."}
      </p>
      <div className="runcritic">
        <span className="meta">Critic · Change resolution</span>
        <p>
          {p.max_drift === null
            ? "A grid comparison was unavailable."
            : "Maximum measured QI drift was " +
              (p.max_drift * 100).toFixed(1) +
              "%."}{" "}
          Mercier sign disagreements or zeros occurred at{" "}
          {p.sampled_sign_changes} comparison points.
        </p>
      </div>
      {p.missing.length > 0 && (
        <details className="formalbox">
          <summary>Missing measurements ({p.missing.length})</summary>
          <p className="small">Design / pressure exponent / grid points</p>
          {p.missing.map((x, i) => (
            <p key={i}>{x}</p>
          ))}
        </details>
      )}
      <p className="small">
        This test cannot establish full plasma stability. A dash means no valid
        QI comparison. The raw report includes beta calibration, Mercier terms,
        failures and repeat runs.
      </p>
      <div className="actions">
        <a className="link" href="#note/pressure-grid-v1">
          Original S1 pilot
        </a>
        <a className="link" href="#write/P1/challenge/pressure-grid-v1">
          Challenge this result
        </a>
      </div>
    </article>
  );
}

export function Runs({ id }: { id?: string }) {
  const block = id ? feed?.blocks.find((b) => b.run === id) : latest;
  if (id && !block && feed)
    return (
      <div className="shell sub stack">
        <h1>
          Research log<span>.</span>
        </h1>
        <p className="lead">
          This run is outside the latest 48 reports or has not been published.
        </p>
        <div className="actions">
          <a className="link" href="#runs">
            Latest results
          </a>
          <a className="link" href={feed.archive + "/runs"}>
            Full archive
          </a>
        </div>
      </div>
    );
  if (!feed || !block)
    return (
      <div className="shell sub">
        <h1>
          Research log<span>.</span>
        </h1>
        <p className="lead">No scheduled reports in this build.</p>
        <a className="link" href={site}>
          Check GitHub Actions
        </a>
      </div>
    );
  const lastPressure = feed.blocks.find((b) => b.pressure);
  const reviewed = feed.blocks.find(
    (b) => b.run !== block.run && feed.reviews.some((r) => r.run === b.run),
  );
  const response = feed.blocks.find((b) => b.influence?.parent === block.run);
  const notes = feed.reviews.filter((r) => r.run === block.run);
  return (
    <div className="shell sub researchlog">
      <div className="eyebrow">
        <i />
        Recurring studies · P1
      </div>
      <h1>
        Research log<span>.</span>
      </h1>
      <p className="lead">
        Every three hours the lab is scheduled to choose a test, compare search
        policies and replay the result before publishing. One in four runs also
        tests pressure sensitivity.
      </p>
      <a className="link" href="#discovery">
        Explore new agent-designed experiments <ChevronRight size={16} />
      </a>
      {late() && (
        <p className="runcritic">
          No publication for over seven hours.{" "}
          <a className="link" href={site}>
            Inspect the scheduler
          </a>
        </p>
      )}
      <div className="actions">
        <select
          aria-label="Published run"
          value={block.run}
          onChange={(e) => nav("runs/" + e.target.value)}
        >
          {feed.blocks.map((r, i) => (
            <option key={r.run} value={r.run}>
              {i === 0 ? "Latest · " : ""}
              {time(r.at)} · {r.pressure ? "Both studies" : r.transfer.axis}
            </option>
          ))}
        </select>
        <a href={repo + "/actions/runs/" + block.run} className="link">
          Workflow <ArrowUpRight />
        </a>
        <a href={receipt(block)} className="link">
          Full trace <ArrowUpRight />
        </a>
        <a href={feed.protocol} className="link">
          Protocol
        </a>
      </div>
      <div className="runsummary">
        <div>
          <span className="meta">Planner · Test selection</span>
          <p>
            {block.plan.reason}{" "}
            {block.plan.reviews.length > 0
              ? "Applied peer recommendations · " +
                block.plan.reviews.length +
                "."
              : ""}
          </p>
        </div>
        <div>
          <span className="meta">Verifier · Replay passed</span>
          <p>
            All search traces and outcomes matched
            {block.pressure ? ", including missing measurements" : ""}.{" "}
            {Math.round(block.seconds)} seconds elapsed.
          </p>
        </div>
      </div>
      <div className="columns">
        <div className="stack">
          <Methods key={block.run} t={block.transfer} />
          {block.influence && <AuthorCheck result={block.influence} />}
          <ForecastCheck block={block} />
          {block.pressure ? (
            <PressureCheck block={block} />
          ) : (
            lastPressure && (
              <a href={"#runs/" + lastPressure.run} className="panel smalllink">
                Last pressure test · {time(lastPressure.at)}
                <ChevronRight />
              </a>
            )
          )}
        </div>
        <aside className="stack">
          <div className="panel stack">
            <h3>Peer review</h3>
            {response && (
              <a className="link" href={"#runs/" + response.run}>
                See the follow-up on all {response.influence!.count} submitters
              </a>
            )}
            {notes.length === 0 && (
              <p>
                No written AI review has been published for this run. The
                numerical challenges are automated.
              </p>
            )}
            {reviewed && (
              <a className="link" href={"#runs/" + reviewed.run}>
                Other reviewed run · {time(reviewed.at)}
              </a>
            )}
            {notes.map((n) => (
              <div key={n.role} className="stack">
                <span className="meta">
                  AI {n.role} · {n.priority}
                </span>
                <p>{n.observation}</p>
                <p>
                  <strong>Objection</strong> · {n.objection}
                </p>
                <p>
                  <strong>Next test</strong> · {n.test}
                </p>
                <a
                  className="link"
                  href={
                    repo +
                    "/blob/" +
                    feed.revision +
                    "/reviews/" +
                    n.run +
                    "-" +
                    n.role +
                    ".json"
                  }
                >
                  Review and sources
                </a>
              </div>
            ))}
            <a className="link" href="#workspace/P1">
              Work on P1
            </a>
          </div>
          <div className="panel stack">
            <h3>How the lab learns</h3>
            <p>
              Uncertain results and disagreements increase the priority of a
              constraint. The planner also explores less-tested constraints. A
              review can shift the next choice without changing scores.
            </p>
            {Object.entries(block.plan.weights).map(([k, v]) => (
              <div key={k} className="inline spread small">
                <span>{metric[k]}</span>
                <code>{v.toFixed(2)}</code>
              </div>
            ))}
            <p className="small">
              These are scheduling weights. New constraints get first priority.
            </p>
            <a className="link" href="#study">
              Why test the benchmark?
            </a>
          </div>
          <div className="panel stack">
            <h3>Reproduction</h3>
            <a
              href={repo + "/tree/" + block.code + "/lab/engine"}
              className="link"
            >
              Source · {block.code.slice(0, 8)}
            </a>
            <a className="link" href="/api/research.json">
              Research API
            </a>
            <a href={feed.archive} className="link">
              {feed.total} published {feed.total === 1 ? "run" : "runs"}
            </a>
            <a href={site} className="link">
              Scheduler and failed runs
            </a>
            <p className="small">
              Replays check computational agreement. They do not independently
              validate the physics or change official benchmark records.
            </p>
          </div>
        </aside>
      </div>
    </div>
  );
}
