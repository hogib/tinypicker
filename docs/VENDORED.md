# Code and data copied from other repositories

tinypicker does not import its sibling projects. What it reuses is copied
here, with its origin. A change made at the origin is not picked up; copy it
again and update this table.

| tinypicker | from | commit | changes |
|---|---|---|---|
| `python/src/tinypicker/catalog.py`: `coda_seconds`, `haversine_km`, `TravelTimes`, `VISIBILITY`, `Arrival`, `Catalog` | `bandsnet/src/bandsnet/catalog.py` (itself adapted from `onset/src/onset/catalog.py`, commit 5a31ce8) | 2e2a290 | catalogue path settable with `TINYPICKER_CATALOG`; station coordinates from `tinypicker.splits`; `aftermath_of` left out |
| `catalog.Catalog.any_event` | `bandsnet/src/bandsnet/screen.py`, `catalogued` | 2e2a290 | made a method of `Catalog` |
| `python/src/tinypicker/waveforms.py`: `_zip_span`, `index`, `zip_bytes`, `Chunk`, `covering` | `bandsnet/src/bandsnet/waveforms.py` | 2e2a290 | vertical component only; HH at 100 Hz only, other rates refused; one archive root; no extraction cache; the gate is `tinypicker.splits.require_open`, and `index` itself is closed for test stations |
| `python/src/tinypicker/splits.py`: `freeze_level` and the shape of the gate | `bandsnet/src/bandsnet/splits.py` | 2e2a290 | tinypicker's own parts and rules (docs/05-evaluation.md) |
| `splits.STATIONS` (coordinates of 19 stations) | `ayzek/ayzek_code/models/stations.csv` | ee304d9 | the rows of tinypicker's stations only |

The repositories live under `~/Projects/ayzek_and_friends/`. bandsnet and
ayzek are the user's own; bandsnet had uncommitted changes in other files when
this was copied.

Not copied, used as a program: the ayzek v1.0.0 release binary, for the
STA/LTA and FilterPicker baselines (docs/05-evaluation.md, "Baselines").
