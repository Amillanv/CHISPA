"""What the detections of an alert say at a moment, and the fire activity near it.

`alert_inputs.py` makes the inputs of an alert. This module reads the detections: the sensors
and the hours of an alert, its newest advance, its marks, and the detections near it in the
days before. The validation reads all alerts of a year as arrays, and the live answer reads
one alert from the store: the two give the same detections to the same functions.
It imports no model. `docs/method.md` sections 11.15 and 11.22 give the rules.
"""

import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime

import numpy as np
from scipy.spatial import cKDTree

from chispa import config, fronts, growth
from chispa.store import to_text

# The fields of a detection that the inputs read. `found` has one array for each of them:
# the detections of the event of an alert at a moment.
FIELDS = ("lat", "lon", "frp_mw", "family", "platform", "source", "high", "observed")
FIELDS += ("available", "issued")
NEAR = """
SELECT lat, lon FROM detections
WHERE available_at >= ? AND available_at < ? AND lat >= ? AND lat < ? AND lon >= ? AND lon < ?
"""
DAY_S = 86_400
Biome = Callable[[np.ndarray, np.ndarray], np.ndarray]  # True for each position in the biome.
HOURS = ("hour_sin", "hour_cos", "abi_scans_log", "abi_night_scans_log", "polar_passes_log")
FIRST_HOURS = (*HOURS, "span_h_log")


def of_alert(detections: dict, positions: np.ndarray) -> dict:
    """Return the detections at some positions of the arrays of a year, as `found`."""
    return {name: detections[name][positions] for name in FIELDS}


def seen(found: dict, near: int) -> dict:
    """Return what the detections of an alert say, for the inputs of `confidence.inputs`.

    The day and the hour are those of the first observation. `near` is the fire activity near
    the alert in the days before (`near_before` or `near_count`).
    """
    first = int(found["observed"].argmin())
    return {
        "families": set(found["family"].tolist()),
        "has_high": bool(found["high"].any()),
        "day": datetime.fromtimestamp(int(found["observed"][first]), UTC).timetuple().tm_yday,
        "local_hour": (found["observed"][first] / 3600 + found["lon"][first] / 15) % 24,
        "near": near,
    }


def newest_advance(found: dict) -> float | None:
    """Return the advance of the newest VIIRS step of an alert, or None for no measured advance."""
    viirs = found["family"] == growth.SENSOR_FAMILY
    if viirs.sum() < 2:
        return None
    observed = found["observed"][viirs].astype(float)
    numbers = growth.passes(found["platform"][viirs], observed)
    steps = growth.steps(found["lat"][viirs], found["lon"][viirs], numbers, observed)
    return steps[-1]["advance_m"] if steps and steps[-1]["new_pixels"] else None


def first_hours_inputs(detections: dict, positions: np.ndarray) -> dict[str, float]:
    """Return how long, and at which hours, the sensors saw an alert up to the moment.

    The hour is the solar hour at the place. The GOES scans are counted by their start time:
    they say for how many periods of 10 minutes GOES saw the fire. Thus a period with a row
    from two sources, or from two GOES platforms, counts one time. Night is that of the input
    `night` of the confidence (`config.NIGHT_HOURS`).
    """
    observed = detections["observed"][positions].astype(float)
    hour = (observed / 3600 + detections["lon"][positions] / 15) % 24
    abi = detections["family"][positions] == "abi"
    dusk, dawn = config.NIGHT_HOURS
    night = (hour >= dusk) | (hour < dawn)
    scan_s = config.GOES_SCAN.total_seconds()
    platform, passes = detections["platform"][positions][~abi], 0
    if len(platform):
        passes = int(growth.passes(platform, observed[~abi]).max()) + 1
    angle = 2 * np.pi * hour[observed.argmin()] / 24
    return {
        "hour_sin": float(np.sin(angle)),
        "hour_cos": float(np.cos(angle)),
        "abi_scans_log": float(np.log1p(len(np.unique(observed[abi] // scan_s)))),
        "abi_night_scans_log": float(np.log1p(len(np.unique(observed[abi & night] // scan_s)))),
        "polar_passes_log": float(np.log1p(passes)),
        "span_h_log": float(np.log1p((observed.max() - observed.min()) / 3600)),
    }


def only_inpe_goes(detections: dict, positions: np.ndarray) -> bool:
    """Return True if each detection of an alert at the moment is a GOES row of INPE."""
    family, source = detections["family"][positions], detections["source"][positions]
    return bool(((family == "abi") & (source == "inpe")).all())


def distance_m(own: tuple, other: tuple) -> np.ndarray:
    """Return the distance from each other position to the nearest position of an alert.

    Each value has the latitudes and the longitudes of a group of detections.
    """
    return cKDTree(fronts.metres(*own)).query(fronts.metres(*other))[0]


def near_before(store: sqlite3.Connection, found: dict, alert: int, inside: Biome) -> int:
    """Return the fire activity near one alert, from the store: the detections in the biome
    near its first detection, in the days before the day of that detection.

    It is the count of `near_count`, for the path that reads one alert. The days count by the
    time when a detection became available. The cells are the cell of the first detection and
    the 8 cells around it (`config.py`).
    """
    own = np.nonzero(found["issued"] == alert)[0]
    first = own[0] if len(own) else 0
    west, south, _, _ = config.PANTANAL_BOX
    side = config.CONFIDENCE_NEAR_CELL_DEG
    day = int(found["available"][first] // DAY_S)
    row, col = int((found["lat"][first] - south) / side), int((found["lon"][first] - west) / side)
    times = [_text((day - config.CONFIDENCE_NEAR_DAYS) * DAY_S), _text(day * DAY_S)]
    box = (
        south + (row - 1) * side,
        south + (row + 2) * side,
        west + (col - 1) * side,
        west + (col + 2) * side,
    )
    places = np.array(store.execute(NEAR, (*times, *box)).fetchall()).reshape(-1, 2)
    return int(inside(places[:, 0], places[:, 1]).sum())


def _text(seconds: float) -> str:
    return to_text(datetime.fromtimestamp(int(seconds), UTC))


def activity(detections: dict) -> tuple[np.ndarray, tuple]:
    """Return the number of detections in each day and each cell, and how to find a cell.

    It is for the path that reads all alerts of a year: `near_count` reads it. The count is by
    the day when a detection became available. Thus the count of the days before a day uses
    only data that existed on that day.
    """
    west, south, east, north = config.PANTANAL_BOX
    side = config.CONFIDENCE_NEAR_CELL_DEG
    days = (detections["available"] // DAY_S).astype(int)
    rows = ((detections["lat"] - south) / side).astype(int) + 1  # One free cell at each edge.
    cols = ((detections["lon"] - west) / side).astype(int) + 1
    shape = (
        days.max() - days.min() + 1,
        int((north - south) / side) + 3,
        int((east - west) / side) + 3,
    )
    counts = np.zeros(shape, dtype=np.int32)
    np.add.at(counts, (days - days.min(), rows, cols), 1)
    return counts, (int(days.min()), south, west, side)


def near_count(counts: np.ndarray, place: tuple, time_s: float, lat: float, lon: float) -> int:
    """Return the detections of the days before a time, in the cell of a position and around it."""
    first_day, south, west, side = place
    day = int(time_s // DAY_S) - first_day
    row, col = int((lat - south) / side) + 1, int((lon - west) / side) + 1
    before = counts[
        max(day - config.CONFIDENCE_NEAR_DAYS, 0) : day, row - 1 : row + 2, col - 1 : col + 2
    ]
    return int(before.sum())


def first_of_each(detections: dict) -> dict[int, int]:
    """Return, for each alert, the position of its first detection in the arrays of a year.

    Of the detections with the first time when CHISPA had them, it is the first in the sequence
    of the observation time, the latitude and the longitude: the rule of
    `risk_files.first_detection`, for all alerts of a year. No id of the store is in this rule.
    """
    names = ("lon", "lat", "observed", "available", "issued")  # The last name sorts first.
    order = np.lexsort(tuple(detections[name] for name in names))
    alerts, starts = np.unique(detections["issued"][order], return_index=True)
    return dict(zip(alerts.astype(int).tolist(), order[starts].tolist(), strict=True))


def in_sequence(found: dict) -> dict:
    """Return the detections of an alert in one fixed sequence: by the time when CHISPA had
    them, then the observation time, the place, the source and the platform.

    Two detections can have one time. An input that reads "the first" then gets the same
    detection from each path, whatever the sequence of the rows in the store.
    """
    names = ("platform", "source", "lon", "lat", "observed", "available")
    order = np.lexsort(tuple(found[name] for name in names))
    return {name: values[order] for name, values in found.items()}


def activity_of(store: sqlite3.Connection, times: tuple[float, float], inside: Biome) -> tuple:
    """Return the answer of `activity` for each detection of the store in the region that
    became available from one time to before a second time, in seconds.

    The arrays of a year have only the events of that year. An alert of the first days of
    January needs the detections of December: they are in the store.
    """
    span = tuple(_text(time) for time in times)
    query = "SELECT lat, lon, CAST(strftime('%s', available_at) AS INTEGER) FROM detections"
    rows = store.execute(f"{query} WHERE available_at >= ? AND available_at < ?", span)
    lat, lon, available = (np.array(column) for column in zip(*rows.fetchall(), strict=True))
    keep = inside(lat, lon)
    return activity({"lat": lat[keep], "lon": lon[keep], "available": available[keep]})
