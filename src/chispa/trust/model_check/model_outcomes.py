"""The check T1: the outcomes of the pool rows again, with the second match rule (method 11.47).

For each year of the section `outcomes` of the protocol (a year with an annual map), it reads from
a copy of the store the detections of the events of the year in the region, the fires of the year
and the fire grid, and matches them with the second match rule (`independent/match.py`, the rules
of the section `results`). For each pool row of the year it then makes `matched`, `size_ha`,
`known` (method 11.21), the front outcome and `hours_<group>` of the groups of the protocol again
(method 11.42), and compares them with the pool. The front outcome is the pool column
`front_<hours>h` of the front hours of the protocol: the verifier takes them from the protocol, not
from `config.py`. The alert that saw a fire first has the match with the earliest available time,
and the smaller id for equal times. An outcome yes or no must be equal: the tolerance of the
protocol is for `size_ha` and the hours only. A pool column `hours_<group>` with no group and no
reason in the protocol is NOT CHECKED, with that reason. The start of each row does not come from
the pool: `first_available` comes again from the store (the first time when CHISPA had a detection
of the alert), and `at` is that time plus the offset of its moment. Both are compared exactly. It
reads files only.
"""

import math
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from chispa import config
from chispa.trust import store_fires
from chispa.trust.independent import fires as fire_reader
from chispa.trust.independent import match
from chispa.trust.independent.inputs import Groups
from chispa.trust.model_check import model_results, model_rows
from chispa.trust.model_check.model_case import not_checked, result
from chispa.trust.model_check.model_protocol import EXACT, NUMERICAL, ProtocolError
from chispa.trust.store_tables import connect

FIELDS = ("family", "source", "event", "issued", "observed", "available", "lat", "lon")
FIELDS += ("footprint_m",)
YEAR = """SELECT d.sensor_family, d.source, m.event_id, m.issued_id,
CAST(strftime('%s', d.observed_at) AS INTEGER), CAST(strftime('%s', d.available_at) AS INTEGER),
d.lat, d.lon, d.footprint_m FROM detections d JOIN memberships m ON m.detection_id = d.id
WHERE m.event_id >= ? AND m.event_id < ?"""
PIXELS = """SELECT m.issued_id, CAST(strftime('%s', d.available_at) AS INTEGER)
FROM detections d JOIN memberships m ON m.detection_id = d.id
WHERE d.sensor_family = ? AND d.source = ? AND d.observed_at >= ? AND d.observed_at < ?"""
MERGES = "SELECT CAST(strftime('%s', at) AS INTEGER), absorbed_id, into_id FROM merges"
STARTS = """SELECT m.issued_id, CAST(strftime('%s', MIN(d.available_at)) AS INTEGER)
FROM detections d JOIN memberships m ON m.detection_id = d.id
WHERE m.issued_id >= ? AND m.issued_id < ? GROUP BY m.issued_id"""
EXAMPLES = 3
YES_NO = ("matched", "known")  # 0 or 1, and the front: a tolerance would let a wrong value pass.
TIMES = ("first_available", "at")  # Seconds: equal, or the row has another start.
KEYS = ("year", "alert", "moment_h", *TIMES)  # The columns of the key and the start of a row.


def check(store: Path, pool_dir: Path, protocol: dict) -> dict:
    """Return the outcome of each year of the section `outcomes`, and the outcomes it cannot do."""
    spec, rules = protocol["outcomes"], protocol["results"]["rules"]
    pool, _ = model_rows.read_pool(pool_dir, spec["years"])
    needed = [*KEYS, *YES_NO, "size_ha", front_column(spec)]
    needed += [f"hours_{group}" for group in spec["groups"]]
    absent = [name for name in needed if name not in pool]
    if absent:
        raise ProtocolError(f"The pool has no column {', '.join(absent)} of the section outcomes.")
    db = connect(store)
    merges, zones = db.execute(MERGES).fetchall(), group_zones(store.parent / "raw", spec)
    found = {}
    for year in spec["years"]:
        rows = np.flatnonzero(pool["year"] == year)
        if not len(rows):  # Nothing to compare: the store and the grid of the year are not read.
            found[str(year)] = compare(pool, rows, {}, spec)
            continue
        times, offsets = row_times(db, year, pool, rows)
        reads = (merges, zones, spec, rules)
        second, count = year_outcomes(db, store, year, (pool | times, rows), reads)
        for name in TIMES:
            second = {at: one | {name: float(times[name][at])} for at, one in second.items()}
        found[str(year)] = compare(pool, rows, second, spec)
        found[str(year)]["notes"].append(
            f"{count} detections of the events of the year in the region"
        )
        found[str(year)]["notes"] += [
            f"moment {m:g}: at = first_available + {s:g} s" for m, s in offsets
        ]
    return found | excluded(spec, pool)


def row_times(db: object, year: int, pool: dict, rows: np.ndarray) -> tuple[dict, list]:
    """Return `first_available` and `at` of the rows of a year again: the first time when CHISPA had
    a detection of the alert (the store), plus the offset of the moment. The offset of a moment is
    the most common one of its rows in the year; the report gives it, and a row with another offset
    differs. A shift of each row of a moment is a limit of this check (method 11.47)."""
    span = (year * config.EVENT_IDS_OF_A_YEAR, (year + 1) * config.EVENT_IDS_OF_A_YEAR)
    starts = dict(db.execute(STARTS, span).fetchall())
    found = {name: np.array(pool[name], dtype=float) for name in TIMES}  # Its own arrays.
    offsets = []
    for moment in np.unique(pool["moment_h"][rows]).tolist():
        of_moment = rows[pool["moment_h"][rows] == moment]
        gaps, counts = np.unique(
            pool["at"][of_moment] - pool["first_available"][of_moment], return_counts=True
        )
        offsets.append((moment, float(gaps[np.argmax(counts)])))
        for at in of_moment.tolist():
            found["first_available"][at] = starts.get(int(pool["alert"][at]), math.nan)
            found["at"][at] = found["first_available"][at] + offsets[-1][1]
    return found, offsets


def front_column(spec: dict) -> str:
    """Return the pool column of the front outcome, from the front hours of the protocol."""
    return f"front_{spec['front_hours']:g}h"


def excluded(spec: dict, pool: dict) -> dict:
    """Return the entry `all`: the outcomes that are NOT CHECKED, with the reasons of the protocol,
    and each pool column `hours_<group>` with no group and no reason. With none, return no entry."""
    reasons = [f"not checked: {name}: {why}" for name, why in spec["not_checked"].items()]
    named = {*spec["not_checked"], *(f"hours_{group}" for group in spec["groups"])}
    unnamed = sorted(name for name in pool if name.startswith("hours_") and name not in named)
    reasons += [
        f"not checked: {name}: the protocol gives no group and no reason" for name in unnamed
    ]
    if not reasons:
        return {}
    return {"all": not_checked(reasons[0]) | {"notes": reasons}}


def group_zones(raw: Path, spec: dict) -> dict[str, np.ndarray]:
    """Return the zone of each group of the protocol on the layer grid: the cells of its kinds
    (a count of the minimum or more), and the cells that touch them, `zone_cells` times."""
    zones = {}
    for group, kinds in spec["groups"].items():
        cells = np.logical_or.reduce(
            [np.load(raw / path)[key] >= least for path, key, least in kinds]
        )
        for _ in range(spec["zone_cells"]):
            padded, (height, width) = np.pad(cells, 1), cells.shape
            shifts = [padded[r : r + height, c : c + width] for r in range(3) for c in range(3)]
            cells = np.logical_or.reduce(shifts)
        zones[group] = cells
    return zones


def year_detections(db: object, store: Path, year: int) -> dict[str, np.ndarray]:
    """Return the detections of the events of a year that are in the region."""
    span = (year * config.EVENT_IDS_OF_A_YEAR, (year + 1) * config.EVENT_IDS_OF_A_YEAR)
    # A year with no event gives no column: each field is then empty.
    columns = list(zip(*db.execute(YEAR, span).fetchall(), strict=True)) or [()] * len(FIELDS)
    found = {name: np.array(values) for name, values in zip(FIELDS, columns, strict=True)}
    for name in ("observed", "available", "lat", "lon", "footprint_m"):
        found[name] = found[name].astype(float)
    grid = store_fires.grids()[0]
    rings = fire_reader.read_border(store.parent / "raw" / "border" / "pantanal.geojson")
    rows, cols = match.pixels(found["lat"], found["lon"], grid)
    inside = fire_reader.in_border(*fire_reader.centres(rows, cols, grid), rings)
    return {name: values[inside] for name, values in found.items()}


def year_outcomes(db: object, store: Path, year: int, rows: tuple, reads: tuple) -> tuple:
    """Return the second outcomes of each pool row of a year, by its place in the pool, and the
    count of the detections of the events of the year in the region."""
    (pool, chosen), (merges, zones, spec, rules) = rows, reads
    detections = year_detections(db, store, year)
    fires = model_results.fires_of(db, store.parent / "fires" / f"{year}.npz", year, rules)
    pairs = match.matches(detections, store_fires.grids()[0], fires["numbers"], fires, rules)
    keep = fires["counted"][pairs[1]]
    position, fire = pairs[0][keep], pairs[1][keep]
    first = seen_first(position, fire, detections)
    found = own_outcomes(pool, chosen, (detections, position, fire, first), (merges, fires))
    fronts = front_outcomes(db, year, (pool, chosen), merges, spec)
    hours = arrivals(pool, chosen, (detections, position, fire, first), (zones, year, spec))
    second = {at: found[at] | fronts[at] | hours[at] for at in chosen.tolist()}
    return second, len(detections["issued"])


def seen_first(position: np.ndarray, fire: np.ndarray, detections: dict) -> dict[int, int]:
    """Return, for each counted fire, the alert of its match with the earliest available time
    (the smaller alert id for equal times)."""
    found: dict[int, tuple] = {}
    for at, number in zip(position.tolist(), fire.tolist(), strict=True):
        key = (detections["available"][at], int(detections["issued"][at]))
        found[number] = min(found.get(number, key), key)
    return {number: alert for number, (_, alert) in found.items()}


def own_outcomes(pool: dict, chosen: np.ndarray, matched: tuple, reads: tuple) -> dict:
    """Return `matched`, `size_ha` and `known` of each row: from the event of the alert at the
    end of the year, the fires that the alert saw first, and its fires at the moment."""
    (detections, position, fire, first), (merges, fires) = matched, reads
    events = set(detections["event"][position].tolist())
    of_position: dict[int, set] = {}
    for at, number in zip(position.tolist(), fire.tolist(), strict=True):
        of_position.setdefault(at, set()).add(number)
    largest: dict[int, float] = {}
    for number, alert in first.items():
        largest[alert] = max(largest.get(alert, 0.0), float(fires["area_ha"][number]))
    by_issued = _by_issued(detections["issued"])
    groups, found = Groups(merges), {}
    for at in sorted(chosen.tolist(), key=lambda one: pool["at"][one]):
        alert, moment = int(pool["alert"][at]), pool["at"][at]
        groups.advance(moment)
        own = np.concatenate([by_issued.get(one, np.array([], int)) for one in groups.ids(alert)])
        own = own[detections["available"][own] <= moment]
        if not len(own):
            found[at] = {"matched": math.nan, "size_ha": math.nan, "known": math.nan}
            continue
        seen = set().union(*(of_position.get(one, set()) for one in own.tolist()))
        found[at] = {"matched": float(int(detections["event"][own[0]]) in events)}
        found[at] |= {"size_ha": largest.get(alert, 0.0)}
        found[at] |= {"known": float(any(first[number] != alert for number in seen))}
    return found


def _by_issued(issued: np.ndarray) -> dict[int, np.ndarray]:
    if not len(issued):  # np.split of an empty array gives one empty part, not none.
        return {}
    order = np.argsort(issued, kind="stable")
    ids, starts = np.unique(issued[order], return_index=True)
    return dict(zip(ids.astype(int).tolist(), np.split(order, starts[1:]), strict=True))


def front_outcomes(db: object, year: int, rows: tuple, merges: list, spec: dict) -> dict:
    """Return the front outcome of each row: the event of the alert had a VIIRS pixel of the source
    of the protocol, available at the first detection plus the hours of the protocol. None (NaN):
    those hours end after the year."""
    (pool, chosen), delay = rows, spec["front_hours"] * 3600
    span = (f"{year}-01-01", f"{year + 1}-01-01")
    pixels = db.execute(PIXELS, (spec["viirs"], spec["front_source"], *span)).fetchall()
    times: dict[int, float] = {}
    for issued, available in pixels:
        times[issued] = min(times.get(issued, math.inf), available)
    end = datetime(year + 1, 1, 1, tzinfo=UTC).timestamp() - delay
    groups, found = Groups(merges), {}
    for at in sorted(chosen.tolist(), key=lambda one: pool["first_available"][one]):
        moment = pool["first_available"][at] + delay
        groups.advance(moment)
        some = any(times.get(one, math.inf) <= moment for one in groups.ids(int(pool["alert"][at])))
        found[at] = {
            front_column(spec): float(some) if pool["first_available"][at] <= end else math.nan
        }
    return found


def arrivals(pool: dict, chosen: np.ndarray, matched: tuple, reads: tuple) -> dict:
    """Return `hours_<group>` of each row: the hours from its moment to the first VIIRS pixel of a
    fire that its alert saw first, in the zone of the group. None (NaN): the longest hours end
    after the year."""
    (detections, position, fire, first), (zones, year, spec) = matched, reads
    viirs = detections["family"][position] == spec["viirs"]
    owner = np.array([first[number] for number in fire[viirs].tolist()], dtype=np.int64)
    at, (west, north, pixel, width, height) = position[viirs], _layer()
    rows = np.clip(np.floor((north - detections["lat"][at]) / pixel).astype(int), 0, height - 1)
    cols = np.clip(np.floor((detections["lon"][at] - west) / pixel).astype(int), 0, width - 1)
    last = datetime(year + 1, 1, 1, tzinfo=UTC).timestamp() - spec["longest_hours"] * 3600
    found = {one: {} for one in chosen.tolist()}
    for group, zone in zones.items():
        seen: dict[int, float] = {}
        inside = zone[rows, cols]
        for alert, time in zip(
            owner[inside].tolist(), detections["observed"][at][inside].tolist(), strict=True
        ):
            seen[alert] = min(seen.get(alert, math.inf), time)
        for one in chosen.tolist():
            hours = (seen.get(int(pool["alert"][one]), math.inf) - pool["at"][one]) / 3600
            found[one][f"hours_{group}"] = hours if pool["at"][one] <= last else math.nan
    return found


def _layer() -> tuple:
    west, north, pixel, width, height = store_fires.grids()[0]
    size = config.LAYER_CELLS
    return west, north, pixel * size, -(-width // size), -(-height // size)


def compare(pool: dict, rows: np.ndarray, second: dict, spec: dict) -> dict:
    """Return the outcome of one year: each second outcome of each row against the pool. Two
    values with no number (None) agree. An outcome yes or no agrees only if it is equal. A year
    with no value to compare is NOT CHECKED."""
    wrong, largest, compared = {}, 0.0, 0
    for at in rows.tolist():
        for name, value in second[at].items():
            own, compared = float(pool[name][at]), compared + 1
            if own == value or (math.isnan(own) and math.isnan(value)):
                continue
            exact = name in YES_NO or name in TIMES or name == front_column(spec)
            if not exact and abs(own - value) <= spec["tolerance"]:
                largest = max(largest, abs(own - value))
                continue
            text = (
                f"row {int(pool['alert'][at])}/{pool['moment_h'][at]:g}: pool {own}, second {value}"
            )
            wrong.setdefault(name, []).append(text)
    if not compared:
        return not_checked(f"not checked: {len(rows)} pool rows of the year, no value compared")
    failures = [
        f"{name}: {len(found)} rows differ: {'; '.join(found[:EXAMPLES])}"
        for name, found in sorted(wrong.items())
    ]
    notes = [f"{len(rows)} rows: {compared} values compared"]
    notes.append(f"the largest difference of a value that agrees: {largest}")
    return result(failures, notes, EXACT if largest == 0 else NUMERICAL)
