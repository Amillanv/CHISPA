"""The checks of time in the fusion check: the live rows to follow, the times of the GOES view, and
the detections with a year of observation different from the year of availability.

A live row has three times (`docs/sources.md` 8.10): the recorded first view of the poller, the
time of availability that CHISPA uses (the first view, or an estimate after a late read), and the
time that a correct record gives after the event: the rule with the publication time of NOAA. The
GOES view (`fusion/view.py`) uses a live mask scan from its time of availability. A file of
2026-11-20 to 11-24 has no NOAA time for its scans: the view uses the scan start plus 10 minutes.
This module counts the scans where the two times differ, and the scans with no mask: the view has
no look at them, which is not a look with no fire. It reads files and the store only.
"""

import csv
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

from chispa import config
from chispa.trust import store_sources
from chispa.trust.independent import rows, times
from chispa.trust.store_tables import DETECTION_KEY

LIVE = (("live_firms", "live/firms/*/*.csv"), ("live_goes", "live/goes/*.csv"))
LIVE += (("live_inpe", "live/inpe/*.csv"),)
FIND = "SELECT id, available_at FROM detections WHERE "
FIND += " AND ".join(f"{column} = ?" for column in DETECTION_KEY)
ESTIMATED = "SELECT id FROM detections WHERE available_estimated = 1 AND available_at >= ?"
TWO_YEARS = (
    "SELECT substr(observed_at, 1, 4), substr(available_at, 1, 4), COUNT(*) FROM detections"
    " WHERE substr(observed_at, 1, 4) != substr(available_at, 1, 4) GROUP BY 1, 2"
)
SCAN = timedelta(minutes=10)
EARLY = "a time before the publication"


def followed(store, raw: Path) -> dict:
    """Return the store ids of the live rows with a time before their publication, of the live
    rows with an estimate, and of the other rows with an estimate from the live start."""
    values, passes = store_sources.rules(), times.Passes(raw / "live" / "polls")
    early, estimated = [], []
    for family, pattern in LIVE:
        for path in sorted(raw.glob(pattern)):
            for row in rows.iter_rows(path):
                found = store_sources.read_row(row, path, family, values, passes)
                detection = found.get("detection")
                if found["outcome"] != rows.KEPT or detection is None:
                    continue
                key = tuple(detection[column] for column in DETECTION_KEY)
                held = store.execute(FIND, key).fetchone()
                if held is None:
                    continue  # The check of the store (`store-check --raw`) reports it.
                published = detection.get("published_at")
                if published and held[1] < times.text(datetime.fromisoformat(published)):
                    early.append((held[0], held[1]))
                if detection["available_estimated"]:
                    estimated.append(held[0])
    start = times.text(config.LIVE_START)
    later = {number for (number,) in store.execute(ESTIMATED, (start,))} - set(estimated)
    return {
        "ids": {
            EARLY: sorted(number for number, _ in early),
            "a live row with an estimate": sorted(estimated),
            "an archive row with an estimate, from the live start": sorted(later),
        },
        "times before the publication": sorted({_seconds(at) for _, at in early}),
    }


def two_years(store) -> dict:
    """Count the detections that became available in the year after their observation."""
    return {f"{seen} to {had}": count for seen, had, count in store.execute(TWO_YEARS)}


def goes_view(raw: Path) -> dict:
    """Compare the time of availability of each live mask scan that the GOES view uses with the
    time that the NOAA publication of the mask log gives."""
    folder = raw / "live" / "goes_mask"
    logged, scans, values = _mask_log(folder), _masks(folder), store_sources.rules()
    shifts, early = [], {"recorded first view": [], "time that the view uses": []}
    for scan, saved in sorted(scans.items()):
        if scan not in logged or saved[0]["seen"] is None:
            continue
        uses = _uses(scan, saved[0], values)
        right = times.published_file(saved[0]["seen"], logged[scan], values)[0]
        shifts.append(_seconds(right) - _seconds(uses))
        for name, time in (
            ("recorded first view", saved[0]["seen"]),
            ("time that the view uses", uses),
        ):
            if (before := _seconds(logged[scan]) - _seconds(time)) > 0:
                early[name].append(before)
    earlier = [shift for shift in shifts if shift > 0]  # The view has the scan before the rule.
    later = [-shift for shift in shifts if shift < 0]
    return {
        "scans with a live mask": len(scans),
        "scans with two masks": sum(len(saved) > 1 for saved in scans.values()),
        "scans with a live mask and no row of the mask log": len(set(scans) - set(logged)),
        "logged scans with no live mask": _no_look(raw, set(logged) - set(scans)),
        "scans of no record between the first and the last scan of the log": _absent(logged, scans),
        "scans compared with the NOAA time": len(shifts),
        "scans available earlier than with the NOAA time (seconds)": _spread(earlier),
        "scans available later than with the NOAA time (seconds)": _spread(later),
        "scans available before the NOAA publication (seconds before)": {
            name: _spread(found) | {"by 1 second": found.count(1)} for name, found in early.items()
        },
    }


def _mask_log(folder: Path) -> dict[str, str]:
    """Return the NOAA publication time of each scan of the mask log (the first row of a scan)."""
    found: dict[str, str] = {}
    for path in sorted(folder.glob("*.csv")):
        with path.open(newline="", encoding="utf-8") as file:
            for row in csv.DictReader(file):
                found.setdefault(_text(row["observed_at"]), _text(row["published_at"]))
    return found


def _masks(folder: Path) -> dict[str, list[dict]]:
    """Return the first view and the publication time (None if absent) of each saved live scan."""
    scans: dict[str, list[dict]] = {}
    for path in sorted(folder.glob("*/*.npz")):
        if ".part" in path.name:
            continue  # A write in progress: the view does not read it.
        with np.load(path, allow_pickle=False) as data:
            count = len(data["times"])
            columns = {
                name: [_text(str(v)) for v in data[name].tolist()]
                if name in data.files
                else [None] * count
                for name in ("times", "seen", "published")
            }
        for number, scan in enumerate(columns["times"]):
            scans.setdefault(scan, []).append({name: v[number] for name, v in columns.items()})
    return scans


def _text(value: str) -> str:
    return times.text(datetime.fromisoformat(value))


def _uses(scan: str, saved: dict, values: dict) -> str:
    """The time that the GOES view uses: the rule of a late read, with the publication time of the
    file, or the scan start plus the delay of a raw file if the file has none."""
    published = saved.get("published") or times.text(
        datetime.fromisoformat(scan) + config.GOES_RAW_DELAY
    )
    return times.published_file(saved["seen"], published, values)[0]


def _seconds(text: str) -> int:
    return int(datetime.fromisoformat(text).timestamp())


def _spread(values: list[int]) -> dict:
    if not values:
        return {"scans": 0}
    return {"scans": len(values), "least": min(values), "most": max(values), "sum": sum(values)}


def _no_look(raw: Path, absent: set[str]) -> dict:
    """Count the logged scans with no live mask, those that a recorded mask of the hour has (a
    recorded scan in the same 10 minutes), and those with no look: no mask of either kind."""
    days, recorded = {scan[:10] for scan in absent}, set()
    for path in sorted((raw / "goes_mask").glob("*/*.npz")):
        if path.stem in days:
            with np.load(path, allow_pickle=False) as data:
                recorded |= {_slot(str(scan)) for scan in data["times"].tolist()}
    hourly = [scan for scan in absent if _slot(scan) in recorded]
    return {
        "scans": len(absent),
        "with a recorded mask of the hour": len(hourly),
        "with no look": len(absent) - len(hourly),
    }


def _slot(text: str) -> datetime:
    """Return the start of the 10 minutes of a scan."""
    time = datetime.fromisoformat(text)
    return time - timedelta(minutes=time.minute % 10, seconds=time.second)


def _absent(logged: dict, scans: dict) -> int:
    """Count the 10-minute scan starts with no mask-log row and no mask, between the first and
    the last scan of the mask log."""
    known = {datetime.fromisoformat(scan) for scan in set(logged) | set(scans)}
    regular = {time for time in known if time.minute % 10 == 0 and time.second == 0}
    if not regular:
        return 0
    first, last = min(regular), max(regular)
    count = int((last - first) / SCAN) + 1
    return count - len(regular)
