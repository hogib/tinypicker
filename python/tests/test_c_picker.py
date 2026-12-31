"""Level 1 of docs/04: the whole trigger in C on the desktop against the reference.

For each constants set the desktop replay tool is built with a generated
header and fed the same samples as the Python trigger. Every output of every
sample, and the checksum, must be identical.
"""

import random
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

from tinypicker.constants import WEIGHTS, Constants
from tinypicker.decide import EVENT, STRONG
from tinypicker.picker import Generator, run

REPO = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.skipif(shutil.which("cc") is None or shutil.which("make") is None, reason="needs cc and make")


def noise(n, shift, seed=1):
    g = Generator(seed)
    return [g.next(shift) for _ in range(n)]


def samples():
    seq = []
    seq += noise(2500, 9)  # quiet, long enough for the shorter long envelopes to settle
    seq += noise(400, 1, seed=5)  # burst: event
    seq += noise(1500, 9, seed=9)  # quiet: release
    seq += noise(120, 2, seed=6)  # second burst, inside or outside the refractory time
    seq += noise(1200, 9, seed=8)
    seq += noise(300, 3, seed=7) + [32767, -32768, 32767] + noise(200, 3, seed=2)  # clips inside an event
    seq += noise(1500, 10, seed=11)
    seq += [-32768]  # a clip from idle
    seq += noise(1500, 10, seed=12)
    seq += [0] * 800 + noise(600, 13, seed=13)  # silence, then one or two counts
    return seq


def reference(c: Constants, seq):
    outs, checksum = run(c, seq)
    nb = c.bands
    rec = bytearray()
    for o in outs:
        rec += struct.pack(f"<{2 * nb}bhBHB", *o.rat, *o.lev, o.z, o.state, o.age, int(o.ready) + 2 * int(o.clipped))
    return bytes(rec), checksum, outs


def c_picker(c: Constants, seq, tmp_path: Path) -> tuple[bytes, int]:
    cfile = tmp_path / "constants.json"
    c.save(cfile)
    build = tmp_path / "build"
    subprocess.run(
        ["make", "-s", "-C", str(REPO), f"B={build}", f"CONSTANTS={cfile}", f"{build}/host/tp_replay"],
        check=True, capture_output=True, timeout=300,
    )
    assert c.sha256() in (build / "tp_constants.h").read_text()
    done = subprocess.run(
        [str(build / "host" / "tp_replay")],
        input=struct.pack(f"<{len(seq)}h", *seq), check=True, capture_output=True, timeout=120,
    )
    lines = done.stderr.decode().splitlines()
    assert len(lines) == 1, done.stderr  # only the checksum: nothing from the sanitizer
    return done.stdout, int(lines[0], 16)


def compare(c: Constants, tmp_path: Path):
    seq = samples()
    want, want_sum, outs = reference(c, seq)
    got, got_sum = c_picker(c, seq, tmp_path)
    assert len(got) == len(want)
    if got != want:
        nb = c.bands
        rec = 2 * nb + 6
        i = next(k for k in range(len(want)) if got[k] != want[k]) // rec
        fmt = f"<{2 * nb}bhBHB"
        pytest.fail(
            f"first difference at sample {i} (x = {seq[i]}): "
            f"reference {struct.unpack(fmt, want[i * rec:(i + 1) * rec])}, C {struct.unpack(fmt, got[i * rec:(i + 1) * rec])}"
        )
    assert got_sum == want_sum
    return outs


FAST = dict(l=8, hold=10, release=50, refractory=100, strong_window=100)

CASES = {
    "rule": Constants(**FAST),
    "strong-gate": Constants(**FAST, strong_level=(None, 60, None, 70)),
    "long-refractory": Constants(**{**FAST, "refractory": 3000}),
    "slow": Constants(**FAST, hold_mode="slow"),
    "all-weights": Constants(**FAST, weights=(1, -1, 2, -2, 4, -4, 1), clip=127, t_on=40, t_off=-20),
    "negative-thresholds": Constants(**FAST, weights=(-4, 0, 0, 0, 0, 0, -1), t_on=-10, t_off=-100),
    "five": Constants(**FAST, bands=5, weights=(0, 0, 0, 0, 0, 1, 1, 1, 1), strong_level=(None, None, 55, None, 65)),
    "five-all-weights": Constants(**FAST, bands=5, weights=(4, -4, 2, -2, 1, -1, 4, 2, 1), strong_level=(None,) * 5, clip=100, t_on=60, t_off=0),
}


@pytest.mark.parametrize("name", CASES)
def test_c_picker_matches_reference(name, tmp_path):
    compare(CASES[name], tmp_path)


def test_the_sequence_exercises_every_state(tmp_path):
    """The comparison only means something if the sequence reaches the states."""
    outs = compare(CASES["strong-gate"], tmp_path)
    states = [o.state for o in outs]
    assert EVENT in states and STRONG in states
    triggers = sum(1 for a, b in zip(states, states[1:]) if a == 0 and b != 0)
    releases = sum(1 for a, b in zip(states, states[1:]) if a != 0 and b == 0)
    assert triggers >= 4 and releases >= 4
    assert any(o.clipped for o in outs)
    assert max(o.age for o in outs) == 511


def test_c_picker_matches_reference_for_random_constants(tmp_path):
    rng = random.Random(20270102)
    for k in range(10):
        bands = rng.choice((4, 5))
        t_on = rng.randint(-20, 120)
        c = Constants(
            bands=bands,
            s=rng.randint(4, 7),
            l=rng.randint(8, 10),
            hold_mode=rng.choice(("hold", "slow")),
            floor=rng.randint(-20, 40),
            clip=rng.randint(0, 127),
            weights=tuple(rng.choice(WEIGHTS) for _ in range(2 * bands - 1)),
            t_on=t_on,
            t_off=rng.randint(t_on - 60, t_on),
            hold=rng.randint(1, 60),
            release=rng.randint(1, 400),
            refractory=rng.randint(0, 600),
            strong_window=rng.randint(0, 400),
            strong_level=tuple(rng.choice((None, rng.randint(-56, 119))) for _ in range(bands)),
        )
        sub = tmp_path / str(k)
        sub.mkdir()
        compare(c, sub)
