"""Measure a firmware image against the chip's budget.

    uv run python -m tinypicker.budget IMAGE.elf --done SYMBOL --samples N [limits]

The image must be linked with its stack at 0x0400 (memory only the simulator
has), so that the stack's depth can be read without it running into the
variables, and must stop at the function SYMBOL after processing N samples.
It is run in mspdebug's simulator. Reported: code size, static RAM, stack
depth, their sum against the 128 bytes of the MSP430F2013, and clock cycles
per sample. Exits nonzero when a limit is exceeded or the image has
initialised data (the minimal start-up does not copy any).

The limits and their reasons are in docs/03-firmware.md, "Memory budget".
"""

import argparse
import re
import subprocess
import sys
from dataclasses import dataclass

RAM_START = 0x0200
RAM_BYTES = 128
STACK_TOP = 0x0400
FILL_FROM = 0x0300


@dataclass(frozen=True)
class Measurement:
    code: int
    data: int
    static: int
    stack: int
    cycles_per_sample: int


def measure(elf: str, done: str, samples: int, timeout: float = 300.0) -> Measurement:
    nm = subprocess.run(["msp430-elf-nm", elf], capture_output=True, text=True, check=True).stdout
    addr = {parts[2]: int(parts[0], 16) for parts in (line.split() for line in nm.splitlines()) if len(parts) == 3}
    if addr.get("__stack") != STACK_TOP:
        raise SystemExit(f"{elf}: __stack is not 0x{STACK_TOP:04x}; link with -Wl,--defsym=__stack=0x{STACK_TOP:04x}")
    if done not in addr:
        raise SystemExit(f"{elf}: no symbol {done}")
    sizes = subprocess.run(["msp430-elf-size", elf], capture_output=True, text=True, check=True).stdout.splitlines()[1].split()
    out = subprocess.run(
        ["mspdebug", "-q", "sim", "simio add tracer tr", f"prog {elf}",
         f"fill 0x{FILL_FROM:04x} 0x{STACK_TOP - FILL_FROM:x} 0xaa", f"setbreak {done}", "run",
         "simio info tr", f"md 0x{FILL_FROM:04x} 0x{STACK_TOP - FILL_FROM:x}", "exit"],
        capture_output=True, text=True, check=True, timeout=timeout,
    ).stdout
    clock = re.search(r"^MCLK:\s+(\d+)", out, flags=re.M)
    rows = re.findall(r"^\s*0[0-9a-f]{4}:((?: [0-9a-f]{2})+)\s+\|", out, flags=re.M)
    stack = [int(v, 16) for row in rows for v in row.split()]
    if clock is None or len(stack) != STACK_TOP - FILL_FROM:
        raise SystemExit(f"{elf}: could not read the simulator's output")
    if stack[0] != 0xAA:
        raise SystemExit(f"{elf}: the stack went deeper than {STACK_TOP - FILL_FROM} bytes")
    depth = len(stack) - next(i for i, v in enumerate(stack) if v != 0xAA)
    return Measurement(
        code=int(sizes[0]), data=int(sizes[1]), static=addr["_end"] - RAM_START, stack=depth,
        cycles_per_sample=round(int(clock.group(1)) / samples),
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Measure a firmware image against the chip's budget.")
    ap.add_argument("elf")
    ap.add_argument("--done", required=True, help="function the image stops in")
    ap.add_argument("--samples", type=int, required=True, help="samples the image processes before it stops")
    ap.add_argument("--max-code", type=int)
    ap.add_argument("--max-static", type=int)
    ap.add_argument("--max-stack", type=int)
    ap.add_argument("--max-cycles", type=int)
    args = ap.parse_args(argv)
    m = measure(args.elf, args.done, args.samples)
    rows = [
        ("code, bytes", m.code, args.max_code),
        ("static RAM, bytes", m.static, args.max_static),
        ("stack, bytes", m.stack, args.max_stack),
        ("cycles per sample", m.cycles_per_sample, args.max_cycles),
    ]
    failed = False
    for label, value, limit in rows:
        over = limit is not None and value > limit
        failed |= over
        print(f"  {label:20s} {value:6d}" + (f"   limit {limit:6d}" if limit is not None else "") + ("   OVER" if over else ""))
    print(f"  {'RAM in use, bytes':20s} {m.static + m.stack:6d}   of {RAM_BYTES} on the chip")
    if m.data:
        print(f"  initialised data: {m.data} bytes; the minimal start-up does not support any")
        failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
