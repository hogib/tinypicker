"""Level 2 of docs/04: the chip's code in mspdebug's simulator against the reference.

The test build (firmware/test_gen.c) is compiled for the MSP430F2013, run in
the simulator to its end, and its checksum read back from memory. The Python
reference runs on the same generated samples. The checksums must be equal.
This is where the 16-bit int of the target is exercised.

The image is run twice: linked for the simulator, with the stack in memory the
chip does not have, which tests the arithmetic alone and lets the stack depth
be read; and with the chip's own memory map, where a stack that does not fit
in 128 bytes of RAM overwrites the variables and spoils the checksum.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tinypicker.constants import Constants
from tinypicker.decide import EVENT, STRONG
from tinypicker.picker import Generator, run

REPO = Path(__file__).resolve().parents[2]
BLOCKS = 24
SHIFT = (9, 9, 1, 9, 9, 3, 0, 10)  # as test_shift in firmware/test_gen.c
RAM_BYTES = 128
STACK_TOP = 0x0400  # as SIM_STACK in the Makefile
FILL_FROM = 0x0300

pytestmark = pytest.mark.skipif(
    shutil.which("msp430-elf-gcc") is None or shutil.which("mspdebug") is None,
    reason="needs msp430-elf-gcc and mspdebug",
)


def samples():
    # the sequence firmware/test_gen.c generates on the chip
    g = Generator(1)
    seq = []
    for block in range(BLOCKS):
        shift = SHIFT[block & 7]
        for _ in range(512):
            x = g.next(shift)
            seq.append(32767 if shift == 0 and g.g & 0x03FF == 0 else x)
    return seq


def dump(text: str) -> list[list[int]]:
    """The bytes of each `md` line in mspdebug's output."""
    rows = re.findall(r"^\s*0[0-9a-f]{4}:((?: [0-9a-f]{2})+)\s+\|", text, flags=re.M)
    return [[int(v, 16) for v in row.split()] for row in rows]


def build(c: Constants, tmp_path: Path, image: str) -> tuple[Path, dict[str, int]]:
    cfile = tmp_path / "constants.json"
    c.save(cfile)
    out = tmp_path / "build"
    elf = out / "fw" / image
    subprocess.run(
        ["make", "-s", "-C", str(REPO), f"B={out}", f"CONSTANTS={cfile}", str(elf)],
        check=True, capture_output=True, timeout=300,
    )
    nm = subprocess.run(["msp430-elf-nm", str(elf)], check=True, capture_output=True, text=True).stdout
    addr = {name: int(a, 16) for a, _, name in (line.split() for line in nm.splitlines() if len(line.split()) == 3)}
    return elf, addr


def sim(elf: Path, *commands: str) -> str:
    return subprocess.run(
        ["mspdebug", "-q", "sim", "simio add tracer tr", f"prog {elf}",
         f"fill 0x{FILL_FROM:04x} 0x{STACK_TOP - FILL_FROM:x} 0xaa", "setbreak test_done", "run", *commands, "exit"],
        check=True, capture_output=True, text=True, timeout=600,
    ).stdout


def checksum(elf: Path, addr: dict[str, int]) -> tuple[int, int]:
    """Run the image to its end; return its checksum and the clock cycles used."""
    out = sim(elf, f"md 0x{addr['test_checksum']:04x} 4", f"md 0x{addr['test_finished']:04x} 1", "simio info tr")
    rows = dump(out)
    assert len(rows) == 2, out[-2000:]
    assert rows[1][0] == 1, "the program did not reach its end"
    b = rows[0]
    cycles = re.search(r"^MCLK:\s+(\d+)", out, flags=re.M)
    assert cycles is not None
    return (b[2] | b[3] << 8) * 65536 + (b[0] | b[1] << 8), int(cycles.group(1))


def stack_depth(elf: Path) -> int:
    stack = [v for row in dump(sim(elf, f"md 0x{FILL_FROM:04x} 0x{STACK_TOP - FILL_FROM:x}")) for v in row]
    assert len(stack) == STACK_TOP - FILL_FROM and stack[0] == 0xAA, "the stack reached the end of the filled area"
    return len(stack) - next(i for i, v in enumerate(stack) if v != 0xAA)


FAST = dict(l=8, hold=10, release=50, refractory=100, strong_window=100)

CASES = {
    "rule": Constants(**FAST),
    "strong-gate-slow": Constants(**FAST, hold_mode="slow", strong_level=(None, 60, None, 70)),
    "all-weights": Constants(**FAST, weights=(1, -1, 2, -2, 4, -4, 1), clip=127, t_on=40, t_off=-20),
    "capped": Constants(**FAST, s=7, strong_level=(None, 40, None, 50)),
    "defaults": Constants(),
}
# Cases whose score does not rise into an event on these bursts, or whose long
# envelope needs longer than this sequence to settle. They still clip.
NO_EVENT = ("defaults", "all-weights", "capped")


@pytest.mark.parametrize("name", CASES)
def test_simulated_chip_matches_reference(name, tmp_path, capsys):
    c = CASES[name]
    seq = samples()
    outs, want = run(c, seq)

    # the arithmetic alone
    elf, addr = build(c, tmp_path, "test_gen_sim.elf")
    got, cycles = checksum(elf, addr)
    depth = stack_depth(elf)
    static_ram = addr["_end"] - 0x0200
    with capsys.disabled():
        print(f"\n  {name}: {cycles // len(seq)} cycles per sample (with generator and checksum), "
              f"stack {depth} B, static RAM {static_ram} B, together {depth + static_ram} of {RAM_BYTES}")
    assert got == want, f"checksum {got:08x} from the simulated chip, {want:08x} from the reference"

    # with the chip's memory map: the stack has to fit
    assert static_ram + depth <= RAM_BYTES, "the test build does not fit in the chip's RAM"
    elf, addr = build(c, tmp_path, "test_gen.elf")
    got, _ = checksum(elf, addr)
    assert got == want, f"checksum {got:08x} with the chip's memory map, {want:08x} from the reference"

    # The comparison only means something if the sequence reaches the states.
    states = {o.state for o in outs}
    assert STRONG in states and any(o.clipped for o in outs)
    if name not in NO_EVENT:
        assert EVENT in states
