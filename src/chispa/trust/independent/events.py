"""An independent replay of the fusion rules: detections into events, passes, levels and alerts.

It follows the written rules of `docs/method.md` 10.2 to 10.4, not the code of `fusion/`. Three
written rules permit two readings. The caller chooses one reading of each (`READINGS`):

- `cell_time`: the time that a cell keeps. "last": the observation time of the detection that
  occupied it last (the frozen independent reading). "newest": the newest observation time of all
  detections that occupied it (the reading of the code of 2026-12-01).
- `passes`: which times of one platform are one pass. "chain": times with gaps of not more than the
  pass gap, in each sequence of arrival (independent). "first": a time is a new pass if it is
  farther than the gap from each kept time, and the first time of a pass is kept (the code).
- `pass_key`: what "one platform" is. "platform" (independent), "family": the sensor family and the
  platform (the code), "source": the source, the family and the platform (a measure only).

`alias` gives a platform the name of a different platform (a measure only). A GOES time goes to the
start of its scan, and only an equal start is one pass, in each reading. A detection is a tuple in
the sequence of `FIELDS`, with times in whole seconds. The caller gives the detections in the
sequence of the replay. The caller also gives the values of the rules (`RULES`). The conversion
from metres to degrees and the cell origin are conventions of the code: the method does not give
them.
"""

import math
from bisect import bisect_left
from heapq import merge as in_sequence
from itertools import pairwise

LEVELS = ("LOW", "MEDIUM", "HIGH")
FIELDS = ("family", "platform", "source", "observed", "available", "lat", "lon", "footprint_m")
FIELDS += ("high",)
RULES = ("cell_deg", "margin_m", "window_s", "pass_gap_s", "scan_s", "m_per_deg")
READINGS = {
    "cell_time": ("last", "newest"),
    "passes": ("chain", "first"),
    "pass_key": ("platform", "family", "source"),
}
WRITTEN = {"cell_time": "last", "passes": "chain", "pass_key": "platform", "alias": {}}
CODE = {"cell_time": "newest", "passes": "first", "pass_key": "family", "alias": {}}
SCAN_FAMILY = "abi"  # GOES: a pass is one scan.


class Times:
    """The times of one platform in one event, and the count of its passes."""

    def __init__(self, gap: int, chain: bool) -> None:
        self.gap, self.chain = gap, chain
        self.times: list[int] = []
        self.starts: set[int] = set()  # A gap of zero: each different time is a pass.
        self.breaks = 0  # "chain": the gaps of more than the pass gap.

    def count(self) -> int:
        if self.gap == 0:
            return len(self.starts)
        if self.chain:
            return self.breaks + 1 if self.times else 0
        return len(self.times)

    def add(self, time: int) -> None:
        if self.gap == 0:
            self.starts.add(time)
        elif self.chain:
            self._insert(time)
        elif all(abs(time - kept) > self.gap for kept in self.times):
            self.times.append(time)

    def _insert(self, time: int) -> None:
        """Put a time in sequence, and count the gaps again at its place only."""
        times, at = self.times, bisect_left(self.times, time)
        left = times[at - 1] if at else None
        right = times[at] if at < len(times) else None
        if left is not None and right is not None:
            self.breaks -= right - left > self.gap
        self.breaks += (left is not None and time - left > self.gap) + (
            right is not None and right - time > self.gap
        )
        times.insert(at, time)

    def absorb(self, other: "Times") -> None:
        if self.gap == 0:
            self.starts |= other.starts
        elif self.chain:
            self.times = list(in_sequence(self.times, other.times))
            self.breaks = sum(after - before > self.gap for before, after in pairwise(self.times))
        else:
            for time in other.times:
                self.add(time)


class Event:
    """The evidence of one event: its sensor families, its passes and its marks of a high
    source confidence."""

    def __init__(self) -> None:
        self.families: set[str] = set()
        self.passes: dict[tuple, Times] = {}
        self.high = False

    def level(self) -> int:
        """HIGH: two or more sensor families. MEDIUM: a high source confidence, or two or more
        passes (of one family, because a second family gives HIGH). LOW: the other events."""
        if len(self.families) >= 2:
            return 2
        return 1 if self.high or self.pass_count() >= 2 else 0

    def pass_count(self) -> int:
        return sum(times.count() for times in self.passes.values())

    def text(self) -> str:
        return "+".join(sorted(self.families))


class Fusion:
    """The replay of one unit of detections. `add` takes the detections in sequence."""

    def __init__(self, rules: dict, reading: dict) -> None:
        self.rules, self.reading = rules, reading
        self.cells: dict[tuple[int, int], tuple[int, int]] = {}  # cell -> (event, time)
        self.parent: list[int] = []
        self.events: dict[int, Event] = {}
        self.issued: list[int] = []  # The event that each detection joined at its time.
        self.levels: list[int] = []  # The level of that event after the detection.
        self.creators: list[int] = []  # The detection that started each event.
        self.merges: list[tuple[int, int, int]] = []  # (time, the event that stops, the event)
        self.changes: list[tuple] = []  # (event, time, level, families, passes, detection)
        self.counts = {"joins that need the end of the window": 0, "levels that go down": 0}

    def add(self, index: int, detection: tuple) -> None:
        family, platform, source, observed, available, lat, lon, footprint_m, high = detection
        covered = cells(lat, lon, footprint_m, self.rules)
        number, before = self._join(covered, observed, available, index)
        event = self.events[number]
        event.families.add(family)
        self._pass(event, family, platform, source).add(_pass_time(family, observed, self.rules))
        event.high |= bool(high)
        newest = self.reading["cell_time"] == "newest"
        for cell in covered:
            old = self.cells.get(cell)
            time = max(observed, old[1]) if newest and old is not None else observed
            self.cells[cell] = (number, time)
        level = event.level()
        self.issued.append(number)
        self.levels.append(level)
        if before is not None and level < before:
            self.counts["levels that go down"] += 1
        if level != before:
            self.changes.append((number, available, level, event.text(), event.pass_count(), index))

    def _join(self, covered: list, observed: int, available: int, index: int) -> tuple:
        """Return the event of a detection and its level before the detection (None: a new event).
        Two or more near events merge into the oldest."""
        window, roots, strict = self.rules["window_s"], set(), set()
        for cell in covered:
            entry = self.cells.get(cell)
            if entry is not None and abs(observed - entry[1]) <= window:
                root = self.find(entry[0])
                roots.add(root)
                if abs(observed - entry[1]) < window:
                    strict.add(root)
        self.counts["joins that need the end of the window"] += roots != strict
        if not roots:
            number = len(self.parent)
            self.parent.append(number)
            self.events[number] = Event()
            self.creators.append(index)
            return number, None
        number, *others = sorted(roots)
        event = self.events[number]
        before = event.level()
        for other in others:
            self.parent[other] = number
            absorbed = self.events.pop(other)
            event.families |= absorbed.families
            event.high |= absorbed.high
            for key, times in absorbed.passes.items():
                self._times(event, key, times.gap).absorb(times)
            self.merges.append((available, other, number))
        return number, before

    def _pass(self, event: Event, family: str, platform: str, source: str) -> Times:
        platform = self.reading["alias"].get(platform, platform)
        key = {"platform": (platform,), "family": (family, platform)}.get(
            self.reading["pass_key"], (source, family, platform)
        )
        return self._times(event, key, 0 if family == SCAN_FAMILY else self.rules["pass_gap_s"])

    def _times(self, event: Event, key: tuple, gap: int) -> Times:
        if key not in event.passes:
            event.passes[key] = Times(gap, self.reading["passes"] == "chain")
        return event.passes[key]

    def find(self, number: int) -> int:
        root = number
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[number] != root:  # Make the next search short.
            self.parent[number], number = root, self.parent[number]
        return root

    def result(self) -> dict:
        """Return the replay: for each detection its event at the end, its joined event and its
        level after it, and the merges, the level changes at their time, the rises of each event at
        the end, and each event at the end."""
        final = [self.find(number) for number in range(len(self.parent))]
        return {
            "final": [final[number] for number in self.issued],
            "issued": self.issued,
            "levels": self.levels,
            "creators": self.creators,
            "merges": self.merges,
            "changes": self.changes,  # Each level change of a joined event at its time, as issued.
            "rises": rises(self.changes, final),
            "events": {
                number: (event.text(), event.pass_count(), event.level())
                for number, event in sorted(self.events.items())
            },
            "counts": dict(self.counts),
        }


def _pass_time(family: str, observed: int, rules: dict) -> int:
    return observed - observed % rules["scan_s"] if family == SCAN_FAMILY else observed


def cells(lat: float, lon: float, footprint_m: float, rules: dict) -> list[tuple[int, int]]:
    """Return the cells of the square of the footprint plus the margin, on each side of the
    centre. `m_per_deg` is (the metres of one degree of latitude, of longitude at the equator)."""
    reach_m = footprint_m + rules["margin_m"]
    d_lat = reach_m / rules["m_per_deg"][0]
    d_lon = reach_m / (rules["m_per_deg"][1] * math.cos(math.radians(lat)))
    cell = rules["cell_deg"]
    rows = range(math.floor((lat - d_lat) / cell), math.floor((lat + d_lat) / cell) + 1)
    cols = range(math.floor((lon - d_lon) / cell), math.floor((lon + d_lon) / cell) + 1)
    return [(row, col) for row in rows for col in cols]


def rises(changes: list[tuple], final: list[int]) -> list[tuple]:
    """Return the alerts: each change that takes the level of an event at the end above each level
    that it had before. A merged event thus keeps the first alert of each level of its parts."""
    highest: dict[int, int] = {}
    found = []
    for number, at, level, families, passes, index in changes:
        event = final[number]
        if level > highest.get(event, -1):
            highest[event] = level
            found.append((event, at, level, families, passes, index))
    return found
