// Fingerprint Type — front end
const $ = (s) => document.querySelector(s);
const SVGNS = "http://www.w3.org/2000/svg";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const ease = (t) => 1 - Math.pow(1 - t, 3);
const VIEW = "0.06 0.06 0.88 0.88";       // the part of each letter tile we show

const state = { sid: null, data: null, letters: {}, style: "bubble", busy: false, lastStamp: null };

function svg(tag, attrs = {}, parent) {
  const el = document.createElementNS(SVGNS, tag);
  for (const k in attrs) el.setAttribute(k, attrs[k]);
  if (parent) parent.appendChild(el);
  return el;
}
function animate(ms, fn) {
  return new Promise((done) => {
    const t0 = performance.now();
    const tick = (now) => {
      const t = Math.min(1, (now - t0) / ms);
      fn(t);
      t < 1 ? requestAnimationFrame(tick) : done();
    };
    requestAnimationFrame(tick);
  });
}
const setStatus = (s) => ($("#status").textContent = s);

// ------------------------------------------------------------------ the Python engine (in a Web Worker)
const page = new URLSearchParams(location.search);
const worker = new Worker("worker.js" + (page.get("pyodide") ? "?pyodide=" + encodeURIComponent(page.get("pyodide")) : ""));
const calls = new Map();
let nextId = 0;
worker.onmessage = (e) => {
  const m = e.data;
  if (m.progress) return engineStatus(m.progress === "Ready" ? "ready" : "starting",
                                      "Loading the tool… " + m.progress.replace("…", "").toLowerCase());
  if (m.failed) return engineStatus("error", "The tool couldn't load. Check your connection and refresh.");
  const c = calls.get(m.id);
  if (!c) return;
  calls.delete(m.id);
  m.error ? c.reject(new Error(m.error)) : c.resolve(m.out);
};
function call(fn, ...args) {
  return new Promise((resolve, reject) => {
    const id = ++nextId;
    calls.set(id, { resolve, reject });
    worker.postMessage({ id, fn, args });
  });
}
function engineStatus(status, text) {
  const el = $("#engineStatus");
  el.dataset.status = status;
  el.textContent = text;
  el.hidden = status === "ready";           // only shown while the tool is loading (or if it failed)
}

// ------------------------------------------------------------------ grid
function buildGrid() {
  const grid = $("#grid");
  grid.innerHTML = "";
  "ABCDEFGHIJKLMNOPQRSTUVWXYZ".split("").forEach((ch, i) => {
    const t = document.createElement("div");
    t.className = "tile" + (state.style === "bubble" ? " bold" : "");
    t.id = "tile-" + ch;
    t.innerHTML = `<span class="n">${i + 1}. ${ch}</span>`;
    grid.appendChild(t);
  });
}

// line letter as SVG: one short segment per sample so thickness can swell
function drawLines(svgEl, L, base = 0.012, upto = 1) {
  svgEl.querySelectorAll("line").forEach((n) => n.remove());
  L.lines.forEach((s) => {
    const n = Math.max(1, Math.floor((s.points.length - 1) * upto));
    for (let i = 0; i < n; i++) {
      const [x1, y1] = s.points[i], [x2, y2] = s.points[i + 1];
      svg("line", { x1, y1, x2, y2, stroke: "#141412", "stroke-width": base * s.widths[i],
                    "stroke-linecap": "round" }, svgEl);
    }
  });
}

async function revealLetter(ch, L) {
  const tile = $("#tile-" + ch);
  tile.classList.add("busy");
  const lines = svg("svg", { viewBox: VIEW, class: "lines" }, tile);
  const ink = await inkCanvas(L);
  tile.appendChild(ink.canvas);
  const ghost = svg("g", {}, lines);
  const colour = (a) => a.type === "terminal" ? "#c2410c" : a.type === "junction" ? "#1d4ed8" : "#141412";
  const dots = L.anchors.map((a) => a.snap === "none"
    ? svg("circle", { cx: a.start[0], cy: a.start[1], r: 0.014, fill: "none", stroke: "#9a978f", "stroke-width": 0.006 }, ghost)
    : svg("circle", { cx: a.start[0], cy: a.start[1], r: 0.013, fill: colour(a) }, ghost));
  // 1. template points slide to the fingerprint's minutiae
  showOnPrint(L);
  await animate(380, (t) => {
    const e = ease(t);
    L.anchors.forEach((a, i) => {
      dots[i].setAttribute("cx", a.start[0] + (a.end[0] - a.start[0]) * e);
      dots[i].setAttribute("cy", a.start[1] + (a.end[1] - a.start[1]) * e);
    });
  });
  // 2. strokes draw themselves, swelling where minutiae are dense
  await animate(320, (t) => drawLines(lines, L, 0.012, ease(t)));
  ghost.remove();
  // 3. bold: ink soaks in from the strokes, then bleeds outward along the ridges
  ink.canvas.classList.add("show");
  if (state.style === "bubble") await animate(900, (t) => ink.draw(t));
  ink.draw(1);
  tile.classList.remove("busy");
  tile.classList.add("done");
}

// Bold letter on a canvas. The bloom PNG stores, per pixel, when it inks (red channel 0..1).
async function inkCanvas(L) {
  const im = new Image();
  im.src = "data:image/png;base64," + L.bloom;
  await im.decode();
  const n = im.width, c0 = Math.round(n * 0.06), m = n - 2 * c0;
  const off = document.createElement("canvas");
  off.width = off.height = n;
  const octx = off.getContext("2d");
  octx.drawImage(im, 0, 0);
  const src = octx.getImageData(c0, c0, m, m).data;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = m;
  canvas.className = "ink";
  const ctx = canvas.getContext("2d");
  const out = ctx.createImageData(m, m);
  const draw = (t) => {
    const lim = t * 255, d = out.data;
    for (let i = 0; i < src.length; i += 4) {
      const on = src[i + 3] > 0 && src[i] <= lim;
      d[i] = 20; d[i + 1] = 20; d[i + 2] = 18; d[i + 3] = on ? 255 : 0;
    }
    ctx.putImageData(out, 0, 0);
  };
  draw(0);
  return { canvas, draw };
}

// draw the current letter over the print, inside the letter box
function showOnPrint(L) {
  const ov = $("#overlay");
  const lb = state.data.letterbox;
  let g = $("#onprint");
  if (g) g.remove();
  g = svg("g", { id: "onprint" }, ov);
  L.lines.forEach((s) => {
    const pts = s.points.map(([x, y]) => `${lb.x + x * lb.w},${lb.y + y * lb.h}`).join(" ");
    svg("polyline", { points: pts, fill: "none", stroke: "#c2410c", "stroke-width": 0.006,
                      "stroke-linejoin": "round", "stroke-linecap": "round" }, g);
  });
  const a = state.data.aspect;
  L.anchors.forEach((p) => {              // the minutiae this letter used light up
    const x = lb.x + p.end[0] * lb.w, y = lb.y + p.end[1] * lb.h;
    if (p.snap === "none") svg("ellipse", { cx: x, cy: y, rx: 0.011, ry: 0.011 / a, fill: "white",
                                 stroke: "#9a978f", "stroke-width": 0.004 }, g);
    else svg("ellipse", { cx: x, cy: y, rx: 0.011, ry: 0.011 / a, fill: "#c2410c" }, g);
  });
}

// ------------------------------------------------------------------ preview
function extentX(L) {
  let a = 1, b = 0;
  L.lines.forEach((s) => s.points.forEach(([x]) => { a = Math.min(a, x); b = Math.max(b, x); }));
  const pad = state.style === "bubble" ? 0.09 : 0.025;
  return [Math.max(0, a - pad), Math.min(1, b + pad)];
}
function renderPreview(H = 84) {
  const box = $("#preview");
  box.innerHTML = "";
  const word = `${$("#first").value} ${$("#last").value}`.trim().toUpperCase() || "SPECIMEN";
  const Y0 = 0.12, Y1 = 0.88;                        // vertical crop of the tile
  const full = H / (Y1 - Y0);                           // px size of a whole tile
  for (const ch of word) {
    if (ch === " ") {
      const sp = Object.assign(document.createElement("div"), { className: "space" });
      sp.style.width = H * 0.33 + "px";
      box.appendChild(sp); continue;
    }
    const L = state.letters[ch];
    if (!L) {
      if (/[A-Z]/.test(ch)) {
        const pd = Object.assign(document.createElement("div"), { className: "pending" });
        pd.style.width = H * 0.5 + "px"; pd.style.height = H * 0.7 + "px";
        box.appendChild(pd);
      }
      continue;
    }
    const [a, b] = extentX(L);
    const g = document.createElement("div");
    g.className = "glyph";
    g.style.width = (b - a) * full + "px";
    g.style.height = H + "px";
    if (state.style === "bubble") {
      const img = document.createElement("img");
      img.src = "data:image/png;base64," + L.bubble;
      Object.assign(img.style, { width: full + "px", height: full + "px", left: -a * full + "px", top: -Y0 * full + "px" });
      g.appendChild(img);
    } else {
      const s = svg("svg", { viewBox: `${a} ${Y0} ${b - a} ${Y1 - Y0}` });
      s.style.width = "100%";
      drawLines(s, L, 0.014);
      g.appendChild(s);
    }
    box.appendChild(g);
  }
  // long names: shrink the letters to fit instead of letting the box (and the page) grow
  const room = box.clientWidth - 24;
  if (box.scrollWidth > box.clientWidth && H > 30) renderPreview(Math.max(30, Math.floor(H * room / box.scrollWidth)));
}

// ------------------------------------------------------------------ scan sequence
async function startScan(bytesPromise) {
  if (state.busy) return;
  state.busy = true;
  $("#scanError").hidden = true;
  setStatus("READING PRINT…");
  $("#idle").classList.add("hide");
  resetStage();
  let data;
  try {
    const bytes = await bytesPromise;
    if ($("#engineStatus").dataset.status !== "ready") setStatus("LOADING THE TOOL…");
    data = JSON.parse(await call("scan", bytes));
    if (data.error) throw new Error(data.error);
  } catch (e) {
    setStatus("COULD NOT READ THAT SCAN — TRY AGAIN");
    const msg = $("#scanError");
    msg.textContent = /^(That|No|Not)/.test(e.message) ? e.message : "That scan couldn't be read. Try again.";
    msg.hidden = false;
    $("#idle").classList.remove("hide");
    state.busy = false;
    return;
  }
  state.sid = ++nextId;
  state.data = data; state.letters = {};
  $("#date").value = data.today;
  const wrap = $("#printWrap");
  wrap.style.aspectRatio = String(1 / data.aspect);
  wrap.style.maxWidth = `min(460px, calc((100vh - 210px) / ${data.aspect}))`;
  $("#overlay").setAttribute("viewBox", "0 0 1 1");
  const scan = $("#scanImg"), ridges = $("#ridgeImg");
  scan.src = "data:image/png;base64," + data.scan;
  ridges.src = "data:image/png;base64," + data.ridges;
  await Promise.all([scan.decode(), ridges.decode()]);

  // 1. scan bar sweeps down, revealing the scan
  setStatus("SCANNING");
  const bar = $("#scanbar");
  bar.style.opacity = 1; scan.style.opacity = 1;
  await animate(1400, (t) => {
    bar.style.top = t * 100 + "%";
    scan.style.clipPath = `inset(0 0 ${100 - t * 100}% 0)`;
  });
  bar.style.opacity = 0;

  // 2. the grey scan sharpens into clean ridges
  setStatus("CLEANING RIDGES");
  await animate(700, (t) => { ridges.style.opacity = t; scan.style.opacity = 1 - t; });

  // 3. minutiae lock on, counting up
  setStatus("FINDING RIDGE ENDINGS AND SPLITS");
  const ov = $("#overlay");
  const marks = svg("g", { id: "marks" }, ov);
  const order = data.minutiae.slice().sort((p, q) =>
    Math.hypot(p.x - data.core.x, p.y - data.core.y) - Math.hypot(q.x - data.core.x, q.y - data.core.y));
  let ne = 0, ns = 0;
  const per = Math.max(1, Math.ceil(order.length / 60));
  for (let i = 0; i < order.length; i += per) {
    order.slice(i, i + per).forEach((m) => {
      const a = data.aspect;
      if (m.type === "end") { svg("ellipse", { cx: m.x, cy: m.y, rx: 0.012, ry: 0.012 / a, class: "m-end",
          fill: "none", stroke: "#c2410c", "stroke-width": 0.004 }, marks); ne++; }
      else { svg("rect", { x: m.x - 0.01, y: m.y - 0.01 / a, width: 0.02, height: 0.02 / a,
          fill: "none", stroke: "#1d4ed8", "stroke-width": 0.004 }, marks); ns++; }
    });
    $("#nEnd").textContent = ne; $("#nSplit").textContent = ns;
    await sleep(18);
  }

  // 4. letter box appears; generation starts while the person fills in the form
  const lb = data.letterbox;
  svg("rect", { x: lb.x, y: lb.y, width: lb.w, height: lb.h, fill: "none", stroke: "#141412",
                "stroke-width": 0.003, "stroke-dasharray": "0.012 0.008" }, ov);
  $("#last").focus();
  await generateLetters();
  state.busy = false;
}

async function generateLetters() {
  const sid = state.sid;
  for (const [i, ch] of state.data.alphabet.entries()) {
    if (sid !== state.sid) return;               // restarted
    setStatus(`DRAWING ${ch} · ${i + 1}/26`);
    let L;
    try { L = JSON.parse(await call("letter", ch)); } catch (e) { if (sid !== state.sid) return; throw e; }
    if (sid !== state.sid) return;               // restarted while this letter was being made
    state.letters[ch] = L;
    await revealLetter(ch, L);
    $("#nLet").textContent = `${i + 1}/26`;
    renderPreview();
  }
  const g = $("#onprint"); if (g) g.remove();
  setStatus("ALPHABET COMPLETE");
  updateButton();
}

function updateButton() {
  const ready = Object.keys(state.letters).length === 26 && ($("#first").value + $("#last").value).trim();
  $("#makeCard").disabled = !ready;
}

function resetStage() {
  ["#scanImg", "#ridgeImg"].forEach((s) => { const e = $(s); e.style.opacity = 0; e.style.clipPath = ""; });
  $("#overlay").innerHTML = "";
  $("#nEnd").textContent = 0; $("#nSplit").textContent = 0; $("#nLet").textContent = "0/26";
  buildGrid(); renderPreview();
}

// ------------------------------------------------------------------ card
const cardInfo = (style) => ({ first: $("#first").value, last: $("#last").value, finger: $("#finger").value,
                               date: $("#date").value, style });
async function fetchCard(style, format = "png") {
  const bytes = await call("card", JSON.stringify(cardInfo(style)), format);
  return URL.createObjectURL(new Blob([bytes], { type: format === "png" ? "image/png" : "application/pdf" }));
}
async function showCard(style) {
  state.cardStyle = style;
  document.querySelectorAll("#cardStyle button").forEach((b) => b.classList.toggle("on", b.dataset.style === style));
  $("#cardImg").style.opacity = 0.35;
  const url = await fetchCard(style);
  $("#cardImg").src = url;
  $("#cardImg").style.opacity = 1;
  $("#downloadCard").href = url;
  $("#downloadCard").download = `fingerprint-type-${style === "line" ? "light" : "bold"}.png`;
}
async function openPdf(format, btn) {
  const label = btn.textContent;
  const win = window.open("", "_blank");   // open the tab right away so pop-up blockers allow it
  btn.textContent = "Preparing…"; btn.disabled = true;
  const url = await fetchCard(state.cardStyle, format);
  if (win) win.location = url; else window.location.href = url;   // the browser's PDF viewer
  btn.textContent = label; btn.disabled = false;
}
async function makeCard() {
  setStatus("MAKING CARD…");
  $("#makeCard").disabled = true;
  await showCard(state.style);
  $("#modal").hidden = false;
  setStatus("CARD READY");
  updateButton();
}

function restart() {
  if (state.sid) call("forget");
  state.sid = null; state.data = null; state.letters = {}; state.busy = false;
  ["#first", "#last"].forEach((s) => ($(s).value = ""));
  $("#modal").hidden = true;
  resetStage();
  setStatus("CHOOSE A PRINT");
  $("#idle").classList.remove("hide");
}

// ------------------------------------------------------------------ wiring
document.querySelectorAll(".sample").forEach((b) => (b.onclick = () =>
  startScan(fetch(b.dataset.src).then((r) => r.arrayBuffer()).then((a) => new Uint8Array(a)))));
$("#upload").onchange = (e) => {
  const f = e.target.files[0]; if (!f) return;
  startScan(f.arrayBuffer().then((a) => new Uint8Array(a)));
  e.target.value = "";
};
document.querySelectorAll(".seg button").forEach((b) => (b.onclick = () => {
  state.style = b.dataset.style;
  document.querySelectorAll(".seg button").forEach((x) => x.classList.toggle("on", x === b));
  document.querySelectorAll(".tile").forEach((t) => t.classList.toggle("bold", state.style === "bubble"));
  renderPreview();
}));
["#first", "#last"].forEach((s) => $(s).addEventListener("input", () => { renderPreview(); updateButton(); }));
$("#makeCard").onclick = makeCard;
$("#restart").onclick = restart;
$("#closeCard").onclick = restart;
$("#backCard").onclick = () => { $("#modal").hidden = true; };
$("#printCard").onclick = (e) => openPdf("pdf", e.currentTarget);
$("#printSheet").onclick = (e) => openPdf("sheet", e.currentTarget);
document.querySelectorAll("#cardStyle button").forEach((b) => (b.onclick = () => showCard(b.dataset.style)));

$("#aboutBtn").onclick = () => { $("#about").hidden = false; };
$("#aboutClose").onclick = () => { $("#about").hidden = true; };
$("#about").onclick = (e) => { if (e.target.id === "about") $("#about").hidden = true; };

buildGrid();
renderPreview();
