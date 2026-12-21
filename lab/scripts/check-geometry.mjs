import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
import { measure, exactArea, size } from "../lib/geometry.ts";
const seeds = JSON.parse(readFileSync("content/seeds.json"));
const publicBoundary = JSON.parse(readFileSync("public/s2-boundary.json"));
const d = JSON.parse(readFileSync("content/snapshot.json"));
assert.deepEqual(seeds[1].boundary, publicBoundary);
for (const [i, s] of seeds.entries()) {
  assert.ok(d.tracks[i].records.some((r) => r.id === s.submission));
  for (let j = 0; j < 3; j++)
    assert.ok(
      Math.abs(measure(s.boundary, j) - exactArea(s.boundary, j)) < 1e-12,
    );
}
const b = publicBoundary;
// Independent mean from orthogonality in both angles for this fixed signed orientation.
const a2 = Math.abs(
  b.r_cos.reduce(
    (sum, row, m) =>
      sum + m * row.reduce((value, v, k) => value + v * b.z_sin[m][k], 0),
    0,
  ),
);
assert.ok(Math.abs(Math.sqrt(a2) - size(b).minorRadius) < 1e-12);
assert.equal(
  b.n_field_periods,
  3,
  "Adapt the displayed slice angles to this new baseline first.",
);
assert.equal(new Set([0, 1, 2].map((j) => measure(b, j).toFixed(6))).size, 3);
console.log(seeds[1].submission, size(b), "independent integrals agree.");
