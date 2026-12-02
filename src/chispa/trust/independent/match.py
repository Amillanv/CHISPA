"""A second implementation of the match rule of `docs/method.md` 11.4: which detection matches which
fire.

It imports no CHISPA code. The rule: a detection matches a fire if a pixel of the fire is in the
square of the footprint of the detection plus the margin, and the fire burned near the time of the
detection. A fire with burn days: the day of the detection is from the first burn day minus the day
margin to the last burn day plus the day margin. A fire with no burn day: the detection is in the
map month or in the month before it. A detection matches only a fire of the map of the year of its
observation.

The method gives no convention for the square on the pixel grid. This module uses the reading that
the protocol freezes: the metres of one degree are 110 574 (latitude) and 111 320 times the cosine
of the latitude (longitude), as in the second fusion of Phase 3; the square has the pixel of the
detection and the whole number of pixels on each side that the metres need (rounded up). A grid is
(west, north, pixel size in degrees, width, height), with row 0 at the north edge. The day of a
detection is its day of the year in UTC, and its month the month in UTC.
"""

import numpy as np

M_PER_DEGREE_LAT, M_PER_DEGREE_LON = 110_574.0, 111_320.0


def pixels(lats: np.ndarray, lons: np.ndarray, grid: tuple) -> tuple[np.ndarray, np.ndarray]:
    """Return the row and the column of the pixel of each position."""
    west, north, pixel = grid[:3]
    return np.floor((north - lats) / pixel).astype(int), np.floor((lons - west) / pixel).astype(int)


def calendar(seconds: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return the year, the month and the day of the year (UTC) of each time in seconds."""
    times = np.asarray(seconds, dtype=np.int64).astype("datetime64[s]")
    days = times.astype("datetime64[D]")
    years = days.astype("datetime64[Y]")
    months = days.astype("datetime64[M]")
    year = years.astype(int) + 1970
    month = (months - years.astype("datetime64[M]")).astype(int) + 1
    return year, month, (days - years.astype("datetime64[D]")).astype(int) + 1


def matches(detections: dict, grid: tuple, numbers: np.ndarray, fires: dict, rules: dict) -> tuple:
    """Return (detection index, fire number) for each match. `detections` has lat, lon, footprint_m
    and observed (seconds); `fires` has, by fire number, first_day, last_day and month (0 for none),
    and the map year; `rules` has margin_m, day_margin and months_before."""
    rows, cols = pixels(detections["lat"], detections["lon"], grid)
    reach_m = detections["footprint_m"] + rules["margin_m"]
    half_rows = np.ceil(reach_m / (grid[2] * M_PER_DEGREE_LAT)).astype(int)
    cos = np.cos(np.radians(detections["lat"]))
    half_cols = np.ceil(reach_m / (grid[2] * M_PER_DEGREE_LON * cos)).astype(int)
    year, month, day = calendar(detections["observed"])
    found_detection, found_fire = [], []
    for at in np.flatnonzero(year == fires["year"]):
        top, left = max(rows[at] - half_rows[at], 0), max(cols[at] - half_cols[at], 0)
        window = numbers[top : rows[at] + half_rows[at] + 1, left : cols[at] + half_cols[at] + 1]
        near = np.unique(window[window > 0])
        near = near[_in_time(fires, near, month[at], day[at], rules)]
        found_detection += [at] * len(near)
        found_fire += near.tolist()
    return np.array(found_detection, dtype=int), np.array(found_fire, dtype=int)


def _in_time(fires: dict, near: np.ndarray, month: int, day: int, rules: dict) -> np.ndarray:
    first, last = fires["first_day"][near], fires["last_day"][near]
    by_day = (first - rules["day_margin"] <= day) & (day <= last + rules["day_margin"])
    before = fires["month"][near] - month
    by_month = (0 <= before) & (before <= rules["months_before"])
    return np.where(first > 0, by_day, by_month)


def first_times(pairs: tuple, chosen: np.ndarray, times: np.ndarray, fires: int) -> np.ndarray:
    """Return for each fire number (0 to `fires`) the first time of a chosen detection that
    matches it, or infinity."""
    keep = chosen[pairs[0]]
    found = np.full(fires + 1, np.inf)
    np.minimum.at(found, pairs[1][keep], times[pairs[0][keep]])
    return found


def isolated(pairs: tuple, counted: np.ndarray) -> np.ndarray:
    """Return True for each counted fire that shares no detection with a different counted fire."""
    keep = counted[pairs[1]]
    detection, fire = pairs[0][keep], pairs[1][keep]
    count = np.bincount(detection, minlength=1)
    shared = np.zeros(len(counted), dtype=bool)
    shared[fire[count[detection] > 1]] = True
    return counted & ~shared
