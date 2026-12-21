// Treat adapter and coupling code as data. Give the guest no bindings to the host.
import { readFileSync } from "node:fs";
import { getQuickJS } from "../discovery/node_modules/quickjs-emscripten/dist/index.mjs";
const {body,input}=JSON.parse(readFileSync(0,"utf8"));
const lib=await getQuickJS();
const rt=lib.newRuntime();
rt.setMemoryLimit(110*1024*1024);
rt.setMaxStackSize(512*1024);
let interrupted=false;
const deadline=performance.now()+2400;
rt.setInterruptHandler(()=>interrupted ||= performance.now()>deadline);
const vm=rt.newContext();
try{
 const code='"use strict";delete globalThis.Date;delete Math.random;const job=Function("x",'+JSON.stringify('"use strict";\n'+body)+');JSON.stringify(job(JSON.parse('+JSON.stringify(JSON.stringify(input))+')));';
 const r=vm.evalCode(code,"adapter.js");
 if(r.error){r.error.dispose();throw new Error("Guest failed");}
 try {
  if(vm.typeof(r.value)!=="string")throw new Error("Invalid output");
  const result=vm.getString(r.value);
  if(result.length>8000000)throw new Error("Too large");
  process.stdout.write(result);
 } finally {r.value.dispose();}
}finally{vm.dispose();rt.dispose();}
