# Fingerprint Type (web version)

Vivian Guo · Ashley Lam · 4.053, MIT, Fall 2026

The same letter engine as the exhibition app (`py/engine.py`, `py/card.py`), running entirely in the
visitor's browser with Pyodide. No server, and no fingerprint ever leaves the visitor's computer.

```
index.html, style.css, app.js   the page
worker.js                       loads Pyodide + the Python engine in the background
py/                             engine.py, card.py, api.py, hershey_futural.json
samples/                        three synthetic prints (no real person's fingerprint)
```

## Put it on GitHub Pages
1. New **public** repo (e.g. `fingerprint-type`), with a README.
2. Add file → Upload files → drag in **everything in this folder** (index.html at the top level,
   plus the `py` and `samples` folders) → Commit changes.
3. Settings → Pages → Source: Deploy from a branch → Branch `main`, folder `/ (root)` → Save.
4. After 1–2 minutes the site is live at `https://USERNAME.github.io/fingerprint-type/`.

Pyodide itself loads from the jsDelivr CDN (set at the top of worker.js), so you don't upload it.

## Test on your own computer first
Opening index.html by double-clicking won't work (browsers block the background worker on file://).
Instead, in this folder:

    Windows:  py -m http.server 8000
    Mac:      python3 -m http.server 8000

then open http://localhost:8000 . Ctrl+C stops it.

## Updating the engine
If you change engine.py or card.py in the exhibition app, copy the new file into `py/` and upload it again.
Hard-refresh (Ctrl+Shift+R) to see the change.

## Don't upload
Your own fingerprint scans, the envelope print, or a `.venv` folder: the repo is public.
