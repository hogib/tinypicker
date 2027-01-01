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

from tinypicker.constants import BAND_WEIGHTS, BANDS, PAIR_WEIGHTS, Constants
from tinypicker.decide import EVENT, STRONG
from tinypicker.picker import Generator, run

REPO = Path(__file__).resolve().parents[2]
REC = f"<{BANDS}b{BANDS}hhBHB"  # ratios, levels, score, state, age, flags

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
    rec = bytearray()
    for o in outs:
        rec += struct.pack(REC, *o.rat, *o.lev, o.z, o.state, o.age, int(o.ready) + 2 * int(o.clipped))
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
        rec = struct.calcsize(REC)
        i = next(k for k in range(len(want)) if got[k] != want[k]) // rec
        pytest.fail(
            f"first difference at sample {i} (x = {seq[i]}): "
            f"reference {struct.unpack(REC, want[i * rec:(i + 1) * rec])}, C {struct.unpack(REC, got[i * rec:(i + 1) * rec])}"
        )
    assert got_sum == want_sum
    return outs


FAST = dict(s=5, l=8, t_on=40, delta=20, release=12, refractory=25, strong_window=25)  # short envelopes, so that short bursts give large ratios

CASES = {
    "sum": Constants(**FAST),
    "strong-gate": Constants(**FAST, strong_level=(None, 100)),
    "long-refractory": Constants(**{**FAST, "refractory": 255}),
    "prototype-release": Constants(**{**FAST, "delta": 0, "release": 1}),
    "all-weights": Constants(**{**FAST, "t_on": 200}, w_lo=2, w_hi=2, w_pair=4, clip=127, pre=255),
    "pair-only": Constants(**FAST, w_lo=0, w_hi=0, w_pair=2, pre=0),
    "long-hold": Constants(**FAST, hold=40, strong_level=(60, None)),
    "chosen": Constants(),  # the prototype's constants; on these bursts the 1.28 s envelope hardly rises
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
    # both limits of the age: 125 frames while idle, and running on during an event
    ages = compare(CASES["all-weights"], tmp_path / "w") if (tmp_path / "w").mkdir() is None else None
    assert any(o.age == 125 and o.state == 0 for o in ages) and max(o.age for o in ages) > 125


def test_c_picker_matches_reference_for_random_constants(tmp_path):
    rng = random.Random(20270102)
    for k in range(10):
        s, l = rng.randint(4, 8), rng.randint(8, 10)
        t_on = rng.randint(1, 255)
        c = Constants(
            s=s, l=l,
            floor=rng.randint(-120, 40),
            clip=rng.randint(0, 127),
            w_lo=rng.choice(BAND_WEIGHTS), w_hi=rng.choice(BAND_WEIGHTS), w_pair=rng.choice(PAIR_WEIGHTS),
            t_on=t_on,
            pre=rng.randint(0, 255),
            delta=rng.randint(0, t_on - 1),
            hold=rng.randint(1, 40),
            release=rng.randint(1, 100),
            refractory=rng.randint(0, 255),
            strong_window=rng.randint(0, 254),
            strong_level=tuple(rng.choice((None, rng.randint(-16 * (s + 6), 16 * (24 - l) - 1))) for _ in range(BANDS)),
        )
        sub = tmp_path / str(k)
        sub.mkdir()
        compare(c, sub)
