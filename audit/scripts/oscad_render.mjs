// Render ONE OpenSCAD model with the official OpenSCAD CLI, compiled to WASM.
//
// The sandbox used for this audit cannot install the native OpenSCAD binary
// (see audit/METHODS.md "toolchain"), so the official OpenSCAD 2025.01.19
// WASM build from the openscad-wasm-prebuilt npm package is used instead.  It
// is the real OpenSCAD front end + geometry backends (Manifold / CGAL), not a
// re-implementation.
//
// One process = one model: Emscripten tears the runtime down after callMain(),
// so a process can only render once.  The python driver handles batching.
//
// Usage:
//   node oscad_render.mjs --code <file.scad> --stl <out.stl> --bosl2 <dir>
//                         [--backend Manifold|CGAL] [--timeout 90]
// Prints a single JSON object on stdout.

import fs from 'fs';
import path from 'path';
import { createOpenSCAD } from '/tmp/oscadwb/package/dist/openscad.js';

function arg(name, def = null) {
  const i = process.argv.indexOf('--' + name);
  return i >= 0 ? process.argv[i + 1] : def;
}

const codeFile = arg('code');
const stlOut = arg('stl');
const bosl2Dir = arg('bosl2');
const backend = arg('backend', 'Manifold');
const pulleyLib = arg('pulley', null);   // diagnostic only: supply the missing pulley library

const code = fs.readFileSync(codeFile, 'utf8');
const needsBosl2 = /include\s*<BOSL2\//.test(code) || /use\s*<BOSL2\//.test(code);

const log = [];
const errs = [];
let osc;
try {
  osc = await createOpenSCAD({ print: (t) => log.push(t), printErr: (t) => errs.push(t) });
} catch (e) {
  console.log(JSON.stringify({ ok: false, error_class: 'WASM_INIT_FAILED', detail: String(e).slice(0, 500) }));
  process.exit(0);
}
const inst = osc.getInstance();
const FS = inst.FS;

function mkdirp(p) { try { FS.mkdir(p); } catch (e) { /* exists */ } }
function mountScad(hostDir, vmDir) {
  for (const e of fs.readdirSync(hostDir, { withFileTypes: true })) {
    if (e.name === '.git' || e.name === 'images' || e.name === 'examples' || e.name === 'tutorials' || e.name === 'tests') continue;
    const hp = path.join(hostDir, e.name), vp = vmDir + '/' + e.name;
    if (e.isDirectory()) { mkdirp(vp); mountScad(hp, vp); }
    else if (e.name.endsWith('.scad')) FS.writeFile(vp, new Uint8Array(fs.readFileSync(hp)));
  }
}

if (needsBosl2) {
  mkdirp('/libraries');
  mkdirp('/libraries/BOSL2');
  mountScad(bosl2Dir, '/libraries/BOSL2');
}
if (pulleyLib && fs.existsSync(pulleyLib)) {
  mkdirp('/libraries');
  FS.writeFile('/libraries/pulley-generator.scad', new Uint8Array(fs.readFileSync(pulleyLib)));
}
mkdirp('/work');
FS.writeFile('/work/model.scad', code);

const t0 = Date.now();
let rc = 0;
let threw = null;
try {
  rc = inst.callMain(['/work/model.scad', '-o', '/work/out.stl', '--backend', backend, '--export-format', 'binstl']);
} catch (e) {
  threw = String(e);
  rc = typeof e === 'number' ? e : -1;
}
const ms = Date.now() - t0;

let stlBytes = 0;
let stlPath = null;
try {
  const st = FS.stat('/work/out.stl');
  stlBytes = st.size;
  if (stlBytes > 0) {
    const data = FS.readFile('/work/out.stl', { encoding: 'binary' });
    fs.writeFileSync(stlOut, Buffer.from(data));
    stlPath = stlOut;
  }
} catch (e) { /* no STL produced */ }

const errText = errs.join('\n');
const outText = log.join('\n');
const ERROR_LINE = /^(ERROR|Parse error|WARNING: Ignoring|ERROR:)/m;
const errorClass = (() => {
  if (threw && /WebAssembly\.Table|is not a function|RuntimeError|Cannot read propert/i.test(threw)) return 'WASM_CRASH';
  if (threw && /out of memory|Cannot enlarge memory|abort/i.test(threw)) return 'OOM';
  if (/Parser error|syntax error|Parse error/i.test(errText)) return 'PARSE_ERROR';
  if (/ERROR: (Object may not be a|The given mesh is not closed|CGAL error|Assertion)/i.test(errText)) return 'GEOMETRY_ERROR';
  if (/ERROR/i.test(errText)) return 'EVAL_ERROR';
  if (/WARNING/i.test(errText)) return 'WARNINGS_ONLY';
  return 'NONE';
})();
const warnings = (errText.match(/WARNING/g) || []).length;
const ok = rc === 0 && stlBytes > 0;

console.log(JSON.stringify({
  ok,
  rc,
  threw: threw ? threw.slice(0, 300) : null,
  error_class: ok ? (warnings ? 'WARNINGS_ONLY' : 'NONE') : errorClass,
  warnings,
  ms,
  stl_bytes: stlBytes,
  stl: stlPath,
  backend,
  needs_bosl2: needsBosl2,
  stdout: outText.slice(-1200),
  stderr: errText.slice(-2500),
}));
