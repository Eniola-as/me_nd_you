"""How long pages take to make, as dated totals in a few steps of time.
Kept in memory and written every so often, so it costs next to nothing."""

import threading
from collections import Counter as Tally

STEPS_MS = (100, 250, 500, 1000, 2000)  # The last one holds everything slower.
WRITE_EVERY = 25

_lock = threading.Lock()
_waiting = Tally()


def note(seconds, today):
    from .counting import bump

    ms = seconds * 1000
    step = next((s for s in STEPS_MS if ms <= s), "more")
    with _lock:
        _waiting[(today, step)] += 1
        if sum(_waiting.values()) < WRITE_EVERY:
            return
        ready = dict(_waiting)
        _waiting.clear()
    for (day, name), n in ready.items():
        bump(day, f"page_ms:{name}", n)


def half_within(counts):
    """The middle page's time in ms, from {step: how many}; None for none."""
    total = sum(counts.values())
    if not total:
        return None
    before, low = 0, 0
    for step in STEPS_MS:
        n = counts.get(str(step), 0)
        if n and before + n >= total / 2:
            return round(low + (step - low) * (total / 2 - before) / n)
        before, low = before + n, step
    return STEPS_MS[-1]
