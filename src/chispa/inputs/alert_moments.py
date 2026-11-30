"""The alerts of a span of time at their moments: what the row of an alert reads from the store.

`alert_inputs.py` makes the row of an alert at a moment. This module reads the store for it, one
time for a span of time: the detections in the region that CHISPA had, the merges, the first
detection of each alert that is a unit, and the fire activity of each day. Then it gives the event
of each alert as it was at each moment. An alert is an issued id: at a moment, its event holds the
alerts that merged with it up to that moment, and not the alerts that merged later
(`fusion/issued.py`). The pool reads a year as one span, and the live step reads the last days:
the two use this one reader. It imports no model. `docs/method.md` section 7.4 gives the rules of
a unit and of a moment.
"""

import sqlite3
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import numpy as np

from chispa import config
from chispa.fusion.issued import Replay
from chispa.fusion.store import to_text
from chispa.inputs import alert_detections, alert_layers

SELECT = """
SELECT d.source, d.sensor_family, m.level, d.platform, m.event_id,
       CAST(strftime('%s', d.observed_at) AS INTEGER),
       CAST(strftime('%s', d.available_at) AS INTEGER),
       CAST(substr(d.observed_at, 6, 2) AS INTEGER),
       CAST(strftime('%j', d.observed_at) AS INTEGER), d.lat, d.lon, d.footprint_m, d.frp_mw,
       d.source_confidence = 'high', m.issued_id
FROM detections d JOIN memberships m ON m.detection_id = d.id
"""
TEXT = ("source", "family", "level", "platform")
NUMBERS = ("event", "observed", "available", "month", "day", "lat", "lon", "footprint_m")
NUMBERS += ("frp_mw", "high", "issued")
IN_SPAN = "WHERE d.available_at >= ? AND d.available_at < ?"
MERGES = """
SELECT CAST(strftime('%s', at) AS INTEGER), absorbed_id, into_id FROM merges
WHERE at >= ? AND at < ?
"""
# The time when CHISPA had the first detection of each alert of some ids. The text of a time
# has one format in the store: the smallest text is the first time.
STARTS = """
SELECT m.issued_id, CAST(strftime('%s', MIN(d.available_at)) AS INTEGER)
FROM detections d JOIN memberships m ON m.detection_id = d.id
WHERE m.issued_id >= ? AND m.issued_id <= ? GROUP BY m.issued_id
"""
MOMENTS = ("0", "24")  # The two moments of an alert, in hours after its first detection.
# Why a moment of an alert has no row: a brigade sees the alert as a part of an older event.
PART_OF = "a part of the event {} at the moment"
# The first detection of an alert: when CHISPA had it and when it was observed, in seconds,
# and its place. It names an alert with no id of the store.
First = tuple[int, int, float, float]


def moment_seconds() -> dict[str, float]:
    """Return the seconds from the first detection of an alert to each moment.

    The first moment is one pass gap after the first detection: the detections of the first
    pass are complete then.
    """
    return {"0": config.PASS_GAP.total_seconds(), "24": config.ALERT_SECOND_MOMENT_H * 3600}


def year_times(year: int) -> tuple[datetime, datetime]:
    """Return the span of time of the alerts of one year. The fusion makes the events of a year
    from the detections that became available in that year."""
    return datetime(year, 1, 1, tzinfo=UTC), datetime(year + 1, 1, 1, tzinfo=UTC)


def arrays(cursor: sqlite3.Cursor) -> dict[str, np.ndarray]:
    """Return the rows of a query with the columns of `SELECT` as one array for each field."""
    parts: dict[str, list] = {name: [] for name in TEXT + NUMBERS}
    while chunk := cursor.fetchmany(200_000):
        for name, column in zip(TEXT + NUMBERS, zip(*chunk, strict=True), strict=True):
            # A detection with no fire power has None. In an array of numbers it is NaN.
            parts[name].append(np.array(column, dtype=float if name == "frp_mw" else None))
    empty = {name: np.array([], dtype=str if name in TEXT else float) for name in parts}
    return {
        name: np.concatenate(chunks) if chunks else empty[name] for name, chunks in parts.items()
    }


def load_merges(
    store: sqlite3.Connection, since: datetime, until: datetime
) -> list[tuple[float, int, int]]:
    """Return (time in seconds, the id that stops, the id that continues) for each merge of a
    span of time."""
    return [tuple(row) for row in store.execute(MERGES, (to_text(since), to_text(until)))]


@dataclass(frozen=True)
class Span:
    """What the rows of the alerts of a span of time read from the store."""

    # Each detection in the region that CHISPA had in the span and in some days before it,
    # in one fixed sequence (`alert_detections.in_sequence`).
    detections: dict[str, np.ndarray]
    merges: list[tuple[float, int, int]]
    # The first detection of each unit: an alert that starts in the span and in the region.
    first: dict[int, First]
    # The alerts of the span that are not units: they have a detection in the region, and
    # their first detection is not in it.
    out: int
    counts: np.ndarray  # The fire activity of each day and each cell (`activity`).
    place: tuple


def read(store: sqlite3.Connection, rings: list, times: tuple[datetime, datetime]) -> Span:
    """Return what the rows of the alerts read for a span: from a time to before a second time.

    `rings` is the border of the region (`alert_layers.region_rings`). The detections start
    some days before the span: the marks and the fire activity of an alert read the days
    before its first detection (`config.py`), also when they are in the year before.
    """
    since, until = times
    days = max(config.ALERT_NEAR_EARLIER_DAYS, config.ALERT_ACTIVITY_DAYS + 1)
    before = since - timedelta(days=days)
    found = arrays(store.execute(f"{SELECT} {IN_SPAN}", (to_text(before), to_text(until))))
    found = alert_detections.in_sequence(found)
    inside = alert_layers.in_region(rings, found["lat"], found["lon"])
    first, out = _units(store, found, inside, since.timestamp())
    detections = {name: values[inside] for name, values in found.items()}
    counts, place = alert_detections.activity(detections)
    return Span(detections, load_merges(store, before, until), first, out, counts, place)


def _units(
    store: sqlite3.Connection, found: dict, inside: np.ndarray, since_s: float
) -> tuple[dict[int, First], int]:
    """Return the first detection of each unit of a span, and the number of its alerts that are
    not units. `found` has each detection from some days before the span."""
    position = alert_detections.first_of_each(found)
    new = {alert: at for alert, at in position.items() if found["available"][at] >= since_s}
    if not new:
        return {}, 0
    started = dict(store.execute(STARTS, (min(new), max(new))))
    # An alert with an older detection in the store did not start in the span.
    new = {alert: at for alert, at in new.items() if started[alert] == found["available"][at]}
    first = {
        alert: (int(found["available"][at]), int(found["observed"][at]))
        + (float(found["lat"][at]), float(found["lon"][at]))
        for alert, at in new.items()
        if inside[at]
    }
    with_some = set(np.unique(found["issued"][inside]).astype(int).tolist())
    return first, len((with_some & set(new)) - set(first))


def _own(issued: np.ndarray) -> dict[int, np.ndarray]:
    """Return the positions of the detections that joined each alert."""
    order = np.argsort(issued, kind="stable")
    ids, starts = np.unique(issued[order], return_index=True)
    ends = [*starts[1:], len(order)]
    return {int(i): order[s:e] for i, s, e in zip(ids, starts, ends, strict=True)}


def events_at(span: Span, asked: Iterable[tuple[int, str]]) -> Iterator[tuple]:
    """Give (alert, moment, the detections of its event at the moment) for each asked moment
    of a unit, in the sequence of the times.

    The detections are positions in the arrays of the span, in their sequence. An alert that
    is a part of an older event at the moment has the id of that event in their place: a
    brigade sees it as a part of the older event, thus it has no row.
    """
    seconds, own = moment_seconds(), _own(span.detections["issued"])
    available = span.detections["available"]
    requests = sorted(
        (span.first[alert][0] + seconds[moment], moment, alert) for alert, moment in asked
    )
    replay = Replay(span.merges)
    for time, moment, alert in requests:
        replay.advance(time)
        root = replay.root(alert)
        if root != alert:
            yield alert, moment, root
            continue
        members = np.concatenate([own[i] for i in replay.ids(alert) if i in own])
        yield alert, moment, np.sort(members[available[members] <= time])


def at_moments(detections: dict, merges: list, limits: dict[str, float]) -> Iterator[tuple]:
    """Give (moment, alert, its own detections, the detections of its event at the moment) for
    each alert of the arrays of a year, for the tables that do not read the pool.

    `limits` gives the seconds of each moment after the first detection of an alert.
    The two last values are positions in the detection arrays. The first of them has only
    the detections that joined this alert. An alert that is a part of an older event at the
    moment is not given.
    """
    if len(detections["issued"]) == 0:
        return
    own, available = _own(detections["issued"]), detections["available"]
    requests = sorted(
        (float(available[positions].min()) + limit, moment, alert)
        for alert, positions in own.items()
        for moment, limit in limits.items()
    )
    replay = Replay(merges)
    for time, moment, alert in requests:
        replay.advance(time)
        if replay.root(alert) != alert:
            continue
        members = np.concatenate([own[i] for i in replay.ids(alert) if i in own])
        yield moment, alert, own[alert], members[available[members] <= time]
