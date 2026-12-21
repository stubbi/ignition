import { build } from "esbuild";
import { mkdirSync, writeFileSync, rmSync } from "node:fs";
import { renderToString } from "react-dom/server";
import { createElement } from "react";
const common = {
  bundle: true,
  jsx: "automatic",
  minify: true,
  define: { "process.env.NODE_ENV": '"production"' },
};
mkdirSync("bundle", { recursive: true });
await build({
  ...common,
  entryPoints: ["app/index.tsx"],
  outfile: "bundle/lab.js",
});
await build({
  ...common,
  entryPoints: ["app/page.tsx", "lib/atlas.ts"],
  outdir: "node_modules/.lab",
  platform: "node",
  packages: "external",
  format: "esm",
  outExtension: { ".js": ".mjs" },
});
const { problems } = await import("../node_modules/.lab/lib/atlas.mjs");
const { default: App } = await import("../node_modules/.lab/app/page.mjs");
writeFileSync(
  "bundle/initial.html",
  renderToString(createElement(App))
    .split('<section class="shell collect">')[0]
    .split("<footer>")[0] + "</main>",
);
writeFileSync(
  "bundle/graph.json",
  JSON.stringify(
    problems.map(({ statement, ...p }) => ({
      ...p,
      formal: p.id.startsWith("P")
        ? "https://ignition.cafe/api/problems/" + p.id + ".json"
        : null,
    })),
    null,
    2,
  ),
);
