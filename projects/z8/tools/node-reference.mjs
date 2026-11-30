// node-reference.mjs — the test262 host contract on Node 22.
//
// The runner composes a test (harness + test, and the strict directive) into
// one program and starts the engine with
//
//     node-reference.mjs COMPOSED TEST_PATH GOAL
//
// GOAL is `script` or `module`. A script runs as a vm.Script and a module as
// a vm.SourceTextModule, both in a fresh realm that provides what test262
// requires of a host: `print` and `$262` (evalScript, global, createRealm,
// detachArrayBuffer, gc). Relative imports resolve against TEST_PATH, so the
// suite's `_FIXTURE.js` files load as modules even though COMPOSED lives in
// the runner's scratch directory.
//
// This is reference-mode host code only: `z8 --test262 --reference` uses it
// to validate the runner against Node (DESIGN.md §9.2). The engine z8 builds
// provides the same contract itself.

import vm from 'node:vm';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const [composedPath, testPath, goal] = process.argv.slice(2);
if (!composedPath || !testPath) {
  console.error('usage: node-reference.mjs COMPOSED TEST_PATH script|module');
  process.exit(2);
}

const source = fs.readFileSync(composedPath, 'utf8');
const testURL = pathToFileURL(path.resolve(testPath)).href;

// One new realm, with the test262 host API on its global. `context` is the
// global object's context; `realm` is what `$262` hands back for a second one.
function makeRealm() {
  const sandbox = {};
  const context = vm.createContext(sandbox);
  sandbox.print = (text) => console.log(String(text));
  sandbox.console = console;
  const global = vm.runInContext('globalThis', context);
  const realm = {
    context,
    global,
    evalScript(code) {
      return vm.runInContext(code, context);
    },
    detachArrayBuffer(buffer) {
      structuredClone(buffer, { transfer: [buffer] });
    },
    gc() {
      if (typeof global.gc === 'function') global.gc();
    },
    createRealm() {
      return makeRealm();
    },
  };
  sandbox.$262 = realm;
  return realm;
}

// Scripts run in the driver's own global: Node's vm contexts cannot be made
// non-extensible, and test262's global-code tests call
// `Object.preventExtensions(this)`. A module runs in a fresh vm context,
// where `this` is undefined and realms are what `$262.createRealm` returns.
const moduleRealm = makeRealm();
const modules = new Map();

// The script host contract: the test's `this` is this process's global, and
// `$262.evalScript` is another script in the same global environment.
const scriptHost = {
  global: globalThis,
  evalScript(code) {
    return vm.runInThisContext(code);
  },
  detachArrayBuffer(buffer) {
    structuredClone(buffer, { transfer: [buffer] });
  },
  gc() {
    if (typeof global.gc === 'function') global.gc();
  },
  createRealm() {
    return makeRealm();
  },
};
globalThis.print = (text) => console.log(String(text));
globalThis.$262 = scriptHost;

// test262's host contract has no verdict for a rejection nobody observed:
// `import(import(...))` and the Promise tests leave one on purpose, and the
// test's own assertions decide the outcome. Without this Node kills the
// process at the end of the tick (--unhandled-rejections=throw).
process.on('unhandledRejection', () => {});

// Load another module by a specifier relative to the referring module (or to
// the test itself), as ESM. Missing files and unresolvable specifiers throw,
// which is what a `negative: { phase: resolution }` test expects.
async function loadModule(specifier, referrer) {
  let url;
  try {
    url = new URL(specifier, referrer).href;
  } catch {
    throw new SyntaxError(`cannot resolve module specifier '${specifier}'`);
  }
  const cached = modules.get(url);
  if (cached) return cached;
  const filename = fileURLToPath(url);
  const code = fs.readFileSync(filename, 'utf8');
  const mod = new vm.SourceTextModule(code, {
    identifier: url,
    context: moduleRealm.context,
    importModuleDynamically: (spec, ref) => importDynamic(spec, ref.identifier),
  });
  modules.set(url, mod);
  return mod;
}

async function ensureLinked(mod) {
  if (mod.status === 'unlinked') {
    await mod.link((specifier, referrer) => loadModule(specifier, referrer.identifier));
  }
  return mod;
}

// `import('./x.js')` (from a script or a module): load, link and evaluate the
// target so the promise resolves with a namespace whose bindings are live.
async function importDynamic(specifier, referrer) {
  const mod = await loadModule(specifier, referrer);
  await ensureLinked(mod);
  if (mod.status === 'linked') {
    await mod.evaluate();
  }
  return mod;
}

function report(error) {
  const name = error && error.name ? error.name : 'Error';
  const message = error && error.message ? error.message : String(error);
  console.error(`${name}: ${message}`);
}

try {
  if (goal === 'module') {
    const mod = new vm.SourceTextModule(source, {
      identifier: testURL,
      context: moduleRealm.context,
      importModuleDynamically: (spec, ref) => importDynamic(spec, ref.identifier),
    });
    modules.set(testURL, mod);
    await ensureLinked(mod);
    await mod.evaluate();
  } else {
    vm.runInThisContext(source, {
      filename: testURL,
      importModuleDynamically: (specifier) => importDynamic(specifier, testURL),
    });
  }
} catch (error) {
  report(error);
  process.exit(1);
}
