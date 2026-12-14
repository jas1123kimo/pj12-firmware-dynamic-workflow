"""Embed immutable, offline traces. The viewer only renders text and never runs Python."""
import json
from pathlib import Path


def render(traces, dest):
    template = Path(__file__).with_name("viewer.html").read_text(encoding="utf-8")
    payload = json.dumps(traces, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    payload = payload.replace("&", r"\u0026").replace("<", r"\u003c").replace(">", r"\u003e")
    dest.write_text(template.replace("__RUNS_JSON__", payload), encoding="utf-8")
