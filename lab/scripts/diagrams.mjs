import { writeFileSync as write } from "node:fs";
const { cos, sin, PI } = Math,
  T = 2 * PI;
const seq = (n, fn) => Array.from({ length: n }, (_, i) => fn(i, i / n));
const wrap = (inner, c, w = 150, h = 96) =>
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${w} ${h}" fill="none" stroke="${c}" stroke-width="0.85" stroke-linecap="round" stroke-linejoin="round">${inner}</svg>`;
const path = (pts, o = 1, w = 0.85, fill = "none") =>
  `<path d="M${pts.map((p) => p.map((x) => +x.toFixed(2)).join(" ")).join("L")}" stroke-width="${w}" opacity="${o}" fill="${fill}"/>`;
const curve = (n, f, o, w) =>
  path(
    seq(n + 1, (i) => f(i / n)),
    o,
    w,
  );
const ring = (u, v) => {
  const a = T * u,
    b = T * v,
    tw = 3 * a + 1.6;
  const r = 42 + 16 * cos(b) + 3.6 * cos(tw + b),
    z = 16 * sin(b) + 7 * sin(tw);
  const x = r * cos(a),
    y = r * sin(a) * 0.51 + z * 0.91;
  return [75 + 0.98 * x + 0.2 * y, 48 + y * 0.9 - 0.17 * x];
};
const colors = [
  "#ff853c",
  "#8abaff",
  "#f8b366",
  "#ae9bfc",
  "#68dfc4",
  "#9ccaff",
];
let icon = [];
icon.push(
  seq(22, (i, v) => curve(120, (u) => ring(u, v), 0.75, 0.65)).join("") +
    seq(30, (i, u) => curve(36, (v) => ring(u, v), 0.5, 0.65)).join(""),
);
icon.push(
  seq(9, (i) => {
    let t = (i - 4) / 4;
    const loop = (delta, k) =>
      curve(
        48,
        (j) => {
          const a = j * T;
          return [
            75 +
              t * 38 +
              delta +
              (21 + k) * cos(a) +
              9 * sin(a) -
              4 * cos(2 * a + t),
            47 - 12 * t + (29 + k) * sin(a) - 4 * cos(a),
          ];
        },
        0.95,
        0.85,
      );
    return loop(-1, 0) + loop(1, 0) + loop(1, 2);
  }).join(""),
);
icon.push(
  seq(18, (i, v) =>
    curve(
      40,
      (u) => [
        75 + (u - 0.5) * (100 - 45 * v),
        10 + v * 20 + 52 * Math.pow(1 - Math.abs(2 * u - 1), 2) - 8 * v,
      ],
      0.87,
      0.74,
    ),
  ).join("") +
    seq(8, (i, v) =>
      [-1, 1]
        .map((d) =>
          path(
            [
              [75 + d * (8 + v * 3), 72],
              [75 + d * (42 + v * 5), 48 + v * 15],
              [75 + d * (54 + v * 5), 52 + v * 16],
              [75 + d * (20 + v * 3), 81],
            ],
            0.87,
            0.75,
          ),
        )
        .join(""),
    ).join(""),
);
icon.push(
  seq(4, (i) => {
    const y = 66 - i * 14,
      f = (x, z) => [75 + 49 * (x - z), y + 22 * (x + z - 1)];
    return (
      path([f(0, 0), f(1, 0), f(1, 1), f(0, 1), f(0, 0)], 1, 1, "#101115") +
      seq(
        11,
        (_, v) =>
          path([f(v, 0), f(v, 1)], 0.59, 0.66) +
          path([f(0, v), f(1, v)], 0.59, 0.66),
      ).join("") +
      path(
        [
          [26, y],
          [26, y + 3],
          [75, y + 25],
          [124, y + 3],
          [124, y],
        ],
        0.9,
        1,
      )
    );
  }).join(""),
);
icon.push(
  seq(7, (i) => {
    const x = 38 + 11 * i,
      y = 58 - 3 * i,
      r = 13 + i * 3.1;
    const f = (a, k = 1) => [x + 0.52 * r * k * cos(a), y + r * k * sin(a)];
    return (
      curve(60, (u) => f(u * T), 1, 1) +
      curve(60, (u) => [f(u * T)[0] + 3, f(u * T)[1]], 0.9, 0.75) +
      seq(20, (_, u) =>
        path(
          [f(u * T), f(u * T - 0.4, 0.54), f(u * T - 0.55, 0.29)],
          0.65,
          0.65,
        ),
      ).join("")
    );
  }).join("") +
    path(
      [
        [18, 63],
        [117, 35],
      ],
      0.95,
      2,
    ),
);
function tower(x, y, k) {
  const pt = (a, b) => [x + a * k, y + b * k];
  return [-1, 1]
    .map((d) => {
      const f = (a, b) => pt(a * d, b);
      return (
        path(
          [
            f(18, 76),
            f(6, 43),
            f(6, 21),
            f(0, 0),
            f(10, 13),
            f(23, 18),
            f(-5, 18),
          ],
          1,
          1,
        ) +
        path([f(6, 26), f(30, 34), f(-6, 34)], 1, 1) +
        path(
          [f(18, 76), f(-12, 60), f(6, 43), f(-6, 34), f(6, 18), f(-3, 10)],
          1,
          0.8,
        ) +
        path([f(19, 77), f(8, 44), f(7, 18)], 1, 0.8) +
        [18, 34]
          .map(
            (b) =>
              curve(
                32,
                (u) =>
                  pt(
                    (b === 18 ? 23 : 30) * d + d * 46 * u,
                    b + 6 + 13 * u * (1 - u) - u * 3,
                  ),
                0.9,
                0.8,
              ) +
              path(
                [f(b === 18 ? 23 : 30, b), f(b === 18 ? 23 : 30, b + 6)],
                1,
                2,
              ),
          )
          .join("")
      );
    })
    .join("");
}
icon.push(tower(74, 7, 1));
icon.forEach((s, i) =>
  write("public/system-" + i + ".svg", wrap(s, colors[i])),
);
write(
  "public/favicon.svg",
  wrap(
    seq(24, (i, u) => {
      let a = u * T;
      return path(
        [
          [24 + 10 * cos(a), 24 + 10 * sin(a)],
          [24 + 21 * cos(a + 0.36), 24 + 21 * sin(a + 0.36)],
        ],
        1,
        2.4,
      );
    }).join(""),
    "#ff7130",
    48,
    48,
  ),
);
