"""Build the windowed store of docs/05-evaluation.md from the archive.

    uv run python -m tinypicker.store --part search|validation [--station STA ...] [--limit-files N]

For each archive file of each station of the part, one output file
`<root>/store_v1/<part>/<STA>/<archive name>.npz` holding, for the days of the
file that lie in the part's period:

- event segments: LEAD_S before to TAIL_S after each expected P, merged where
  they overlap, with the onsets in them (predicted P, P refined on the
  waveform, magnitude, distance, whether it lies in an earlier event's coda);
- noise segments: NOISE_S-long windows with a LEAD_S lead-in, drawn in a fixed
  pseudo-random order from a 10-minute grid, kept when complete, clear of every
  catalogued event within 300 km and free of a 2-16 Hz burst.

The samples are the vertical component in digitiser counts, with the day's
median removed and the hardware's low-pass applied (docs/07-analog.md,
"Aliasing"), rounded to integers, with a mask of missing samples. They are not
requantised: that depends on the gain and is done when the store is read.

The build is resumable: an output file is written under a temporary name and
renamed when complete, and a finished file is skipped on restart. Each run
appends one provenance record to `<root>/store_v1/<part>/provenance.jsonl`,
and exits nonzero when it has produced nothing and skipped nothing.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from scipy.signal import butter, sosfilt, sosfilt_zi

from . import catalog, splits, waveforms

VERSION = "store_v1"
FS = waveforms.FS
DAY = 86400.0
MARGIN_S = 300.0  # read this much beyond a day on each side, for lead-ins and filter start-up
LEAD_S = 120.0
TAIL_S = 150.0
NOISE_S = 600.0
NOISE_PER_DAY = {"search": 1, "validation": 2}
NOISE_RADIUS_KM = 300.0
BURST_BAND = (2.0, 16.0)
BURST_MAX_DB = 10.0
LOWPASS_HZ = 35.0
LOWPASS_ORDER = 2
PICK_BAND = (1.0, 45.0)  # the band the reference P is refined in (as bandsnet's labels)
EVENT, NOISE = 0, 1

_LOW = butter(LOWPASS_ORDER, LOWPASS_HZ, "lowpass", fs=FS, output="sos")
_PICK = butter(4, PICK_BAND, "bandpass", fs=FS, output="sos")
_BURST = butter(4, BURST_BAND, "bandpass", fs=FS, output="sos")


def data_root() -> Path:
    return Path(os.environ.get("TINYPICKER_DATA", Path.home() / "data" / "tinypicker"))


def runs(ok: np.ndarray) -> list[tuple[int, int]]:
    """[a, b) of each run of True."""
    edges = np.flatnonzero(np.diff(np.r_[0, ok.astype(np.int8), 0]))
    return list(zip(edges[::2].tolist(), edges[1::2].tolist()))


def causal(sos: np.ndarray, x: np.ndarray, missing: np.ndarray) -> np.ndarray:
    """Causal filter of each contiguous run, started at rest on the run's first
    sample; 0 where missing."""
    y = np.zeros(len(x))
    zi = sosfilt_zi(sos)
    for a, b in runs(~missing):
        y[a:b], _ = sosfilt(sos, x[a:b], zi=zi * x[a])
    return y


def aic_onset(x: np.ndarray) -> int:
    """Maeda's AIC change point (bandsnet/src/bandsnet/labels.py, commit 2e2a290)."""
    n = len(x)
    if n < 8:
        raise ValueError("segment too short for an AIC pick")
    x = x.astype(np.float64) - x.mean()
    c1, c2 = np.cumsum(x), np.cumsum(x * x)
    k = np.arange(2, n - 2)
    var_a = c2[k - 1] / k - (c1[k - 1] / k) ** 2
    m = n - k
    var_b = (c2[-1] - c2[k - 1]) / m - ((c1[-1] - c1[k - 1]) / m) ** 2
    eps = 1e-12 * max(c2[-1] / n, 1e-30)
    aic = k * np.log(var_a + eps) + (m - 1) * np.log(var_b + eps)
    return int(k[np.argmin(aic)])


def refine_p(z: np.ndarray, missing: np.ndarray, p_guess: float, s_guess: float | None,
             before_s: float = 2.0, after_s: float = 3.0, min_snr: float = 2.0) -> tuple[float, bool, float]:  # fmt: skip
    """Moves a predicted P (in samples) onto the waveform's onset: AIC on the
    band-passed vertical in [p - before_s, p + after_s], stopping 0.5 s before S;
    accepted if the RMS of the second after is `min_snr` times the second before.
    Returns (pick sample, accepted, snr); on rejection the pick is `p_guess`.
    (bandsnet/src/bandsnet/labels.py, commit 2e2a290, without its settle time.)"""
    lo = int(max(0, p_guess - before_s * FS))
    hi = int(min(len(z), p_guess + after_s * FS))
    if s_guess is not None and np.isfinite(s_guess):
        hi = min(hi, int(s_guess - 0.5 * FS))
    if hi - lo < int(1.5 * FS) or missing[lo:hi].any():
        return float(p_guess), False, float("nan")
    pick = lo + aic_onset(z[lo:hi])
    w = int(FS)
    pre, post = z[max(0, pick - w) : pick], z[pick : pick + w]
    if len(pre) < w // 2 or len(post) < w // 2:
        return float(p_guess), False, float("nan")
    snr = float(np.sqrt(np.mean(post**2) / max(np.mean(pre**2), 1e-30)))
    if snr < min_snr:
        return float(p_guess), False, snr
    return float(pick), True, snr


def burst_db(band: np.ndarray) -> float:
    """Largest 1 s rise of the 2-16 Hz level over the window's median, in dB. After
    bandsnet's screen (screen.py), simplified to one band: the level is the RMS in
    1 s windows every 0.1 s."""
    w, hop = int(FS), int(FS / 10)
    c = np.cumsum(np.r_[0.0, band**2])
    starts = np.arange(0, len(band) - w + 1, hop)
    level = 10.0 * np.log10(np.maximum((c[starts + w] - c[starts]) / w, 1e-30))
    return float(level.max() - np.median(level))


def slot_order(station: str, day: float) -> np.ndarray:
    """The day's 144 ten-minute slots in a fixed pseudo-random order."""
    seed = int.from_bytes(hashlib.sha256(f"{VERSION}:{station}:{int(day)}".encode()).digest()[:8], "little")
    return np.random.default_rng(seed).permutation(int(DAY / NOISE_S))


def build_day(station: str, part: splits.Part, raw: bytes, day: float, lo: float, hi: float,
              cat: catalog.Catalog, taup: catalog.TravelTimes) -> dict | None:  # fmt: skip
    """Segments and onsets of one UTC day [day, day + DAY), reading [lo, hi) around it."""
    got = waveforms.Chunk(station, raw, lo, hi).vertical(lo, hi)
    if got is None:
        return None
    x, missing = got
    if (~missing).sum() < FS * 60:
        return None
    offset = float(np.median(x[~missing]))
    x = np.where(missing, 0.0, x - offset)
    low = causal(_LOW, x, missing)
    pick = causal(_PICK, x, missing)
    lat, lon = splits.STATIONS[station]
    n = len(x)
    d0, d1 = max(day, part.t0), min(day + DAY, part.t1)

    def idx(t: float) -> int:
        return int(round((t - lo) * FS))

    # --- expected onsets with P in this day
    onsets = []
    for a in cat.arrivals(lat, lon, d0, d1, taup):
        if not d0 <= a.p < d1:
            continue
        earlier = [e for e in cat.ringing(lat, lon, a.p - 1.0, a.p, taup) if e.p < a.p - 0.5 and e.event_id != a.event_id]
        s_guess = None if a.s is None else (a.s - lo) * FS
        ref, ok, snr = refine_p(pick, missing, (a.p - lo) * FS, s_guess)
        onsets.append(dict(event_id=a.event_id, mag=a.magnitude, dist=a.dist_km, depth=a.depth_km,
                           p_pred=a.p, p_ref=lo + ref / FS, refined=ok, snr=snr, in_coda=bool(earlier)))  # fmt: skip

    # --- event segments, merged
    spans: list[list[float]] = []
    for o in sorted(onsets, key=lambda o: o["p_pred"]):
        a, b = max(o["p_pred"] - LEAD_S, lo), min(o["p_pred"] + TAIL_S, hi)
        if spans and a <= spans[-1][1]:
            spans[-1][1] = max(spans[-1][1], b)
        else:
            spans.append([a, b])
    segments = [(a, b, EVENT, float("nan")) for a, b in spans]

    # --- noise segments
    want, tried, rejected = NOISE_PER_DAY[part.name], 0, {"incomplete": 0, "catalogued": 0, "burst": 0}
    for slot in slot_order(station, day):
        if want == 0:
            break
        t0 = day + slot * NOISE_S
        a, b = t0 - LEAD_S, t0 + NOISE_S
        if a < max(lo, part.t0) or b > min(hi, part.t1) or splits.in_excluded(a, b):
            continue
        tried += 1
        if missing[idx(a) : idx(b)].any():
            rejected["incomplete"] += 1
            continue
        if cat.any_event(lat, lon, a, b, taup, NOISE_RADIUS_KM):
            rejected["catalogued"] += 1
            continue
        rise = burst_db(causal(_BURST, x[idx(a) : idx(b)], missing[idx(a) : idx(b)])[idx(t0) - idx(a) :])
        if rise >= BURST_MAX_DB:
            rejected["burst"] += 1
            continue
        segments.append((a, b, NOISE, rise))
        want -= 1

    out_segments = []
    for a, b, kind, rise in segments:
        i, j = max(idx(a), 0), min(idx(b), n)
        if j - i < FS:
            continue
        out_segments.append(dict(t0=lo + i / FS, kind=kind, burst_db=rise,
                                 data=np.rint(low[i:j]).astype(np.int32), missing=missing[i:j].copy()))  # fmt: skip
    return dict(segments=out_segments, onsets=onsets, offset=offset,
                noise=dict(tried=tried, kept=NOISE_PER_DAY[part.name] - want, **rejected),
                missing_fraction=float(missing[idx(d0) : idx(d1)].mean()) if d1 > d0 else 1.0)  # fmt: skip


def open_days(part: splits.Part, a: float, b: float) -> list[float]:
    """UTC days that overlap both the file span [a, b) and the part's period and do
    not touch the excluded fortnight."""
    first = np.floor(max(a, part.t0) / DAY) * DAY
    days = []
    d = first
    while d < min(b, part.t1):
        if not splits.in_excluded(d - MARGIN_S, d + DAY + MARGIN_S):
            days.append(float(d))
        d += DAY
    return days


def build_file(station: str, part: splits.Part, a: float, b: float, path: Path, out: Path,
               cat: catalog.Catalog, taup: catalog.TravelTimes) -> dict:  # fmt: skip
    raw = waveforms.zip_bytes(path)
    sha = hashlib.sha256(raw).hexdigest()
    seg_t0, seg_kind, seg_len, seg_burst, seg_day, data, missing = [], [], [], [], [], [], []
    on: dict[str, list] = {k: [] for k in ("event_id", "mag", "dist", "depth", "p_pred", "p_ref", "refined", "snr", "in_coda", "segment")}
    days_meta = []
    for day in open_days(part, a, b):
        lo, hi = max(day - MARGIN_S, a, part.t0), min(day + DAY + MARGIN_S, b, part.t1)
        if splits.in_excluded(lo, hi) or hi - lo < 60:
            continue
        res = build_day(station, part, raw, day, lo, hi, cat, taup)
        if res is None:
            days_meta.append(dict(day=day, empty=True))
            continue
        base = len(seg_t0)
        for s in res["segments"]:
            seg_t0.append(s["t0"]); seg_kind.append(s["kind"]); seg_len.append(len(s["data"]))  # noqa: E702
            seg_burst.append(s["burst_db"]); seg_day.append(day); data.append(s["data"]); missing.append(s["missing"])  # noqa: E702
        ends = [(s["t0"], s["t0"] + len(s["data"]) / FS, s["kind"]) for s in res["segments"]]
        for o in res["onsets"]:
            seg = next((base + k for k, (t0, t1, kind) in enumerate(ends) if kind == EVENT and t0 <= o["p_pred"] < t1), -1)
            for key in on:
                on[key].append(seg if key == "segment" else o[key])
        days_meta.append(dict(day=day, offset=res["offset"], missing_fraction=res["missing_fraction"],
                              onsets=len(res["onsets"]), noise=res["noise"]))  # fmt: skip
    seg_off = np.r_[0, np.cumsum(seg_len)][:-1] if seg_len else np.zeros(0, np.int64)
    meta = dict(version=VERSION, station=station, part=part.name, archive=str(path), archive_bytes=path.stat().st_size,
                miniseed_sha256=sha, span=[a, b], days=days_meta)  # fmt: skip
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".partial")
    with tmp.open("wb") as f:
        np.savez(
            f,
            seg_t0=np.array(seg_t0, np.float64), seg_kind=np.array(seg_kind, np.uint8), seg_len=np.array(seg_len, np.int64),
            seg_off=seg_off.astype(np.int64), seg_burst_db=np.array(seg_burst, np.float32), seg_day=np.array(seg_day, np.float64),
            data=np.concatenate(data) if data else np.zeros(0, np.int32),
            missing=np.concatenate(missing) if missing else np.zeros(0, bool),
            on_event_id=np.array(on["event_id"], dtype=str), on_mag=np.array(on["mag"], np.float32),
            on_dist=np.array(on["dist"], np.float32), on_depth=np.array(on["depth"], np.float32),
            on_p_pred=np.array(on["p_pred"], np.float64), on_p_ref=np.array(on["p_ref"], np.float64),
            on_refined=np.array(on["refined"], bool), on_snr=np.array(on["snr"], np.float32),
            on_in_coda=np.array(on["in_coda"], bool), on_segment=np.array(on["segment"], np.int64),
            meta=np.array(json.dumps(meta)),
        )  # fmt: skip
    tmp.replace(out)
    return dict(archive=path.name, miniseed_sha256=sha, onsets=len(on["event_id"]), refined=int(np.sum(on["refined"])) if on["refined"] else 0,
                event_segments=int(np.sum(np.array(seg_kind) == EVENT)) if seg_kind else 0,
                noise_segments=int(np.sum(np.array(seg_kind) == NOISE)) if seg_kind else 0,
                hours=float(np.sum(seg_len)) / FS / 3600.0 if seg_len else 0.0)  # fmt: skip


def git_commit() -> str:
    repo = Path(__file__).resolve().parents[3]
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True).stdout.strip()
    return head + ("+dirty" if dirty else "")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build the windowed store from the archive.")
    ap.add_argument("--part", required=True, choices=sorted(NOISE_PER_DAY))
    ap.add_argument("--station", action="append", help="only these stations of the part (repeatable)")
    ap.add_argument("--limit-files", type=int, help="stop after this many files built in this run")
    args = ap.parse_args(argv)
    part = next(p for p in splits.PARTS if p.name == args.part)
    stations = sorted(args.station or part.stations)
    if bad := [s for s in stations if s not in part.stations]:
        ap.error(f"not stations of {part.name}: {bad}")
    root = data_root() / VERSION / part.name
    todo = []
    for station in stations:
        for a, b, path in waveforms.index(station):
            if a < part.t1 and part.t0 < b and open_days(part, a, b):
                todo.append((station, a, b, path, root / station / (path.stem + ".npz")))
    pending = [t for t in todo if not t[4].exists()]
    print(f"{part.name}: {len(todo)} archive files, {len(todo) - len(pending)} already built, {len(pending)} to build -> {root}", flush=True)
    cat, taup = catalog.Catalog(), catalog.TravelTimes()
    built, t_start = [], time.time()
    for k, (station, a, b, path, out) in enumerate(pending):
        if args.limit_files is not None and len(built) >= args.limit_files:
            break
        t = time.time()
        res = build_file(station, part, a, b, path, out, cat, taup)
        built.append(res)
        done = time.time() - t_start
        left = (min(len(pending), args.limit_files or len(pending)) - len(built)) * done / len(built)
        print(f"[{k + 1}/{len(pending)}] {station} {path.name}: {res['onsets']} onsets ({res['refined']} refined), "
              f"{res['event_segments']} event and {res['noise_segments']} noise segments, {res['hours']:.1f} h stored, "
              f"{time.time() - t:.0f} s; elapsed {done / 60:.1f} min, about {left / 60:.0f} min left", flush=True)  # fmt: skip
    record = dict(
        when=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), argv=sys.argv if argv is None else ["tinypicker.store", *argv],
        commit=git_commit(), version=VERSION, part=part.name, stations=stations,
        parameters=dict(lead_s=LEAD_S, tail_s=TAIL_S, noise_s=NOISE_S, noise_per_day=NOISE_PER_DAY[part.name],
                        noise_radius_km=NOISE_RADIUS_KM, burst_band=BURST_BAND, burst_max_db=BURST_MAX_DB,
                        lowpass_hz=LOWPASS_HZ, lowpass_order=LOWPASS_ORDER, pick_band=PICK_BAND, margin_s=MARGIN_S,
                        visibility=catalog.VISIBILITY, excluded=splits.EXCLUDED, period=[part.t0, part.t1]),
        catalogue=dict(path=str(catalog.CATALOG), bytes=catalog.CATALOG.stat().st_size,
                       sha256=hashlib.sha256(catalog.CATALOG.read_bytes()).hexdigest()),
        versions=dict(python=sys.version.split()[0], numpy=np.__version__, scipy=__import__("scipy").__version__,
                      obspy=__import__("obspy").__version__),
        built=built, already_built=len(todo) - len(pending), remaining=len(pending) - len(built),
    )  # fmt: skip
    root.mkdir(parents=True, exist_ok=True)
    with (root / "provenance.jsonl").open("a") as f:
        f.write(json.dumps(record) + "\n")
    print(f"built {len(built)} files, {record['remaining']} remaining; provenance appended to {root / 'provenance.jsonl'}", flush=True)
    if not built and len(todo) == len(pending):
        print("nothing was produced", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
