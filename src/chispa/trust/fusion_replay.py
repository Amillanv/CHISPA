"""The check of the replay at a time: the events as they were at a sample time.

At a time T, the events of the store are its joined events (`issued_id`) of the detections with an
`available_at` at or before T, put together with the merges at or before T (`fusion/issued.py`,
method 10.4). The second fusion gives its own joined events and merges. At each sample time this
module makes the two states from the start, as the event record does, and compares them: the same
groups of detections, and the same level of each group (the level after its newest detection).
Times have whole seconds: the resolution of the store.

The sample is frozen before the first run on real data: 200 random seconds of each year, from the
first to the last availability of the year (seed `SEED` plus the year), and the second before,
the second of and the second after each 100th merge, each 100th rise after the first alert of an
event, each followed detection with a time before its publication, and the start of each year.
"""

import random
from bisect import bisect_right
from datetime import UTC, datetime

import numpy as np

from chispa.trust.store_tally import same_groups

SEED, RANDOM_TIMES, STEP = 20261202, 200, 100
AROUND = (-1, 0, 1)
CATEGORIES = ("random", "merge", "rise", "discrepancy", "year start")
EXAMPLES = 10
# The alerts of each event in time sequence; two alerts at one time go by the rank of the level.
ALERTS = "SELECT event_id, at, CASE level WHEN 'LOW' THEN 0 WHEN 'MEDIUM' THEN 1 ELSE 2 END"
ALERTS += " AS rank FROM alerts ORDER BY event_id, at, rank"
SPAN = (
    "SELECT MIN(available_at), MAX(available_at) FROM detections"
    " WHERE available_at >= ? AND available_at < ?"
)


def samples(store, years: list[int], early: list[int]) -> dict:
    """Return the sample times of each category and the population of the random times."""
    chosen: dict[str, list[int]] = {name: [] for name in CATEGORIES}
    population = {}
    for year in years:
        first, last = (seconds(text) for text in store.execute(SPAN, bounds([year])).fetchone())
        population[str(year)] = last - first + 1
        count = min(RANDOM_TIMES, last - first + 1)
        chosen["random"] += sorted(random.Random(SEED + year).sample(range(first, last + 1), count))
    merges = store.execute("SELECT at FROM merges ORDER BY at, absorbed_id, into_id").fetchall()
    chosen["merge"] = _around([seconds(at) for (at,) in merges][STEP - 1 :: STEP])
    rows = store.execute(ALERTS).fetchall()
    later = sorted((at, event, rank) for n, (event, at, rank) in enumerate(rows) if _later(rows, n))
    chosen["rise"] = _around([seconds(at) for at, _, _ in later][STEP - 1 :: STEP])
    chosen["discrepancy"] = _around(early)
    chosen["year start"] = _around([seconds(bounds([year])[0]) for year in years])
    counts = {name: len(set(times)) for name, times in chosen.items()}
    selected = set().union(*chosen.values())
    outside = sorted(time for time in selected if _year(time) not in years)  # No unit replays them.
    return {"times": chosen, "population of the random times": population, "seed": SEED} | {
        "distinct times of each category": counts,
        "distinct times selected": len(selected),
        "distinct times compared": len(selected) - len(outside),
        "selected times outside each unit": outside,
        "merges": len(merges),
        "rises after the first alert": len(later),
    }


def _year(time: int) -> int:
    return datetime.fromtimestamp(time, UTC).year


def seconds(text: str) -> int:
    """Return a time of the store as whole seconds."""
    return int(datetime.fromisoformat(text).timestamp())


def bounds(years: list[int]) -> tuple[str, str]:
    """Return the time range of the availability of some years, as texts of the store."""
    return f"{min(years)}-01-01T00:00:00+00:00", f"{max(years) + 1}-01-01T00:00:00+00:00"


def _later(rows: list[tuple], number: int) -> bool:
    """True for an alert that is not the first alert of its event (rows in event sequence)."""
    return number > 0 and rows[number - 1][0] == rows[number][0]


def _around(times: list[int]) -> list[int]:
    return sorted({time + step for time in times for step in AROUND})


def of_unit(chosen: dict, start: int, end: int) -> dict:
    """Return the sample times of each category in the time range of a unit."""
    return {name: [t for t in times if start <= t < end] for name, times in chosen.items()}


def check(available: list[int], sides: tuple, chosen: dict) -> dict:
    """Compare the two states at each sample time. `sides` is (store, second fusion), each with
    the joined event of each detection, the merges (time, stops, continues) and the levels."""
    times = np.asarray(available, np.int64)
    prepared = [_prepare(*side) for side in sides]
    report = {}
    for name, picked in sorted(chosen.items()):
        found = []
        for time in sorted(set(picked)):
            count = int(np.searchsorted(times, time, "right"))
            states = [_state(side, count, time) for side in prepared]
            if differs := _differs(*states):
                found.append({"time": time, "detections": count} | differs)
        report[name] = {
            "times": len(set(picked)),
            "times with a difference": len(found),
            "examples": found[:EXAMPLES],
        }
    return report


def _prepare(issued: list[int], merges: list[tuple], levels: list[int]) -> dict:
    """Give each joined event a small number, and put the merges in time sequence."""
    ids = np.asarray(issued, np.int64)
    base = int(ids.min()) if len(ids) else 0
    merges = sorted(merges)
    return {
        "ids": ids - base,
        "levels": np.asarray(levels, np.int64),
        "times": [time for time, _, _ in merges],
        "merges": [(stops - base, continues - base) for _, stops, continues in merges],
    }


def _state(side: dict, count: int, time: int) -> tuple[np.ndarray, np.ndarray]:
    """Return the group of each detection available at the time, and the level of its group."""
    parent: dict[int, int] = {}
    for stops, continues in side["merges"][: bisect_right(side["times"], time)]:
        one, two = _root(parent, stops), _root(parent, continues)
        if one != two:
            parent[one] = two
    groups = side["ids"][:count]
    if parent:
        keys = np.asarray(sorted(parent), np.int64)
        roots = np.asarray([_root(parent, key) for key in keys.tolist()], np.int64)
        place = np.minimum(np.searchsorted(keys, groups), len(keys) - 1)
        groups = np.where(keys[place] == groups, roots[place], groups)
    if count == 0:
        return groups, groups
    newest = np.full(int(groups.max()) + 1, -1, np.int64)
    np.maximum.at(newest, groups, np.arange(count))
    return groups, side["levels"][newest[groups]]


def _root(parent: dict[int, int], number: int) -> int:
    while number in parent:
        number = parent[number]
    return number


def _differs(store: tuple, mine: tuple) -> dict:
    """Return the count of detections in another group and with another level, if any."""
    groups, labels = store[0], mine[0]
    if len(groups) == 0:
        return {}
    to_mine = np.full(int(groups.max()) + 1, -1, np.int64)
    to_mine[groups] = labels
    to_store = np.full(int(labels.max()) + 1, -1, np.int64)
    to_store[labels] = groups
    if ((to_mine[groups] != labels) | (to_store[labels] != groups)).any():  # A quick test first.
        other = int(np.count_nonzero(~same_groups(groups, labels)))
    else:
        other = 0
    level = int(np.count_nonzero(store[1] != mine[1]))
    found = {"in another group": other, "with another level": level}
    return found if other or level else {}
