"""Counting of unmatched triggers on a whole-day segment."""

import numpy as np

from tinypicker import store
from tinypicker.score import Trigger
from tinypicker.segments import FS, Onset, Segment
from tinypicker.unscreened import AFTER_EVENT_S, count

T0 = 1_700_000_000.0


def test_count_splits_matched_after_event_and_elsewhere():
    n = int(3720 * FS)  # the lead-in and one hour
    onsets = (Onset("a", 2.5, 40.0, T0 + 1000.0, T0 + 1000.0, True, False),)
    seg = Segment("BKES", T0, store.EVENT, np.zeros(n, np.int32), np.zeros(n, bool), onsets, "synthetic")
    triggers = [
        Trigger(50.0, 50.3),  # in the lead-in: not counted
        Trigger(1000.2, 1000.5),  # the onset
        Trigger(1030.0, 1030.3),  # a later phase of the same event
        Trigger(1000.0 + AFTER_EVENT_S + 1.0, 1000.0 + AFTER_EVENT_S + 1.3),  # past the event
        Trigger(3000.0, 3000.3),  # elsewhere
    ]
    c = count(seg, triggers)
    assert c["triggers"] == 4 and c["matched"] == 1 and c["after_event"] == 1 and c["elsewhere"] == 2
    assert c["onsets"] == 1 and abs(c["hours"] - 1.0) < 1e-9
