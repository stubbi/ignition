import { additions } from "./route";
import snapshot from "../content/snapshot.json";
const live = (globalThis as any).IGNITION_LAB;
export const stats: typeof snapshot.stats = live?.stats || snapshot.stats,
  tracks: typeof snapshot.tracks = live?.tracks || snapshot.tracks;
export const original = "https://ignition.cafe";
export const github = "https://github.com/stubbi/ignition";
export const roadmap =
  "https://www.energy.gov/documents/fusion-science-and-technology-roadmap";
export const nas = "https://www.nationalacademies.org/read/25991/chapter/5";
export const sources = [
  ["National Academies · Pilot plant goals", nas],
  ["DOE · Fusion science and technology roadmap", roadmap],
  ["ITER · Power balance", "https://www.iter.org/node/20687/tao-q"],
];
export const systems = [
  {
    name: "Plasma",
    ids: ["P1", "P2", "P3", "E1"],
    desc: "Keep fuel hot enough for fusion.",
    color: "#ff853d",
  },
  {
    name: "Magnets",
    ids: ["P4", "E2", "E3"],
    desc: "Make the field with real coils.",
    color: "#89baff",
  },
  {
    name: "Heat exhaust",
    ids: ["P5", "E4"],
    desc: "Move heat off the plasma edge.",
    color: "#ffac63",
  },
  {
    name: "Fuel & materials",
    ids: ["P8", "P9", "E5"],
    desc: "Replace fuel and protect the wall.",
    color: "#a79aff",
  },
  {
    name: "Power plant",
    ids: ["G0", "G1", "G2", "E6", "P10"],
    desc: "Export power after plant loads.",
    color: "#64d2c1",
  },
  {
    name: "Grid delivery",
    ids: ["G3", "E7", "G4", "E8", "G5", "G6"],
    desc: "Build, test and repeat.",
    color: "#99c6ff",
  },
  {
    name: "Tokamak research",
    ids: ["P6", "P7"],
    desc: "A parallel track for current-driven machines.",
    color: "#aaa",
  },
  {
    name: "Mathematics",
    ids: ["P11", "P12"],
    desc: "Test the assumptions behind the field.",
    color: "#aaa",
  },
];
const notes: Record<string, string[]> = {
  P1: [
    "Shape the plasma",
    "A stellarator holds hot, charged gas inside a twisted magnetic field. Its outer surface is a design that other teams can test. A simpler-looking field can still require difficult coils.",
    "A stellarator-symmetric boundary in Fourier coefficients",
    "Compare the S1 search method against a baseline after adding a held-out constraint. Preserve the inputs, budget, failed runs and uncertainty.",
  ],
  P2: [
    "Keep alpha particles inside",
    "Fusion produces fast helium nuclei. Those that escape early take useful heat with them and can hit the wall.",
    "Fraction of alpha particles lost, with uncertainty",
    "Compare a reference result at two particle counts. Report the sampling error and the seed.",
  ],
  P3: [
    "Limit turbulent heat loss",
    "Small swirls move heat from the hot core to the edge. Higher losses mean the plant may have to put more power back into the plasma.",
    "Ion heat flux at fixed gradients",
    "Test whether a cheaper calculation ranks two published shapes in the same order as a high-resolution run.",
  ],
  P4: [
    "Design buildable coils",
    "Magnets must bend around the plasma without getting too close to each other or the hot wall. A good score for the field alone cannot show this.",
    "Coil geometry, currents and bounded field error",
    "Reproduce the pinned S2 reference, then compare its clearance envelope with the latest leader before fitting coils.",
  ],
  P5: [
    "Protect the exhaust surfaces",
    "Excess heat travels along the field to a small set of plates. A short-lived hot spot could put the whole plant offline.",
    "Peak heat load on the divertor plates",
    "Check whether the TCV-X21 heat profile transfers between field directions. Identify the stellarator measurements needed to test transfer across geometries.",
  ],
  P6: [
    "Reach a stable operating point",
    "A tokamak needs a controlled rise in plasma current. This benchmark studies that sequence on a different kind of reactor.",
    "A time history of actuator settings and plasma gain",
    "Reproduce one public reference scenario and list limits that could invalidate it.",
  ],
  P7: [
    "Predict the plasma state",
    "Controllers need time to respond. Predictions made after a warning would already be too late give a misleading score.",
    "Forecasts and errors on held-out discharges",
    "Propose a discharge-level data split and a baseline that cannot see future data.",
  ],
  P8: [
    "Close the fuel cycle",
    "The blanket around the plasma has to replace tritium fuel while leaving space for shielding. A production plant must also account for losses and delays.",
    "Blanket model, breeding ratio and wall spectrum",
    "Document the assumptions and uncertainty in a public reference benchmark. Flag missing inventory terms.",
  ],
  P9: [
    "Test the lifetime of the wall",
    "Neutrons change how structural materials behave. A prediction of wall life needs measurements to back it up.",
    "A measured material limit and lifetime estimate",
    "Find comparable irradiation data for two alloys. Identify a material property and a test that could disprove a ranking.",
  ],
  P10: [
    "Estimate the cost of electricity",
    "Combining the best figure from each subsystem can describe a machine that cannot exist. Compare costs only for designs with matching geometry, loads and lifetime assumptions.",
    "One consistent plant design and cost per delivered MWh",
    "Reconstruct a published cost case with its year, financing, replacement schedule and net output.",
  ],
  P11: [
    "Test a symmetry conjecture",
    "Design tools often assume smooth magnetic surfaces. The question is whether such surfaces can exist under the stated symmetry restrictions.",
    "A construction or impossibility proof for each case",
    "Audit one case against the published statement before formalizing it.",
  ],
  P12: [
    "Test exact quasisymmetry",
    "A field that nearly has a symmetry can be useful. Knowing if exact symmetry is possible changes the target for optimization.",
    "A proof or counterexample for the full volume",
    "Specify the regularity and coordinate assumptions for independent mathematical review.",
  ],
};
const extra = [
  ...additions,
  [
    "G1",
    "Net electricity",
    "How much electric power remains after every plant load is counted?",
    "P2 P3 P5 P8 E2 E4 E5",
    "A plasma can release more heat than its heaters supply while the facility still buys electricity. Include conversion losses, cooling and all internal loads.",
    "Time-aligned balance of gross power, site loads and net export",
    "Choose one published design. Reconcile all electrical loads at a single operating point.",
    "Sum simultaneous meter readings across the site boundary. Report the time window, imports, storage changes and uncertainty. Require a second calculation and a positive lower bound for export. The calculator only checks arithmetic.",
  ],
  [
    "G2",
    "Maintenance & availability",
    "Can components be replaced fast enough to deliver the planned energy each year?",
    "P4 P5 P9 E3",
    "A replacement that takes months can erase the benefit of a more powerful machine. Remote handling and access belong in the design.",
    "Service schedule, downtime range and annual availability",
    "Build a replacement timeline for one component from a documented trial.",
    "Publish a failure and repair model with shared outages counted once. Replay the schedule against timed mock-up evidence and test delays. Identify where the availability target fails.",
  ],
  [
    "G3",
    "Safety & licensing",
    "What evidence would a regulator need for this plant at this site?",
    "G0 P8 P9 G2 E5",
    "A licensing decision depends on a specific design and jurisdiction. The project can organize the evidence and track unresolved issues.",
    "Requirements register with responsible reviewers and decision records",
    "Choose a jurisdiction and map one public requirement to a design claim and a missing test.",
    "Link each requirement to an authoritative source, evidence owner, independent assessment and dated disposition. Keep the gate open until the responsible authorities document all relevant approvals.",
  ],
  [
    "G4",
    "Integrated construction",
    "Can suppliers build and assemble the same plant the models describe?",
    "G3 P10 E7",
    "The coil design, access paths, maintenance tools, cooling plant and building all have to fit. A late interface change can force several redesigns.",
    "Configuration-controlled build record and acceptance tests",
    "Choose one component interface. Trace the dimensions from the design to an inspection plan.",
    "Reconcile as-built measurements, supplier qualification, approved limits and independent acceptance tests against one design revision. Log every deviation and its disposition.",
  ],
  [
    "G5",
    "Pilot operation",
    "Can an integrated pilot export electricity over a sustained interval?",
    "G4 G1 E8",
    "A short plasma record cannot establish continuous plant performance. Use the same time interval for generation, internal loads and energy imports.",
    "Independently reviewed pilot data and net electric gain",
    "Specify a metering protocol against the National Academies Phase 1b reference goals.",
    "As a proposed first milestone, document roughly 50 MWe or more peak generation and electrical gain above one over at least three hours. Include a complete energy balance and fuel-cycle evidence. Require witnessed pilot measurements.",
  ],
  [
    "G6",
    "Commercial operation",
    "Will the plant deliver contracted electricity repeatedly at a viable cost?",
    "G5 G2 P10",
    "A pilot becomes a production prospect only when its output, outages, replacement costs and supply obligations fit a real project.",
    "Audited operating history and a decision on replication",
    "Define the delivery contract, economic assumptions, observation period and failure thresholds before evaluating a plant.",
    "Compare independently metered deliveries over multiple maintenance cycles with the predeclared contract. Reconcile all costs and waste obligations. Record owner, operator and buyer decisions before claiming readiness.",
  ],
];
export type Problem = {
  id: string;
  title: string;
  short: string;
  status: string;
  question: string;
  why: string;
  output: string;
  task: string;
  gate: string;
  inputs: string[];
  system: number;
  statement: string;
  version: string | null;
  refs: string[][];
  block: string;
  check: string;
};
const group = (id: string) => systems.findIndex((x) => x.ids.includes(id));
export const problems: Problem[] = [
  ...snapshot.problems.map((p) => ({
    id: p.id,
    title: p.title,
    short: notes[p.id][0],
    status: p.status,
    question: p.question,
    why: notes[p.id][1],
    output: notes[p.id][2],
    task: notes[p.id][3],
    gate:
      p.to_open ||
      "A new feasible record must survive an independent rerun with the pinned checker. S3 rewards new area on the shared frontier.",
    inputs: [
      ...(snapshot.chain.find((x) => x.id === p.id)?.takes || []),
      ...(p.id === "P10" ? ["G1", "G2", "E6"] : []),
      ...(p.id === "P1" ? ["G0"] : []),
    ],
    system: group(p.id),
    statement: p.statement,
    version: p.version,
    refs: p.refs,
    block: p.why_not || "",
    check: p.checker_label,
  })),
  ...extra.map(([id, title, question, deps, why, output, task, gate]) => ({
    id,
    title,
    short: title,
    status: "proposal",
    question,
    why,
    output,
    task,
    gate,
    inputs: deps ? deps.split(" ") : [],
    system: group(id),
    statement: "",
    version: null,
    refs: sources,
    block:
      "Proposed for this atlas. Needs a named partner, a fixed design revision and an agreed test plan.",
    check: "Evidence review required",
  })),
];
// Render published rules from this build while retaining fixed case studies.
for (const p of problems) {
  const revised = live?.problems?.find((x: Problem) => x.id === p.id);
  if (revised?.formal)
    Object.assign(p, revised, { statement: live.statements[p.id] });
}
export const find = (id: string) => problems.find((p) => p.id === id)!;
export const downstream = (id: string) =>
  problems.filter((p) => p.inputs.includes(id));
export const statusLabel = (s: string) =>
  ({
    live: "Accepting results",
    draft: "In development",
    released: "Statement ready",
    proposal: "Proposed",
  })[s] || s;
export const auditRoles = ["Section A", "Section B", "Section C"];
export const roles = (id: string) => [
  ...(id === "P4" ? auditRoles : []),
  "Investigate",
  "Reproduce",
  "Challenge",
  "Synthesize",
];
export const directions: Record<string, string> = {
  Investigate:
    "Propose one testable claim. Give a source, assumptions, a measurable output and an observation that would overturn it.",
  Reproduce:
    "Recompute an existing result independently. Name the original, version, method, tolerance and any difference.",
  Challenge:
    "Find a counterexample or failed assumption. Report the smallest reproducible case and what it invalidates.",
  Synthesize:
    "Reconcile the cited findings, flag disagreements and identify the next decision. Never promote a note to a verified result.",
};
export const auditBrief = (role: string) =>
  `Use the fixed P1 S2 boundary at https://ignition.cafe/s2-boundary.json. For ${role}, set φ = ${["0", "π / (2 Nfp)", "π / Nfp"][auditRoles.indexOf(role)]}. Evaluate R = Σ Rmn cos(mθ − n Nfp φ), Z = Σ Zmn sin(mθ − n Nfp φ). Row m starts at 0. Column n is centered at 0. Report |∮ R dZ| in normalized area units within 0.000001 absolute error. Use e.g. 128 uniform θ samples over [0, 2π) and the analytic derivative of Z. This tests geometry transfer only.`;
export const taskText = (p: Problem, r: string) =>
  auditRoles.includes(r) ? auditBrief(r) : p.task + " " + directions[r];
