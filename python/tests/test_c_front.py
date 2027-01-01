"""Level 1 of docs/04: the C front end on the desktop against the reference.

For each constants set the desktop replay tool is built with a generated
header and fed the same samples as the Python front end. Every ratio, level,
ready flag and phase of every sample must be identical.
"""

import random
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

from tinypicker.constants import BANDS, Constants
from tinypicker.front import FrontEnd
from tinypicker.picker import Generator

REPO = Path(__file__).resolve().parents[2]
REC = f"<{BANDS}b{BANDS}hBB"  # ratios, levels, ready, phase

pytestmark = pytest.mark.skipif(shutil.which("cc") is None or shutil.which("make") is None, reason="needs cc and make")


def noise(n, shift, seed=1):
    g = Generator(seed)
    return [g.next(shift) for _ in range(n)]


def samples():
    seq = []
    seq += [0] * 300
    seq += noise(3000, 9)  # quiet
    seq += noise(400, 1, seed=5)  # burst
    seq += noise(1500, 9, seed=9)
    seq += [32766, -32767] * 400  # alternation just inside the clip
    seq += [32767] * 200 + [-32768] * 200  # full-scale steps
    seq += [5] * 600  # constant: every band decays to nothing
    seq += [32767, 32767, -32768, -32768] * 300 + [32767] * 3 + [-32768] * 3  # the largest swings the high-pass stages can see
    seq += [i // 7 - 300 for i in range(4200)]  # slow ramp through the smoothers' dead band
    seq += noise(2000, 0, seed=3)  # full-scale noise
    seq += noise(1500, 14, seed=4)  # one or two counts
    return seq


def reference(c: Constants, seq) -> bytes:
    f = FrontEnd(c)
    out = bytearray()
    for x in seq:
        f.step(x)
        out += struct.pack(REC, *f.rat, *(f.level(j) for j in range(BANDS)), int(f.ready()), f.phase)
    return bytes(out)


def c_front(c: Constants, seq, tmp_path: Path) -> bytes:
    cfile = tmp_path / "constants.json"
    c.save(cfile)
    build = tmp_path / "build"
    subprocess.run(
        ["make", "-s", "-C", str(REPO), f"B={build}", f"CONSTANTS={cfile}", "host"],
        check=True, capture_output=True, timeout=300,
    )
    header = (build / "tp_constants.h").read_text()
    assert c.sha256() in header  # the tool was built from these constants
    raw = struct.pack(f"<{len(seq)}h", *seq)
    done = subprocess.run(
        [str(build / "host" / "tp_replay_front")],
        input=raw, check=True, capture_output=True, timeout=120,
    )
    assert done.stderr == b""  # nothing from the undefined-behaviour sanitizer
    return done.stdout


def compare(c: Constants, tmp_path: Path) -> None:
    seq = samples()
    want, got = reference(c, seq), c_front(c, seq, tmp_path)
    assert len(got) == len(want)
    if got != want:
        rec = struct.calcsize(REC)
        i = next(k for k in range(len(want)) if got[k] != want[k]) // rec
        w = struct.unpack(REC, want[i * rec : (i + 1) * rec])
        g = struct.unpack(REC, got[i * rec : (i + 1) * rec])
        pytest.fail(f"first difference at sample {i} (x = {seq[i]}): reference {w}, C {g}")


CASES = {
    "defaults": Constants(),
    "shortest": Constants(s=4, l=8),
    "longest": Constants(s=8, l=12),  # the rectified value is capped at 4,096 counts
    "floor-low": Constants(floor=-240, l=9),
    "floor-high": Constants(floor=40, l=9),
    "mid": Constants(s=6, l=10),
}


@pytest.mark.parametrize("name", CASES)
def test_c_front_matches_reference(name, tmp_path):
    compare(CASES[name], tmp_path)


def test_c_front_matches_reference_for_random_constants(tmp_path):
    rng = random.Random(20270101)
    for k in range(6):
        l = rng.randint(8, 12)
        c = Constants(s=rng.randint(4, 8), l=l, floor=rng.randint(-16 * (l + 6), 127))
        sub = tmp_path / str(k)
        sub.mkdir()
        compare(c, sub)
