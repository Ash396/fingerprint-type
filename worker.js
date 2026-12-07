// Fingerprint Type: runs the Python engine (engine.py, card.py) inside the browser with Pyodide.
// Everything happens on the visitor's own computer. No fingerprint is ever sent anywhere.
const params = new URL(self.location.href).searchParams;
const PYODIDE = params.get("pyodide") || "https://cdn.jsdelivr.net/pyodide/v0.29.3/full/";
const FILES = ["engine.py", "card.py", "api.py", "hershey_futural.json"];
const VERSION = params.get("v") || "";

importScripts(PYODIDE + "pyodide.js");

const say = (text) => postMessage({ progress: text });
let api;
const ready = (async () => {
  say("Starting Python…");
  const py = await loadPyodide({ indexURL: PYODIDE });
  say("Loading image tools…");
  await py.loadPackage(["numpy", "scipy", "scikit-image", "matplotlib", "pillow"], { messageCallback: () => {} });
  say("Loading the letter engine…");
  py.FS.mkdirTree("/app");
  for (const f of FILES) {
    const r = await fetch("py/" + f + (VERSION ? "?v=" + VERSION : ""));
    if (!r.ok) throw new Error("missing file py/" + f);
    py.FS.writeFile("/app/" + f, new Uint8Array(await r.arrayBuffer()));
  }
  py.runPython("import sys; sys.path.insert(0, '/app'); import matplotlib; matplotlib.use('Agg'); import api");
  api = py.pyimport("api");
  say("Ready");
  postMessage({ ready: true });
})().catch((e) => postMessage({ failed: String(e && e.message || e) }));

onmessage = async (e) => {
  const { id, fn, args } = e.data;
  try {
    await ready;
    let out;
    if (fn === "scan") out = api.scan(args[0]);
    else if (fn === "letter") out = api.letter(args[0]);
    else if (fn === "card") {
      const b = api.make_card(args[0], args[1]);
      out = b.toJs();
      b.destroy();
      postMessage({ id, out }, [out.buffer]);
      return;
    } else if (fn === "forget") out = api.forget();
    postMessage({ id, out });
  } catch (err) {
    postMessage({ id, error: String(err && err.message || err) });
  }
};
