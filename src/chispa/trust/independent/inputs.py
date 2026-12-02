"""A second implementation of the inputs of a pool row with a time rule (T2), from the words of
`docs/method.md` (7.4 rule 3, 11.15, 11.22) and the rules of an approved protocol. It imports no
CHISPA code.

Each function reads plain arrays: the detections of the event of an alert at a moment (each
available at or before the moment), the detections near its first detection, the land cover
classes of its cells, the burned shares of the years of its maps around its place, or the days of
the weather of its cell. The caller applies the time rules of the section `inputs` of the protocol
when it chooses those arrays. The readings of the code that the method does not give (the km of a
degree, the sequence of the detections, the float32 sums of the weather) are in the protocol or in
the names of this module.
"""

import math
from collections import Counter
from datetime import UTC, datetime

import numpy as np

KM_OF_DEGREE = (110.574, 111.32)  # Latitude, and longitude at the equator: the code (11.14).
SEQUENCE = ("platform", "source", "lon", "lat", "observed", "available")  # The last is first.


class Groups:
    """The issued ids of each event at a moment: each merge with a time at or before the moment
    joins two groups. The moment can only go forward."""

    def __init__(self, merges: list[tuple[int, int, int]]) -> None:
        self.merges, self.done = sorted(merges), 0
        self.parent: dict[int, int] = {}
        self.members: dict[int, list[int]] = {}

    def advance(self, time: int) -> None:
        """Do each merge with a time at or before a time."""
        while self.done < len(self.merges) and self.merges[self.done][0] <= time:
            _, absorbed, into = self.merges[self.done]
            stops, continues = self.root(absorbed), self.root(into)
            if stops != continues:
                self.parent[stops] = continues
                joined = self.members.pop(stops, [stops])
                self.members[continues] = self.members.get(continues, [continues]) + joined
            self.done += 1

    def root(self, issued: int) -> int:
        """Return the id of the event that holds an issued id at the moment."""
        while issued in self.parent:
            issued = self.parent[issued]
        return issued

    def ids(self, issued: int) -> list[int]:
        """Return each issued id in the event of an id at the moment."""
        root = self.root(issued)
        return self.members.get(root, [root])


def in_sequence(found: dict) -> dict:
    """Return the detections in the sequence of the code: by available, observed, place, source
    and platform. An input that reads "the first" then gets the detection of the code."""
    order = np.lexsort(tuple(found[name] for name in SEQUENCE))
    return {name: values[order] for name, values in found.items()}


def event_inputs(found: dict, rules: dict) -> dict[str, float]:
    """Return the inputs of the detections of an event at a moment (in `in_sequence`)."""
    observed, lat, lon = found["observed"].astype(float), found["lat"], found["lon"]
    first = int(observed.argmin())
    hour = (observed / 3600 + lon / 15) % 24
    dusk, dawn = rules["night_hours"]
    night = (hour >= dusk) | (hour < dawn)
    day = datetime.fromtimestamp(int(observed[first]), UTC).timetuple().tm_yday
    power = found["frp_mw"][~np.isnan(found["frp_mw"])]
    abi = found["family"] == rules["scan_family"]
    scans = [observed[abi & part] // rules["scan_s"] for part in (abi, night)]
    north = (lat.max() - lat.min()) * KM_OF_DEGREE[0]
    east = (lon.max() - lon.min()) * KM_OF_DEGREE[1] * math.cos(math.radians(lat.mean()))
    families = set(found["family"].tolist())
    row = {"detections_log": math.log1p(len(observed)), "families": float(len(families))}
    row |= {"has_high": float(bool(found["high"].any())), "night": float(night[first])}
    row |= {"power_log": math.log1p(power.max()) if len(power) else 0.0}
    row |= {"no_power": float(not len(power)), "extent_km_log": math.log1p(max(north, east))}
    for name, angle in (
        ("season", 2 * math.pi * day / 365.25),
        ("hour", 2 * math.pi * hour[first] / 24),
    ):
        row |= {f"{name}_sin": math.sin(angle), f"{name}_cos": math.cos(angle)}
    row["abi_scans_log"], row["abi_night_scans_log"] = (math.log1p(len(set(s))) for s in scans)
    gap = rules["pass_gap_s"]
    row["polar_passes_log"] = math.log1p(passes(found["platform"][~abi], observed[~abi], gap))
    row["span_h_log"] = math.log1p((observed.max() - observed.min()) / 3600)
    return row | {f"has_{name}": float(name in families) for name in rules["families"]}


def passes(platform: np.ndarray, observed: np.ndarray, gap_s: float) -> int:
    """Return the number of passes: times of one platform are one pass if no gap between two of
    them in time sequence is larger than the gap."""
    found = 0
    for name in set(platform.tolist()):
        times = np.sort(observed[platform == name])
        found += 1 + int((np.diff(times) > gap_s).sum())
    return found


def near(found: dict, first: tuple[float, float, float], rules: dict) -> float:
    """Return the input `near_log`: the detections of the region that became available in the
    days before the day of the first detection, in its cell and the 8 cells around it.
    `first` has the time (available) and the place of the first detection."""
    time_s, lat, lon = first
    south, west, side = rules["south"], rules["west"], rules["cell_deg"]
    day = int(time_s // 86_400)
    days = (found["available"] // 86_400).astype(int)
    rows = ((found["lat"] - south) / side).astype(int) - int((lat - south) / side)
    cols = ((found["lon"] - west) / side).astype(int) - int((lon - west) / side)
    keep = (days >= day - rules["days"]) & (days < day) & (np.abs(rows) <= 1) & (np.abs(cols) <= 1)
    return math.log1p(int(keep.sum()))


def cover_inputs(classes: np.ndarray, groups: dict, covers: list[str]) -> dict[str, float]:
    """Return the inputs `on_<group>`: the group of the most cells of the event, with no class 0
    (no map). A class of no group is "other". Equal counts: the first name in alphabet order."""
    of_class = {cls: name for name, members in groups.items() for cls in members}
    counts = Counter(of_class.get(int(one), "other") for one in classes if one > 0)
    largest = max(counts.values(), default=0)
    group = min((name for name, count in counts.items() if count == largest), default=None)
    return {f"on_{name}": float(group == name) for name in covers}


def burned_inputs(window: np.ndarray, rules: dict) -> dict[str, float]:
    """Return the inputs of the ground that burned before. `window` has the burned share of each
    map year (the oldest first) in a square of cells with the place at its centre, and 0 off the
    grid."""
    centre = window.shape[1] // 2
    burned = window[:, centre, centre] >= rules["cell_share"]
    newest = np.flatnonzero(burned[::-1])
    years = newest[0] + 1 if len(newest) else len(window) + 1
    row = {"burned_years_log": math.log(years), "burned_times": float(burned.sum())}
    for count in rules["near_years"]:
        largest = window[-count:].max(axis=0).astype(float)
        row[f"burned_near_{count}y"] = min(max(float(largest.mean()), 0.0), 1.0)
    return row


def weather_inputs(series: dict[str, np.ndarray], today: int, rules: dict) -> dict[str, float]:
    """Return the weather inputs of a row: the days before the day `late days` before the day of
    the moment (`today`, a place in the series). The sums stay in the type of the series."""
    late, longest = today - rules["late_days"], max(rules["rain_days"])
    rain = series["rain_mm"]
    wet = np.flatnonzero(rain[late - longest : late] >= rules["rain_day_mm"])
    row = {
        f"rain_{n}d_log_late": float(np.log1p(rain[late - n : late].sum()))
        for n in rules["rain_days"]
    }
    row["no_rain_days_log_late"] = float(np.log1p(longest - 1 - wet[-1] if len(wet) else longest))
    before = slice(late - rules["days"], late)
    row["wind_before_kmh_late"] = float(series["wind_kmh"][before].mean())
    return row | {"vpd_before_kpa_late": float(series["vpd_kpa"][before].mean())}
