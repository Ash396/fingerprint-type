# Fingerprint Type
 
**One fingerprint, one alphabet.**
Try it: **[Website](http://tinyurl.com/fingerprint-type)**
 
Fingerprint Type is a tool for drawing letters. You give it one fingerprint, and it finds the ridge endings and ridge splits in that print and bends 26 capital letters onto them. Everyone's print is different, so everyone gets their own A–Z. It comes in two styles: **Light** (line) and **Bold** (ink spreading along the ridges).
 
At the exhibition, visitors press a finger on a fingerprint scanner, watch their alphabet form, and leave with a printed 4 × 6 in "fingerprint record card" that works as a type specimen. On this site you can pick a sample print or upload your own scan and download the same card.
 
*Vivian Guo · Ashley Lam
4.053, MIT, Fall 2026*
 
---
 
## The rules
 
1. **Template.** Every letter starts as the same single-line capital: Hershey Roman Simplex, a vector font by A. V. Hershey (US Naval Weapons Laboratory, c. 1967, public domain). The fingerprint is the only thing that changes.
2. **Snap.** Each letter's ends, joints and corners jump to the nearest ridge ending or split within a quarter of the letter's height. Ends prefer ridge endings and joints prefer splits. Points with nothing close enough stay where they are.
3. **Swell.** Strokes get thicker where the print is crowded with ridge endings and splits, and thinner where it is sparse.
4. **Bleed (Bold).** Ink fills a rounded version of the letter, then spreads outward along the ridges of the print but not across the gaps between them, the way ink soaks into paper.
 
## How the tool reads a fingerprint
 
1. It scales the print so the ridges are a standard distance apart.
2. It finds where the finger is, cleans up smudges and gaps along the ridge direction, and turns the image into clean black ridges.
3. It thins every ridge to a one-pixel line and checks each point. A line that stops is a **ridge ending**. A line that branches is a **ridge split**. Points near the edge of the finger are ignored, since those are usually just the edge of the scan.
4. It places the letters in the largest circle that fits inside the print and applies the rules above.
 
## Privacy
 
Everything runs in your browser. Your fingerprint is never uploaded, sent anywhere, or saved, and closing the page erases it. The sample prints on this site are computer-generated and don't belong to anyone.
 
## What's in this repository
 
| File | What it does |
| --- | --- |
| `index.html`, `style.css`, `app.js` | The page and its animations |
| `worker.js` | Runs the Python engine in the browser using [Pyodide](https://pyodide.org) |
| `py/engine.py` | Reads the print, finds ridge endings and splits, and builds the letters |
| `py/card.py` | Draws the 4 × 6 in record card (PNG and PDF) |
| `py/hershey_futural.json` | The Hershey Roman Simplex letter strokes |
| `samples/` | Three synthetic sample prints: loop, whorl and arch |
 
