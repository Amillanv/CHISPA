"""The check of the result tables of the fusion against the mapped fires: findings 1 to 3 of method
7.6.

The tables `configurations`, `events` and `merge_gain` of a year (`chispa evaluate`) give the recall
of each configuration, the matched share of the events of each level, and the fires that the merge
finds with its delay. This module makes the same rows again from a copy of the store and its fire
grids, with the second match rule (`independent/match.py`), and compares each cell that the protocol
names with the published table. The section `results` of the protocol gives the years, the rules and
the columns. `docs/method.md` 11.47 gives the rules. It opens the store for a read only and writes
no file.
"""

import csv
from pathlib import Path

import numpy as np

from chispa.trust import store_fires
from chispa.trust.independent import fires as fire_reader
from chispa.trust.independent import match
from chispa.trust.model_check.model_case import result
from chispa.trust.raw_manifest import read_bytes
from chispa.trust.store_tables import connect

LEVELS = ("LOW", "MEDIUM", "HIGH")  # Method 10.3.
DETECTIONS = """
SELECT d.source, d.sensor_family, m.level, m.event_id,
       CAST(strftime('%s', d.observed_at) AS INTEGER),
       CAST(strftime('%s', d.available_at) AS INTEGER), d.lat, d.lon, d.footprint_m
FROM detections d JOIN memberships m ON m.detection_id = d.id
WHERE m.event_id >= ? AND m.event_id < ?
"""
FIELDS = (
    "source",
    "family",
    "level",
    "event",
    "observed",
    "available",
    "lat",
    "lon",
    "footprint_m",
)


def year_tables(store: Path, year: int, rules: dict) -> dict[str, list[dict]]:
    """Return the second rows of the three tables of one year."""
    connection = connect(store)
    grid = store_fires.grids()[0]
    found = connection.execute(DETECTIONS, (year * 10_000_000, (year + 1) * 10_000_000)).fetchall()
    columns = list(zip(*found, strict=True))
    detections = {name: np.array(column) for name, column in zip(FIELDS, columns, strict=True)}
    for name in ("observed", "available", "lat", "lon", "footprint_m"):
        detections[name] = detections[name].astype(float)
    rings = fire_reader.read_border(store.parent / "raw" / "border" / "pantanal.geojson")
    rows, cols = match.pixels(detections["lat"], detections["lon"], grid)
    lats, lons = fire_reader.centres(rows, cols, grid)
    inside = fire_reader.in_border(lats, lons, rings)
    detections = {name: values[inside] for name, values in detections.items()}
    fires = fires_of(connection, store.parent / "fires" / f"{year}.npz", year, rules)
    pairs = match.matches(detections, grid, fires["numbers"], fires, rules)
    fires["isolated"] = match.isolated(pairs, fires["counted"])
    final = dict(connection.execute("SELECT id, level FROM events"))
    return {
        "configurations": [
            _measure(name, chosen, (detections, pairs, fires, rules))
            for name, chosen in _chosen(detections).items()
        ],
        "events": _events(detections, pairs, final),
        "merge_gain": _gain(detections, pairs, fires, rules),
        "fire_events": _split(detections, pairs, fires, rules),
    }


def fires_of(connection: object, grid_file: Path, year: int, rules: dict) -> dict:
    """Return the fires of a year of a store by number (area, month, burn days, counted) and the
    fire grid of the year."""
    rows = connection.execute(
        "SELECT number, area_ha, month, first_burn_day, last_burn_day FROM fires"
        " WHERE year = ? ORDER BY number",
        (year,),
    ).fetchall()
    count = rows[-1][0] if rows else 0
    found = {name: np.zeros(count + 1) for name in ("area_ha", "month", "first_day", "last_day")}
    for number, area, month, first, last in rows:
        for name, value in zip(found, (area, month, first, last), strict=True):
            found[name][number] = value or 0
    found["counted"] = found["area_ha"] >= rules["min_fire_ha"]
    return found | {"year": year, "numbers": np.load(grid_file)["numbers"]}


def _chosen(detections: dict) -> dict[str, np.ndarray]:
    """The configurations of method 11.2: each source, each sensor family, and the merged rows of a
    level or higher (the level of the event immediately after the detection)."""
    found = {
        f"source {one}": detections["source"] == one for one in np.unique(detections["source"])
    }
    found |= {
        f"family {one}": detections["family"] == one for one in np.unique(detections["family"])
    }
    rank = np.select([detections["level"] == one for one in LEVELS], range(3), -1)
    found["merged, level LOW or higher"] = rank >= 0
    found["merged, level MEDIUM or higher"] = rank >= 1
    found["merged, level HIGH"] = rank >= 2
    return found


def share(part: float, total: float, decimals: int) -> float | None:
    """Return part divided by total at the decimals, or None if the total is zero."""
    return round(float(part) / float(total), decimals) if total else None


def percentile(values: np.ndarray, percent: int, decimals: int) -> float | None:
    """Return a percentile at the decimals, or None with no value. The method gives no rule
    for a percentile: this is the reading of the code, the linear rule of NumPy (method 11.47)."""
    return round(float(np.percentile(values, percent)), decimals) if len(values) else None


def _measure(name: str, chosen: np.ndarray, data: tuple) -> dict:
    """Return the row of one configuration. `data` has the detections, the matches, the fires
    and the rules."""
    detections, pairs, fires, rules = data
    count, counted, places = len(fires["area_ha"]) - 1, fires["counted"], rules["decimals"]
    matched = np.zeros(len(chosen), dtype=bool)
    matched[pairs[0]] = True
    found = np.isfinite(match.first_times(pairs, chosen, detections["observed"], count)) & counted
    timed = found & fires["isolated"]
    row = {"configuration": name, "detections": int(chosen.sum())}
    row |= {"unmatched_detections": int((chosen & ~matched).sum())}
    row["unmatched_share"] = share(row["unmatched_detections"], row["detections"], places["share"])
    row |= {"fires": int(counted.sum()), "fires_found": int(found.sum())}
    row["fire_recall"] = share(found.sum(), counted.sum(), places["share"])
    row["area_recall"] = share(
        fires["area_ha"][found].sum(), fires["area_ha"][counted].sum(), places["share"]
    )
    row["delay_fires"] = int(timed.sum())
    everything = np.ones(len(chosen), dtype=bool)
    for time in ("observed", "available"):
        first = match.first_times(pairs, everything, detections[time], count)[timed]
        delay = (match.first_times(pairs, chosen, detections[time], count)[timed] - first) / 3600
        row[f"delay_{time}_h_median"] = percentile(delay, 50, places["percentile"])
        row[f"delay_{time}_h_p90"] = percentile(delay, 90, places["percentile"])
    return row


def _events(detections: dict, pairs: tuple, final: dict) -> list[dict]:
    """Method 10.3 and finding 3: the events of each final level, and those with a match."""
    matched = set(np.unique(detections["event"][pairs[0]]).tolist())
    events = np.unique(detections["event"]).tolist()
    rows = []
    for level in (*LEVELS, "all"):
        chosen = [one for one in events if level == "all" or final[one] == level]
        hits = sum(one in matched for one in chosen)
        rows.append({"final_level": level, "events": len(chosen), "events_matched": hits})
        rows[-1]["matched_share"] = round(hits / len(chosen), 4) if chosen else None
    return rows


def _gain(detections: dict, pairs: tuple, fires: dict, rules: dict) -> list[dict]:
    """Finding 2: for each sensor family and size class, the fires that the merge finds and the
    family does not, and the isolated fires that the family finds later (by `available_at`)."""
    count, rows = len(fires["area_ha"]) - 1, []
    merged = match.first_times(
        pairs, np.ones(len(detections["family"]), bool), detections["available"], count
    )
    for family in np.unique(detections["family"]):
        alone = match.first_times(
            pairs, detections["family"] == family, detections["available"], count
        )
        for label, in_class in _classes(fires, rules):
            timed = in_class & np.isfinite(alone) & fires["isolated"]
            later = (alone[timed] - merged[timed]) / 3600
            row = {"sensor_family": str(family), "size_class_ha": label}
            row["fires_found_merged"] = int((in_class & np.isfinite(merged)).sum())
            row["fires_found_family"] = int((in_class & np.isfinite(alone)).sum())
            row["fires_gained"] = int((in_class & np.isfinite(merged) & ~np.isfinite(alone)).sum())
            row["delay_fires"], row["fires_later"] = int(timed.sum()), int((later > 0).sum())
            row["later_h_median"] = percentile(
                later[later > 0], 50, rules["decimals"]["percentile"]
            )
            rows.append(row)
    return rows


def _classes(fires: dict, rules: dict) -> list[tuple[str, np.ndarray]]:
    """The size classes of method 11.9 (a label and the fires of the class), and "all"."""
    limits, area = [*rules["size_classes_ha"], np.inf], fires["area_ha"]
    pairs = zip(limits[:-1], limits[1:], strict=True)
    classes = [(f"{low:g} to {high:g}", (area >= low) & (area < high)) for low, high in pairs]
    return [*classes, ("all", fires["counted"])]


def _split(detections: dict, pairs: tuple, fires: dict, rules: dict) -> list[dict]:
    """Finding 3: for each size class, the counted fires that a detection matches, and those whose
    matched detections are all in one event."""
    counted = fires["counted"][pairs[1]]
    links = np.unique(np.stack([detections["event"][pairs[0][counted]], pairs[1][counted]]), axis=1)
    events_of = np.bincount(links[1], minlength=len(fires["area_ha"]))
    rows = []
    for label, in_class in _classes(fires, rules):
        found = in_class & (events_of > 0)
        row = {
            "size_class_ha": label,
            "fires": int(in_class.sum()),
            "fires_found": int(found.sum()),
        }
        rows.append(row | {"fires_in_one_event": int((found & (events_of == 1)).sum())})
    return rows


def compare(second: dict[str, list[dict]], folder: Path, spec: dict) -> dict:
    """Compare each column of the protocol in each row of each table with the published table."""
    failures, cells = [], 0
    for table, rows in second.items():
        key, columns = spec["tables"][table]["key"], spec["tables"][table]["columns"]
        text = read_bytes(folder / f"{table}.csv").decode()
        published = {
            tuple(row[name] for name in key): row for row in csv.DictReader(text.splitlines())
        }
        mine = {tuple(str(row[name]) for name in key): row for row in rows}
        failures += [
            f"{table}: no published row {one}" for one in sorted(set(mine) - set(published))
        ]
        failures += [f"{table}: no second row {one}" for one in sorted(set(published) - set(mine))]
        for one in sorted(set(mine) & set(published)):
            for name in columns:
                cells += 1
                if not _same(mine[one][name], published[one][name]):
                    failures.append(
                        f"{table} {one} {name}: published {published[one][name]},"
                        f" second {mine[one][name]}"
                    )
    return result(failures, [f"{cells} cells compared"], "EXACT")


def _same(value: object, text: str) -> bool:
    if value is None:
        return text == ""
    try:
        return float(text) == float(value)
    except ValueError:
        return text == str(value)
