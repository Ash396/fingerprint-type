"""Browser bridge for Fingerprint Type (runs inside Pyodide, in a Web Worker).

Same steps as server.py, but nothing leaves the visitor's computer:
the print, the minutiae and the letters live only in this worker's memory.
"""
import json
from datetime import date

import engine
import card

_S = {}          # the one current session: {"P": ..., "letters": {...}}


def scan(data):
    """data: the image file's bytes. Returns JSON (or {"error": ...})."""
    _S.clear()
    try:
        P = engine.analyse(bytes(data))
    except engine.NotAFingerprint as e:
        return json.dumps(dict(error=str(e)))
    _S.update(P=P, letters={})
    return json.dumps(dict(alphabet=engine.ALPHABET, today=date.today().strftime("%m/%d/%Y"),
                           **engine.print_payload(P)))


def letter(ch):
    ch = ch.upper()
    if ch not in _S["letters"]:
        _S["letters"][ch] = engine.letter_payload(ch, _S["P"])
    return json.dumps(_S["letters"][ch])


def make_card(info_json, fmt):
    info = json.loads(info_json)
    for ch in engine.ALPHABET:
        if ch not in _S["letters"]:
            _S["letters"][ch] = engine.letter_payload(ch, _S["P"])
    if fmt == "pdf":
        return card.render_pdf(_S["P"], _S["letters"], info)
    if fmt == "sheet":
        return card.render_sheet(_S["P"], _S["letters"], info)
    return card.render(_S["P"], _S["letters"], info, dpi=200)


def forget():
    _S.clear()
