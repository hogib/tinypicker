"""Match triggers to expected onsets and count false alarms.

The rules are those of docs/05-evaluation.md ("Unit of scoring", "False
alarms", "Metrics"). A detector is anything that yields, per segment, a list
of `Trigger`s: the time it dated the onset at and the time it declared it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from . import store
from .segments import Onset, Segment

BEFORE_S, AFTER_S = 1.0, 3.0  # a trigger's onset time against a refined reference P
LOOSE_BEFORE_S, LOOSE_AFTER_S = 2.0, 5.0  # against a predicted P that could not be refined
SHIFTS_S = (-391.0, -263.0, -127.0, 127.0, 263.0, 391.0)  # for the chance correction
MIN_LEAD_S = store.LEAD_S - 5.0  # an onset needs this much of the segment before it
MIN_TAIL_S = 10.0  # and this much after it
MAG_BINS = ((0.0, 2.0), (2.0, 3.0), (3.0, 4.0), (4.0, 10.0))


@dataclass(frozen=True)
class Trigger:
    onset: float  # the time the detector dates the onset at, seconds from the segment's start
    declared: float  # the time at which it declared the trigger
    strong: float | None = None  # the time at which it declared a strong event, if it did


@dataclass
class Match:
    onset: Onset
    trigger: Trigger | None
    pick_error: float | None  # trigger's onset time minus the reference P, s
    delay: float | None  # declaration minus the reference P, s


def eligible(seg: Segment, o: Onset) -> bool:
    """An onset is scored when its segment is complete and long enough around it."""
    p = o.p_ref - seg.t0
    return seg.complete and p >= MIN_LEAD_S and seg.seconds - p >= MIN_TAIL_S


def window(o: Onset) -> tuple[float, float]:
    return (BEFORE_S, AFTER_S) if o.refined else (LOOSE_BEFORE_S, LOOSE_AFTER_S)


def match(times: list[tuple[float, float, float]], triggers: list[Trigger]) -> list[int | None]:
    """One-to-one matching in time order. `times` is [(reference time, before,
    after)] sorted by time; each entry gets the index of the earliest unused
    trigger whose onset time lies within [ref - before, ref + after], or None."""
    order = sorted(range(len(triggers)), key=lambda k: triggers[k].onset)
    used: set[int] = set()
    out: list[int | None] = []
    for ref, before, after in times:
        hit = next((k for k in order if k not in used and ref - before <= triggers[k].onset <= ref + after), None)
        if hit is not None:
            used.add(hit)
        out.append(hit)
    return out


def score_event_segment(seg: Segment, triggers: list[Trigger]) -> tuple[list[Match], dict[float, tuple[int, int]]]:
    """The matches of the segment's eligible onsets, and, for each catalogue
    shift, (onsets that stay scorable when shifted, how many of them match)."""
    onsets = [o for o in seg.onsets if eligible(seg, o)]
    times = [(o.p_ref - seg.t0, *window(o)) for o in onsets]
    hits = match(times, triggers)
    matches = []
    for o, (ref, _, _), k in zip(onsets, times, hits):
        tr = None if k is None else triggers[k]
        matches.append(Match(o, tr, None if tr is None else tr.onset - ref, None if tr is None else tr.declared - ref))
    chance = {}
    for shift in SHIFTS_S:
        shifted = sorted((ref + shift, b, a) for ref, b, a in times if MIN_LEAD_S <= ref + shift <= seg.seconds - MIN_TAIL_S)
        chance[shift] = (len(shifted), sum(k is not None for k in match(shifted, triggers)))
    return matches, chance


def noise_false_alarms(seg: Segment, triggers: list[Trigger]) -> tuple[int, float]:
    """(triggers declared in the body of a noise segment, the body's length in
    hours). The lead-in is there for the detector to settle and is not counted."""
    body = seg.seconds - store.LEAD_S
    return sum(1 for tr in triggers if tr.declared >= store.LEAD_S), body / 3600.0


@dataclass
class Tally:
    """Everything one detector did on one set of segments."""

    matches: list[Match] = field(default_factory=list)
    chance: dict[float, list[int]] = field(default_factory=lambda: {s: [0, 0] for s in SHIFTS_S})
    false_alarms: int = 0
    noise_hours: float = 0.0
    skipped_onsets: int = 0
    skipped_segments: int = 0

    def add(self, seg: Segment, triggers: list[Trigger]) -> None:
        if not seg.complete:
            self.skipped_segments += 1
            self.skipped_onsets += len(seg.onsets)
            return
        if seg.kind == store.NOISE:
            n, hours = noise_false_alarms(seg, triggers)
            self.false_alarms += n
            self.noise_hours += hours
            return
        matches, chance = score_event_segment(seg, triggers)
        self.matches += matches
        self.skipped_onsets += len(seg.onsets) - len(matches)
        for s, (n, hit) in chance.items():
            self.chance[s][0] += n
            self.chance[s][1] += hit

    # --- summaries

    def recall(self, select=lambda m: True) -> tuple[float, int, int]:
        """(recall, detected, expected) over the onsets `select` keeps."""
        chosen = [m for m in self.matches if select(m)]
        hit = sum(m.trigger is not None for m in chosen)
        return (hit / len(chosen) if chosen else float("nan")), hit, len(chosen)

    def chance_rate(self) -> float:
        """Fraction of onsets matched when the catalogue is shifted in time."""
        n = sum(v[0] for v in self.chance.values())
        return sum(v[1] for v in self.chance.values()) / n if n else float("nan")

    def false_alarm_rate(self) -> float:
        """False alarms per hour of screened noise."""
        return self.false_alarms / self.noise_hours if self.noise_hours else float("nan")

    def summary(self) -> dict:
        rec, hit, n = self.recall()
        chance = self.chance_rate()
        errors = np.array([m.pick_error for m in self.matches if m.trigger is not None and m.onset.refined])
        delays = np.array([m.delay for m in self.matches if m.trigger is not None and m.onset.refined])

        def part(select) -> dict:
            r, h, k = self.recall(select)
            return dict(recall=r, detected=h, expected=k)

        return dict(
            recall=rec, detected=hit, expected=n,
            chance_rate=chance, recall_chance_corrected=rec - chance if n else float("nan"),
            false_alarms=self.false_alarms, noise_hours=self.noise_hours, false_alarms_per_hour=self.false_alarm_rate(),
            refined=part(lambda m: m.onset.refined), unrefined=part(lambda m: not m.onset.refined),
            first=part(lambda m: not m.onset.in_coda), in_coda=part(lambda m: m.onset.in_coda),
            by_magnitude={f"{a:g}-{b:g}": part(lambda m, a=a, b=b: a <= m.onset.magnitude < b) for a, b in MAG_BINS},
            pick_error=dict(n=len(errors), median=float(np.median(errors)) if len(errors) else float("nan"),
                            spread=float(1.4826 * np.median(np.abs(errors - np.median(errors)))) if len(errors) else float("nan"),
                            within_half_second=float(np.mean(np.abs(errors) <= 0.5)) if len(errors) else float("nan")),
            delay_median=float(np.median(delays)) if len(delays) else float("nan"),
            skipped_onsets=self.skipped_onsets, skipped_segments=self.skipped_segments,
        )  # fmt: skip
