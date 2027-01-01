"""Run the trigger, as compiled C, over segments of 16-bit samples.

The constants are compiled into the tool (host/tp_triggers.c), so each
constants set has its own build folder under the data root. The arithmetic is
the code that the tests check against the Python reference.
"""

from __future__ import annotations

import hashlib
import struct
import subprocess
from pathlib import Path

import numpy as np

from .constants import Constants
from .score import Trigger
from .segments import FS
from .store import data_root

REPO = Path(__file__).resolve().parents[3]


def sources_hash() -> str:
    """Of the C the tool is built from, so that a changed source is rebuilt."""
    h = hashlib.sha256()
    for path in sorted([*(REPO / "firmware").glob("tp_*"), REPO / "host" / "tp_triggers.c", REPO / "Makefile", REPO / "python" / "src" / "tinypicker" / "export.py"]):
        h.update(path.read_bytes())
    return h.hexdigest()[:8]


def build(c: Constants, root: Path | None = None) -> Path:
    """The trigger tool compiled with these constants (built once per set)."""
    base = (root or data_root() / "build") / f"{c.sha256()[:16]}-{sources_hash()}"
    tool = base / "host" / "tp_triggers"
    if not tool.exists():
        base.mkdir(parents=True, exist_ok=True)
        cfile = base / "constants.json"
        c.save(cfile)
        subprocess.run(["make", "-s", "-C", str(REPO), f"B={base}", f"CONSTANTS={cfile}", str(tool)],
                       check=True, capture_output=True, timeout=300)  # fmt: skip
    return tool


def run(tool: Path, samples: list[np.ndarray]) -> list[list[Trigger]]:
    """Triggers of each segment (16-bit samples), each run from a reset state."""
    payload = b"".join(struct.pack("<I", len(x)) + np.ascontiguousarray(x, dtype="<i2").tobytes() for x in samples)
    done = subprocess.run([str(tool)], input=payload, check=True, capture_output=True)
    out: list[list[Trigger]] = [[] for _ in samples]
    for line in done.stdout.decode().splitlines():
        seg, declared, onset, strong, _released = (int(v) for v in line.split())
        out[seg].append(Trigger(onset=onset / FS, declared=declared / FS, strong=None if strong < 0 else strong / FS))
    return out
