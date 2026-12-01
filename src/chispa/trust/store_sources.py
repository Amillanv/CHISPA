"""The check of the raw rows against the store: each raw row of FIRMS, INPE and NOAA GOES has its
place in the store, and each detection of the store has a raw row.

The readers of `independent/` say what the store must hold for each raw row, with no code of the
parsers: the detection, or the reason that it holds none (outside the box, a satellite that is not
used, a row that is not valid). This module reads the raw files in the sequence of a build: the
archive files, then the live logs. The store keeps the first row of a key, thus a later row with
the same key is "repeated". It compares each kept row with the store field by field, with no
tolerance, and it counts the detections of the store that no raw row gives. `store_fires.py` does
the check of the mapped fires. The check reads files and the store, and writes nothing.
"""

import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

from chispa import config
from chispa.trust import raw_files, store_fires
from chispa.trust.independent import rows, times
from chispa.trust.raw_manifest import FAIL, REVIEW, Finding
from chispa.trust.store_tables import connect

AREA = "sources"
EXAMPLES = 5
# The raw families in the sequence of a build (`chispa build`): (name, source, file families).
STAGES = (
    ("FIRMS archive", "firms", ("firms",)),
    ("NOAA gap fill", "noaa", ("goes",)),
    ("INPE archive", "inpe", ("inpe_csv", "inpe_zip")),
    ("FIRMS live", "firms", ("live_firms",)),
    ("NOAA live", "noaa", ("live_goes",)),
    ("INPE live", "inpe", ("live_inpe",)),
)
FIELDS = ("platform", "sensor_family", "available_at", "footprint_m", "frp_mw")
FIELDS += ("source_confidence", "available_estimated")
STORE = f"SELECT observed_at, lat, lon, {', '.join(FIELDS)}, id FROM detections WHERE source = ?"
GOES_PLATFORMS = {"goes": "GOES16", "live_goes": "GOES19"}  # docs/sources.md 8.2 and 8.10
ABSENT = "kept, and not in the store"
# The times that a row of each live log must have: the file family gives the rule of the time of
# availability, not the fields that a row has (docs/sources.md 8.10).
LIVE_TIMES = {"live_firms": ("first_seen_at",), "live_goes": ("first_seen_at", "published_at")}
LIVE_TIMES["live_inpe"] = ("first_seen_at", "published_at")


def rules() -> dict:
    """Return the values of the rules of the independent readers, from `config.py`."""
    return {
        "box": config.PANTANAL_BOX,
        "modis_nominal_from": config.MODIS_NOMINAL_FROM,
        "modis_high_from": config.MODIS_HIGH_FROM,
        "goes_footprint_m": config.GOES_FOOTPRINT_M,
        "inpe_footprint_m": config.INPE_FOOTPRINT_M,
        "delays": config.AVAILABLE_DELAY,
        "late": config.LIVE_POLL_LATE,
        "normal_wait": config.LIVE_NORMAL_WAIT,
        "live_start": config.LIVE_START,
    }


def check(store_path: Path, raw: Path) -> tuple[list[Finding], dict]:
    """Return the findings and the account of each raw family, each source and the fires. The
    fire grids are in the folder `fires` beside the store."""
    store, fire_grids = connect(store_path), store_path.parent / "fires"
    paths = _paths(raw)
    found, sizes = _log_sizes(store, raw, paths)
    values, passes = rules(), times.Passes(raw / "live" / "polls")
    report = {"live_logs": sizes, "families": {}, "sources": {}}
    for source in ("firms", "noaa", "inpe"):
        held = _held(store, source)
        seen: set[tuple] = set()
        for name, owner, families in STAGES:
            if owner == source:
                account = Account()
                for path, family in paths[families]:
                    account.files += 1
                    for row in rows.iter_rows(path):
                        account.add(read_row(row, path, family, values, passes), held, seen)
                report["families"][name] = account.result()
                found += account.findings(name)
        report["sources"][source], problems = _unheld(held, source)
        found += problems
    problems, report["fires"] = store_fires.check(store, fire_grids, raw)
    return found + problems, report


def _paths(raw: Path) -> dict[tuple, list[tuple[Path, str]]]:
    """Return the files of each stage, in path sequence (the sequence of a build)."""
    chosen = defaultdict(list)
    wanted = {family: stage for _, _, stage in STAGES for family in stage}
    for path in sorted(raw.rglob("*")):
        family, _ = raw_files.family_of(path.relative_to(raw).as_posix())
        if family is not None and family.name in wanted and path.is_file():
            chosen[wanted[family.name]].append((path, family.name))
    return chosen


def read_row(row: dict, path: Path, family: str, values: dict, passes: times.Passes) -> dict:
    """Return what the independent reader gives for one row, with its time of availability."""
    if family in ("firms", "live_firms"):
        found = rows.firms_row(row, path.parent.name, values)
    elif family in GOES_PLATFORMS:
        found = rows.goes_row(row, GOES_PLATFORMS[family], values)
    else:
        found = rows.inpe_row(row, values)
    detection = found.get("detection")
    if found["outcome"] not in (rows.KEPT, rows.OUTSIDE) or detection is None:
        return found
    if absent := [name for name in LIVE_TIMES.get(family, ()) if not detection[name]]:
        return {"outcome": rows.NOT_VALID, "why": f"a live row with no {', '.join(absent)}"}
    if family not in LIVE_TIMES:
        when = times.archive(detection["observed_at"], detection["sensor_family"], values)
    elif family == "live_firms":
        when = times.firms_live(detection, path.parent.name, passes, values)
    else:
        when = times.published_file(detection["first_seen_at"], detection["published_at"], values)
    detection |= dict(zip(("available_at", "available_estimated"), when, strict=True))
    return found


def _held(store: sqlite3.Connection, source: str) -> dict[tuple, list[list]]:
    """Return the detections of one source by (observed_at, lat, lon): the values, the id and a
    mark that a raw row gave it."""
    held = defaultdict(list)
    for observed, lat, lon, *values in store.execute(STORE, (source,)):
        held[(observed, lat, lon)].append([*values, False])
    return held


class Account:
    """The disposition of each raw row of one family, with the first examples of each kind."""

    def __init__(self) -> None:
        self.files, self.counts, self.years = 0, Counter(), Counter()
        self.examples: dict[str, list] = defaultdict(list)

    def note(self, kind: str, example: object) -> None:
        self.counts[kind] += 1
        if len(self.examples[kind]) < EXAMPLES:
            self.examples[kind].append(example)

    def add(self, found: dict, held: dict, seen: set) -> None:
        """Count one raw row: its outcome, and for a kept row its agreement with the store."""
        self.counts["raw rows"] += 1
        detection, outcome = found.get("detection"), found["outcome"]
        if outcome == rows.NOT_VALID:
            return self.note(outcome, found["why"])
        if outcome == rows.NOT_USED or detection is None:
            self.counts[outcome] += 1
            return None
        key = (detection["observed_at"], detection["lat"], detection["lon"])
        candidates = held.get(key, [])
        chosen = next((one for one in candidates if one[0] == detection["platform"]), None)
        place = [*key, detection["platform"]]
        if outcome == rows.OUTSIDE:
            if chosen is not None:
                chosen[-1] = True
            return self.note(f"{outcome}, and in the store" if chosen else outcome, place)
        self.years[detection["observed_at"][:4]] += 1
        repeated = tuple(place) in seen
        seen.add(tuple(place))
        if chosen is None:
            kind = ABSENT + (": another platform at its time and place" if candidates else "")
            return self.note(kind, detection)
        chosen[-1] = True
        fields = [
            name for name, have in zip(FIELDS, chosen, strict=False) if detection[name] != have
        ]
        kind = ("repeated key, " if repeated else "") + (
            f"differs: {', '.join(fields)}" if fields else "agrees"
        )
        self.note(kind, {"raw": detection, "store": chosen[:-1]} if fields else place)
        return None

    def result(self) -> dict:
        """Return the files, the count of each kind, the kept rows of each year and examples."""
        return {
            "files": self.files,
            "counts": dict(sorted(self.counts.items())),
            "kept_rows_by_year": dict(sorted(self.years.items())),
            "examples": dict(sorted(self.examples.items())),
        }

    def findings(self, name: str) -> list[Finding]:
        """A kept row with no store row or with another value, or a row that is not valid, is a
        failure. A repeated key that differs and a row outside the box in the store are reviews:
        the store keeps the first row of a key, and FIRMS asks for the box."""
        found = []
        for kind, count in sorted(self.counts.items()):
            if kind.startswith(("repeated key, differs", f"{rows.OUTSIDE}, and")):
                found.append(Finding(AREA, name, REVIEW, f"{count} rows: {kind}"))
            elif kind.startswith(("differs", ABSENT)) or kind == rows.NOT_VALID:
                found.append(Finding(AREA, name, FAIL, f"{count} rows: {kind}"))
        return found


def _unheld(held: dict, source: str) -> tuple[dict, list[Finding]]:
    """Count the detections of a source that no raw row gave."""
    total = sum(len(values) for values in held.values())
    alone = [(*key, values) for key, group in held.items() for values in group if not values[-1]]
    report = {"store rows": total, "given by a raw row": total - len(alone)}
    report |= {"with no raw row": len(alone), "examples": sorted(alone)[:EXAMPLES]}
    if not alone:
        return report, []
    text = f"{len(alone)} detections of the store have no raw row that the rules keep"
    return report, [Finding(AREA, source, FAIL, text)]


def _log_sizes(store: sqlite3.Connection, raw: Path, paths: dict) -> tuple[list[Finding], dict]:
    """Compare the size of each live log that the store read with the size of the file now. A
    log with rows after the read has rows that the store does not hold yet."""
    read = dict(store.execute("SELECT path, size FROM live_logs"))
    logs = {
        path.relative_to(raw).as_posix(): path.stat().st_size
        for stage in (("live_firms",), ("live_goes",), ("live_inpe",))
        for path, _ in paths[stage]
    }
    found, counts = [], Counter()
    for name in sorted(set(read) | set(logs)):
        have, size = read.get(name), logs.get(name)
        kind = "read in full" if have == size else "no file" if size is None else "not read"
        if have is not None and size is not None and have != size:
            kind = "cut" if have > size else "rows after the read"
        counts[kind] += 1
        if kind != "read in full":
            level = FAIL if kind in ("no file", "cut") else REVIEW
            text = f"live log: {kind} (the store read {have} bytes, the file has {size})"
            found.append(Finding(AREA, name, level, text))
    return found, dict(counts)


def to_text(found: dict) -> list[str]:
    """Return the lines of the raw rows and of the fires for a person."""
    sizes = ", ".join(f"{n} {kind}" for kind, n in found["live_logs"].items())
    lines = [f"Raw rows against the store (live logs: {sizes}):"]
    for name, family in found["families"].items():
        counts = ", ".join(f"{n} {kind}" for kind, n in family["counts"].items())
        lines.append(f"  {name} ({family['files']} files): {counts}")
    for source, one in found["sources"].items():
        given = f"{one['given by a raw row']} of {one['store rows']}"
        lines.append(f"  {source}: {given} detections have a raw row")
    for year, one in found["fires"].items():
        problems = sum(one["problems"].values())
        lines.append(f"  fires {year}: {one.get('fires', 0)} fires, {problems} problems")
    return lines
