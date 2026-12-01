"""The check of the events of a store: a second fusion of its detections, compared by content with
its memberships, events, alerts and merges.

`independent/events.py` replays the detections of one unit: the detections available in one year,
as `chispa fuse --year` takes them, or all years in one replay (a measure of the limit of a year).
A variant is a reading of the three rules with two readings and a sequence of equal times
(`VARIANTS`). The comparison names an event by its members, never by its id: the second fusion
gives no id. Each difference goes to a tally with its natural key. The effect of a variant is the
count of detections in another event, of events, of other levels and of other first alert times.
`docs/contributing.md` 14.6 gives the procedure. It opens the store for a read only.
"""

from collections import Counter
from pathlib import Path

import numpy as np

from chispa import config
from chispa.trust import fusion_replay
from chispa.trust.fusion_replay import bounds, seconds
from chispa.trust.independent import events
from chispa.trust.store_tables import connect
from chispa.trust.store_tally import Tally, same_groups

ORDERS = {"id": "d.id", "reverse": "d.id DESC"}
ORDERS["key"] = "d.source, d.platform, d.observed_at, d.lat, d.lon"
SELECT = (
    "SELECT d.id, d.sensor_family, d.platform, d.source, d.observed_at, d.available_at, d.lat,"
    " d.lon, d.footprint_m, d.source_confidence = 'high', m.event_id, m.issued_id, m.level"
    " FROM detections d LEFT JOIN memberships m ON m.detection_id = d.id"
    " WHERE d.available_at >= ? AND d.available_at < ? ORDER BY d.available_at, {order}"
)
EVENTS = "SELECT id, families, passes, level FROM events WHERE id BETWEEN ? AND ?"
ALERTS = "SELECT event_id, at, level, families, passes FROM alerts WHERE event_id BETWEEN ? AND ?"
MERGES = "SELECT at, absorbed_id, into_id FROM merges WHERE at >= ? AND at < ?"
CODE, WRITTEN = events.CODE, events.WRITTEN
# Each variant: (the reading, the sequence of detections with equal times). Frozen with the policy.
VARIANTS = {
    "current": (CODE, "id"),
    "written": (WRITTEN, "id"),
    "ties_reverse": (CODE, "reverse"),
    "ties_key": (CODE, "key"),
    "cell_last": (CODE | {"cell_time": "last"}, "id"),
    "pass_chain": (CODE | {"passes": "chain"}, "id"),
    "pass_platform": (CODE | {"pass_key": "platform"}, "id"),
    "pass_source": (CODE | {"pass_key": "source"}, "id"),
    "goes_one": (CODE | {"alias": {"GOES19": "GOES16"}}, "id"),
    "one_fusion": (CODE, "id"),
}
NO_EVENT = -1


def rules() -> dict:
    """Return the values of the fusion rules for the second fusion, from `config.py`."""
    return {
        "cell_deg": config.FUSION_CELL_DEG,
        "margin_m": config.FUSION_MARGIN_M,
        "window_s": int(config.FUSION_WINDOW.total_seconds()),
        "pass_gap_s": int(config.PASS_GAP.total_seconds()),
        "scan_s": int(config.GOES_SCAN.total_seconds()),
        "m_per_deg": (110_574, 111_320),
    }


def run(task: dict) -> dict:
    """Replay one unit with one variant, and compare it with the store. A task names the store,
    the years, the variant, the sample times (only `current`) and the detections to follow."""
    store = connect(Path(task["store"]))
    reading, order = VARIANTS[task["variant"]]
    unit = load(store, task["years"], order)
    fusion = events.Fusion(rules(), reading)
    for index, detection in enumerate(unit["detections"]):
        fusion.add(index, detection)
    found = fusion.result()
    report = compare(unit, found, tables(store, task["years"]))
    report["counts of the second fusion"] = found["counts"]
    if task["variant"] == "current":
        store_side = (unit["issued"], unit["merges"], unit["levels"])
        mine = (found["issued"], found["merges"], found["levels"])
        report["replay"] = fusion_replay.check(unit["available"], (store_side, mine), task["times"])
        report["followed"] = followed(unit, found, task["follow"])
    if task["variant"] == "one_fusion":
        report["events in two years"] = two_years(unit, found)
    return {"years": task["years"], "variant": task["variant"]} | report


def load(store, years: list[int], order: str) -> dict:
    """Return the detections of a unit in the sequence of the replay, with their memberships."""
    unit: dict[str, list] = {name: [] for name in ("ids", "detections", "keys", "available")}
    unit |= {"event": [], "issued": [], "levels": []}
    names: dict[str, str] = {}  # One text object for each name: less memory for a large unit.
    for row in store.execute(SELECT.format(order=ORDERS[order]), bounds(years)):
        number, family, platform, source, observed, available, lat, lon, footprint, high = row[:10]
        event, issued, level = row[10:]
        family, platform, source = (names.setdefault(n, n) for n in (family, platform, source))
        when = seconds(available)
        detection = (family, platform, source, seconds(observed), when, lat, lon, footprint, high)
        unit["ids"].append(number)
        unit["detections"].append(detection)
        unit["keys"].append((source, platform, observed, lat, lon))
        unit["available"].append(when)
        unit["event"].append(NO_EVENT if event is None else event)
        unit["issued"].append(NO_EVENT if issued is None else issued)
        unit["levels"].append(events.LEVELS.index(level) if level in events.LEVELS else NO_EVENT)
    merges = store.execute(MERGES, bounds(years)).fetchall()
    unit["merges"] = sorted((seconds(at), absorbed, into) for at, absorbed, into in merges)
    return unit


def tables(store, years: list[int]) -> dict:
    """Return the events, the alerts and the merges of the store for the years of a unit."""
    ids = (min(years) * config.EVENT_IDS_OF_A_YEAR, (max(years) + 1) * config.EVENT_IDS_OF_A_YEAR)
    ids = (ids[0], ids[1] - 1)
    found = {
        "events": {
            number: (families, passes, events.LEVELS.index(level))
            for number, families, passes, level in store.execute(EVENTS, ids)
        },
        "alerts": [
            (event, seconds(at), events.LEVELS.index(level), families, passes)
            for event, at, level, families, passes in store.execute(ALERTS, ids)
        ],
    }
    merges = store.execute(MERGES, bounds(years)).fetchall()
    return found | {"merges": [(seconds(at), one, two) for at, one, two in merges]}


def compare(unit: dict, found: dict, store: dict) -> dict:
    """Compare the second fusion with the store, and return the tally and the effect."""
    tally = Tally()
    same, event_of = _groups(tally, "event", unit, unit["event"], found["final"])
    _, issued_of = _groups(tally, "joined event", unit, unit["issued"], found["issued"])
    levels = np.asarray(unit["levels"]) != np.asarray(found["levels"], dtype=np.int64)
    for index in np.flatnonzero(levels).tolist():
        item = {"key": unit["keys"][index], "store": unit["levels"][index]}
        tally.add("the level after a detection", item | {"second": found["levels"][index]})
    _multiset(tally, "merge", store["merges"], _named(found["merges"], (1, 2), issued_of))
    _multiset(tally, "alert", store["alerts"], _named(found["rises"], (0,), event_of, 5))
    changed = _events(tally, store["events"], found["events"], event_of)
    count = len(unit["ids"])
    report = tally.result((count, count))
    report["effect"] = (
        {
            "detections": count,
            "detections in an event with other members": int(np.count_nonzero(~same)),
            "events in the store": len(store["events"]),
            "events of the second fusion": len(found["events"]),
            "events with the same members": len(event_of),
            "detections with another level after them": int(np.count_nonzero(levels)),
        }
        | changed
        | _first_alerts(store["alerts"], found["rises"], event_of)
    )
    return report


def _groups(tally: Tally, name: str, unit: dict, store: list, mine: list) -> tuple:
    """Tally each detection whose group has other members, and return the mask of the detections
    with the same group and the store id of each group of the second fusion with the same
    members."""
    store_ids, labels = np.asarray(store, np.int64), np.asarray(mine, np.int64)
    same = same_groups(store_ids, labels) & (store_ids != NO_EVENT)
    for index in np.flatnonzero(~same).tolist():
        tally.add(f"{name}: other members", {"key": unit["keys"][index], "store": store[index]})
    return same, dict(zip(labels[same].tolist(), store_ids[same].tolist(), strict=True))


def _named(rows: list[tuple], places: tuple, names: dict, width: int | None = None) -> list:
    """Put the store id in place of each event label of the second fusion: a label with no event
    of the same members keeps its label as text."""
    named = []
    for row in rows:
        row = list(row[:width])
        for place in places:
            row[place] = names.get(row[place], f"second fusion {row[place]}")
        named.append(tuple(row))
    return named


def _multiset(tally: Tally, name: str, store: list, mine: list) -> None:
    counts = (Counter(store), Counter(mine))
    for side, text in ((0, "only in the store"), (1, "only in the second fusion")):
        for row, number in sorted((counts[side] - counts[1 - side]).items(), key=str):
            for _ in range(number):
                tally.add(f"{name}: {text}", list(row))


def _events(tally: Tally, store: dict, mine: dict, event_of: dict) -> dict:
    """Compare the families, the passes and the level of each event with the same members. Each
    event row of the store must also have an event of the second fusion with its members: a row
    with no member, or with other members, is a difference."""
    changed = Counter()
    for label, values in mine.items():
        have = store.get(event_of.get(label), (None, None, None))
        if label in event_of and have != values:
            names = ("families", "passes", "level")
            fields = [name for name, a, b in zip(names, have, values, strict=True) if a != b]
            changed["events with the same members and another " + ", ".join(fields)] += 1
            tally.add("event: " + ", ".join(fields), [event_of[label], list(have), list(values)])
    alone = sorted(set(store) - set(event_of.values()))
    for number in alone:
        tally.add("event: no event of the second fusion has its members", [number, *store[number]])
    return dict(changed) | {"events of the store with no event of the same members": len(alone)}


def _first_alerts(store: list, rises: list, event_of: dict) -> dict:
    """Count the events with the same members and another time of their first alert of a level."""
    have, mine = {}, {}
    for event, at, level, *_ in store:
        have.setdefault(event, {})[level] = at
    for label, at, level, *_ in rises:
        if label in event_of:
            mine.setdefault(event_of[label], {})[level] = at
    other = [event for event in mine if have.get(event) != mine[event]]
    return {"events with the same members and another first alert time": len(other)}


def followed(unit: dict, found: dict, follow: dict) -> dict:
    """Return what each followed detection did at its own time, as the alert was issued: it started
    an event, or it raised the level of the existing event that it joined. A later merge does not
    remove a rise: the event at the end can have had the level before."""
    index_of = {number: index for index, number in enumerate(unit["ids"])}
    started = set(found["creators"])
    raised = {row[5]: row[2] for row in found["changes"] if row[5] not in started}
    report = {}
    for name, numbers in sorted(follow.items()):
        chosen = [index_of[number] for number in numbers if number in index_of]
        rows = [
            {"key": unit["keys"][index], "started an event": index in started}
            | {"raised its event to": events.LEVELS[raised[index]] if index in raised else None}
            for index in chosen
        ]
        report[name] = {
            "detections": len(rows),
            "started an event": sum(row["started an event"] for row in rows),
            "raised the level of an existing event": sum(
                row["raised its event to"] is not None for row in rows
            ),
            "examples": rows[:20],
        }
    return report


def two_years(unit: dict, found: dict) -> dict:
    """Count the events of one replay of all years that hold detections of two years."""
    times = np.asarray(unit["available"], np.int64).astype("datetime64[s]")
    years = times.astype("datetime64[Y]").astype(np.int64)  # Years after 1970, in UTC.
    labels = np.asarray(found["final"], np.int64)
    pairs = np.unique(np.stack([labels, years]), axis=1)
    labels_in_two = np.unique(pairs[0][np.r_[False, pairs[0][1:] == pairs[0][:-1]]])
    inside = np.isin(labels, labels_in_two)
    return {"events": int(len(labels_in_two)), "detections": int(np.count_nonzero(inside))}
