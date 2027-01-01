"""Build a sample of whole days, for the unscreened false-alarm rate.

    uv run python -m tinypicker.wholedays --part search|validation [--days 3]

docs/05-evaluation.md, "False alarms": the noise screen removes the impulsive
noise that separates a good trigger from a poor one, so the rate of triggers
that match no expected onset on unscreened data is reported beside the
screened rate. This builds the unscreened data: for each station of the part,
`--days` whole UTC days with no missing sample, taken in a fixed pseudo-random
order from the days the archive holds in the part's period.

Each day is one file `<root>/wholedays_v1/<part>/<STA>/<YYYY-MM-DD>.npz` in the
store's format: one segment from LEAD_S before the day to its end, with every
expected onset of the day. Resumable: a finished day is skipped, a day with a
gap is recorded as rejected and not tried again. A provenance record is
appended per run; the exit code is nonzero when nothing is produced or kept.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
import time
from pathlib import Path

import numpy as np

from . import catalog, splits, store, waveforms

VERSION = "wholedays_v1"
DAY, FS = store.DAY, store.FS


def day_order(station: str, days: list[float]) -> list[float]:
    seed = int.from_bytes(hashlib.sha256(f"{VERSION}:{station}".encode()).digest()[:8], "little")
    return [days[k] for k in np.random.default_rng(seed).permutation(len(days))]


def candidate_days(station: str, part: splits.Part) -> list[tuple[float, float, float, Path]]:
    """(day, file start, file end, path) for every UTC day that lies, with its
    margins, inside one archive file and inside the part's period."""
    out = []
    for a, b, path in waveforms.index(station):
        for day in store.open_days(part, a, b):
            lo, hi = day - store.MARGIN_S, day + DAY + store.MARGIN_S
            if a <= lo and hi <= b and part.t0 <= lo and hi <= part.t1:
                out.append((day, a, b, path))
    return out


def build_day(station: str, raw: bytes, day: float, cat: catalog.Catalog, taup: catalog.TravelTimes) -> dict | None:
    lo, hi = day - store.MARGIN_S, day + DAY + store.MARGIN_S
    got = waveforms.Chunk(station, raw, lo, hi).vertical(lo, hi)
    if got is None:
        return None
    x, missing = got
    i0, i1 = int(round((store.MARGIN_S - store.LEAD_S) * FS)), int(round((store.MARGIN_S + DAY) * FS))
    if missing[i0:i1].any():
        return None
    offset = float(np.median(x[~missing]))
    x = np.where(missing, 0.0, x - offset)
    low = store.causal(store._LOW, x, missing)
    pick = store.causal(store._PICK, x, missing)
    lat, lon = splits.STATIONS[station]
    on: dict[str, list] = {k: [] for k in ("event_id", "mag", "dist", "depth", "p_pred", "p_ref", "refined", "snr", "in_coda", "segment")}
    for a in cat.arrivals(lat, lon, day, day + DAY, taup):
        if not day <= a.p < day + DAY:
            continue
        earlier = [e for e in cat.ringing(lat, lon, a.p - 1.0, a.p, taup) if e.p < a.p - 0.5 and e.event_id != a.event_id]
        ref, ok, snr = store.refine_p(pick, missing, (a.p - lo) * FS, None if a.s is None else (a.s - lo) * FS)
        for key, v in dict(event_id=a.event_id, mag=a.magnitude, dist=a.dist_km, depth=a.depth_km, p_pred=a.p,
                           p_ref=lo + ref / FS, refined=ok, snr=snr, in_coda=bool(earlier), segment=0).items():  # fmt: skip
            on[key].append(v)
    return dict(t0=lo + i0 / FS, data=np.rint(low[i0:i1]).astype(np.int32), on=on, offset=offset)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build a sample of whole days for the unscreened false-alarm rate.")
    ap.add_argument("--part", required=True, choices=["search", "validation"])
    ap.add_argument("--days", type=int, default=3, help="whole days per station")
    args = ap.parse_args(argv)
    part = next(p for p in splits.PARTS if p.name == args.part)
    root = store.data_root() / VERSION / part.name
    cat, taup = catalog.Catalog(), catalog.TravelTimes()
    built, kept_total, t_start = [], 0, time.time()
    for station in sorted(part.stations):
        folder = root / station
        folder.mkdir(parents=True, exist_ok=True)
        rejected_file = folder / "rejected.json"
        rejected = set(json.loads(rejected_file.read_text())) if rejected_file.exists() else set()
        cands = {d: (a, b, p) for d, a, b, p in candidate_days(station, part)}
        kept = 0
        for day in day_order(station, sorted(cands)):
            if kept >= args.days:
                break
            name = dt.datetime.fromtimestamp(day, dt.timezone.utc).strftime("%Y-%m-%d")
            out = folder / f"{name}.npz"
            if out.exists():
                kept += 1
                continue
            if name in rejected:
                continue
            a, b, path = cands[day]
            t = time.time()
            raw = waveforms.zip_bytes(path)
            res = build_day(station, raw, day, cat, taup)
            if res is None:
                rejected.add(name)
                rejected_file.write_text(json.dumps(sorted(rejected)))
                print(f"{station} {name}: has a gap, rejected ({time.time() - t:.0f} s)", flush=True)
                continue
            on = res["on"]
            meta = dict(version=VERSION, station=station, part=part.name, archive=str(path), miniseed_sha256=hashlib.sha256(raw).hexdigest(),
                        day=day, offset=res["offset"])  # fmt: skip
            tmp = out.with_name(out.name + ".partial")
            with tmp.open("wb") as f:
                np.savez(
                    f, seg_t0=np.array([res["t0"]]), seg_kind=np.array([store.EVENT], np.uint8), seg_len=np.array([len(res["data"])], np.int64),
                    seg_off=np.zeros(1, np.int64), seg_burst_db=np.array([np.nan], np.float32), seg_day=np.array([day]),
                    data=res["data"], missing=np.zeros(len(res["data"]), bool),
                    on_event_id=np.array(on["event_id"], dtype=str), on_mag=np.array(on["mag"], np.float32),
                    on_dist=np.array(on["dist"], np.float32), on_depth=np.array(on["depth"], np.float32),
                    on_p_pred=np.array(on["p_pred"], np.float64), on_p_ref=np.array(on["p_ref"], np.float64),
                    on_refined=np.array(on["refined"], bool), on_snr=np.array(on["snr"], np.float32),
                    on_in_coda=np.array(on["in_coda"], bool), on_segment=np.array(on["segment"], np.int64),
                    meta=np.array(json.dumps(meta)),
                )  # fmt: skip
            tmp.replace(out)
            kept += 1
            built.append(dict(station=station, day=name, onsets=len(on["event_id"]), archive=path.name, miniseed_sha256=meta["miniseed_sha256"]))
            print(f"{station} {name}: kept, {len(on['event_id'])} expected onsets ({time.time() - t:.0f} s; elapsed {(time.time() - t_start) / 60:.1f} min)", flush=True)
        kept_total += kept
        if kept < args.days:
            print(f"{station}: only {kept} of {args.days} complete days found", flush=True)
    rec = dict(when=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), argv=sys.argv if argv is None else argv,
               commit=store.git_commit(), version=VERSION, part=part.name, days_per_station=args.days, built=built, kept=kept_total,
               parameters=dict(lead_s=store.LEAD_S, margin_s=store.MARGIN_S, lowpass_hz=store.LOWPASS_HZ, lowpass_order=store.LOWPASS_ORDER),
               catalogue=dict(path=str(catalog.CATALOG), sha256=hashlib.sha256(catalog.CATALOG.read_bytes()).hexdigest()))  # fmt: skip
    root.mkdir(parents=True, exist_ok=True)
    with (root / "provenance.jsonl").open("a") as f:
        f.write(json.dumps(rec) + "\n")
    print(f"{part.name}: {kept_total} whole days in place, {len(built)} built now -> {root}", flush=True)
    return 0 if kept_total else 1


if __name__ == "__main__":
    sys.exit(main())
