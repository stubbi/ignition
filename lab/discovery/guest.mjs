// This process has no credentials. All authored code runs inside QuickJS WASM.
// Never hand guest objects, errors, bytecode, modules or callbacks to Node.
import { readFileSync } from "node:fs";
import { getQuickJS } from "quickjs-emscripten";

const input = JSON.parse(readFileSync(0, "utf8"));
const designs = input.noDesigns ? "[]" : readFileSync(new URL("../engine/cohort.json", import.meta.url), "utf8");
const Q = await getQuickJS();

function measure(body, params) {
  const rt = Q.newRuntime();
  rt.setMemoryLimit(48 * 1024 * 1024);
  rt.setMaxStackSize(512 * 1024);
  const end = performance.now() + 1000;
  let interrupted = false;
  rt.setInterruptHandler(() => (interrupted ||= performance.now() > end));
  const vm = rt.newContext();
  try {
    const source = [
      '"use strict"; delete globalThis.Date; delete Math.random;',
      'const calc = Function("x", "designs", ' + (input.tcv ? '"tcv", ' : '') + JSON.stringify('"use strict";\n'+body) + ');',
      'calc(' + JSON.stringify(params) + ',JSON.parse(' + JSON.stringify(designs) + ')' + (input.tcv ? ',' + JSON.stringify(input.tcv) : '') + ');',
    ].join("\n");
    const result = vm.evalCode(source, "trial.js", { type: "global" });
    if (result.error) {
      result.error.dispose();
      return {error: interrupted ? "Time limit exceeded" : "Program error"};
    }
    const value = result.value;
    try {
      if (vm.typeof(value) !== "number") return {error: "Expected a number"};
      const v = vm.getNumber(value);
      return Number.isFinite(v) && Math.abs(v) < 1e15 ? {v} : {error: "Invalid number"};
    } finally { value.dispose(); }
  } finally { vm.dispose(); rt.dispose(); }
}
const rows = [];
for (const x of input.cases) {
  const result = measure(input.code,x);
  rows.push(result);
  if (result.error) break;
}
process.stdout.write(JSON.stringify(rows));
