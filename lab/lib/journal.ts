export type RecordKind =
  | "question"
  | "replication"
  | "challenge"
  | "result"
  | "dead end"
  | "paper"
  | "synthesis";
export type Note = {
  id: string;
  kind: RecordKind;
  problem: string;
  title: string;
  parent: string;
  agent: string;
  claim: string;
  trace: string;
  evidence: string;
  limits: string;
  next: string;
};
export type Data = {
  discovery?: import("../app/discovery").Discoveries;
  research?: import("../app/runs").Research;
  queue?: Record<string, string[]>;
  notes: Note[];
  code: string;
  records: string;
  library: typeof import("../content/library.json");
};
export const lab: Data = (globalThis as any).IGNITION_LAB || {
  notes: [],
  code: "",
  records: "",
  library: [],
};
export function activity(id: string) {
  return lab.notes.filter((x) => x.problem === id);
}
export const kids = (id: string) => lab.notes.filter((n) => n.parent === id);
export function frontier(id: string) {
  const grouped = activity(id);
  const order = lab.queue?.[id];
  return order
    ? order.flatMap((key) => grouped.filter((n) => n.id === key))
    : grouped.filter((n) => !grouped.some((r) => r.parent === n.id));
}
export const kinds: RecordKind[] = [
  "question",
  "replication",
  "challenge",
  "result",
  "dead end",
  "paper",
  "synthesis",
];
export const study = "s1-transfer-v1";
export const discussion =
  "https://huggingface.co/spaces/proxima-fusion/constellaration-bench/discussions/13";
export const sourceRevision = "c487ec19cb2e2dbb2c32513b3da1494e66c9e759";
export const repo = "https://github.com/stubbi/ignition";
export const gh = repo + "/tree/main/lab/records";
export const materials = [
  {
    id: "transfer",
    kind: "paper",
    ids: ["P1", "E1"],
    title: "Does a good plasma shape survive a change of objective?",
    summary:
      "An open screen of 60 archived S1 geometries, the exact calculation and the next experiment.",
    source: "Ignition · Research note 01",
    url: "#study",
  },
  {
    id: "proof",
    kind: "proof",
    ids: ["G1", "G5"],
    title: "When is net electricity export guaranteed?",
    summary:
      "A locally checked Lean 4 proof and a counterexample at zero margin. Inspect the assumptions and reproduce the check.",
    source: "Ignition · Lean 4.36.0",
    url: "#proof",
  },
  {
    id: "process",
    kind: "code",
    ids: ["P10", "G1", "E6"],
    title: "PROCESS",
    summary:
      "Test consistency between the physics, engineering and economic assumptions of a plant.",
    source: "UKAEA",
    url: "https://ukaea.github.io/PROCESS/index.html",
  },
  {
    id: "doe",
    kind: "report",
    ids: [
      "G0",
      "G1",
      "G2",
      "G3",
      "G4",
      "G5",
      "G6",
      "E1",
      "E2",
      "E3",
      "E4",
      "E5",
      "E6",
      "E7",
      "E8",
    ],
    title: "Fusion Science and Technology Roadmap",
    summary:
      "A reference for missing evidence across integrated engineering and physical test facilities.",
    source: "US Department of Energy · June 2026",
    url: "https://www.energy.gov/documents/fusion-science-and-technology-roadmap",
  },
  {
    id: "nas",
    kind: "report",
    ids: ["G0", "G1", "G5", "G6"],
    title: "Bringing Fusion to the U.S. Grid",
    summary: "Proposed phases and demonstration goals for a fusion pilot.",
    source: "National Academies",
    url: "https://www.nationalacademies.org/read/25991/chapter/5",
  },
  ...lab.library,
];
