"""The check of one store: is the file sound, and does each table obey the rules of its data?

It opens the store for a read only. The physical check is that of SQLite (`integrity_check`). The
schema check compares the tables and the indexes with `store_tables.py`. Each table then gets a
profile: its rows, the duplicates of its natural key, the missing values, the range of its times
and the count of each rule that a row breaks. `store_relations.py` does the check of the links
between the tables. A sound file is not proof of correct data: the comparison with a rebuild
(`store_compare.py`) and the raw rows (`store_sources.py`) give more.
"""

import sqlite3

from chispa import config
from chispa.trust import store_relations
from chispa.trust.raw_manifest import FAIL, INFO, REVIEW, Finding
from chispa.trust.store_tables import INDEXES, LEVELS, TABLES, columns, objects, quoted, usable

AREA = "database"
TIME = "'[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9]+00:00'"
IN_LEVELS = "(" + ", ".join(f"'{level}'" for level in LEVELS) + ")"
YEAR_OF = f"/ {config.EVENT_IDS_OF_A_YEAR}"  # An event id is its year, then a number.
WEST, SOUTH, EAST, NORTH = config.PANTANAL_BOX
MARGIN_DEG = config.STORE_CHECK_MARGIN_DEG  # A mean of floats: the last bits.
FAMILIES = ("abi", "avhrr", "modis", "viirs")  # The sensor families of the satellite sources.
SENSORS = "(" + ", ".join(f"'{family}'" for family in FAMILIES) + ")"
MARKS = "('low', 'nominal', 'high')"
ID_YEAR = f"id {YEAR_OF} != CAST(substr(first_available_at, 1, 4) AS INTEGER)"
BOX = f"lat < {SOUTH} OR lat > {NORTH} OR lon < {WEST} OR lon > {EAST}"
TYPES = "typeof(lat) != 'real' OR typeof(lon) != 'real' OR typeof(footprint_m) != 'real'"
TYPES += " OR typeof(frp_mw) NOT IN ('real', 'null')"
LIVE = f"available_estimated = 0 AND available_at < '{config.LIVE_START.isoformat()}'"
ONE_FORM = "(month IS NULL) = (first_burn_day IS NULL)"
ONE_FORM += " OR (first_burn_day IS NULL) != (last_burn_day IS NULL)"
DAYS = "first_burn_day NOT BETWEEN 1 AND 366 OR last_burn_day NOT BETWEEN 1 AND 366"
CENTRE = f"lat < south - {MARGIN_DEG} OR lat > north + {MARGIN_DEG}"
CENTRE += f" OR lon < west - {MARGIN_DEG} OR lon > east + {MARGIN_DEG}"
NO_LEVEL = (FAIL, "a level that is not LOW, MEDIUM or HIGH", f"level NOT IN {IN_LEVELS}")


def _bad_times(table: str) -> str:
    """Return a condition that is true for a time that is not UTC text in seconds."""
    return " OR ".join(f"{column} NOT GLOB {TIME}" for column in TABLES[table]["times"])


# For each table: (the level, the rule, a condition that is true for a row that breaks it). The
# rules come from `models.py`, `docs/method.md` and the docstrings of the store and the fusion.
RULES = {
    "detections": [
        (
            FAIL,
            "a source that is not firms, inpe or noaa",
            "source NOT IN ('firms', 'inpe', 'noaa')",
        ),
        (FAIL, "a sensor family that no source gives", f"sensor_family NOT IN {SENSORS}"),
        (
            FAIL,
            "a confidence that is not low, nominal or high",
            f"source_confidence NOT IN {MARKS}",
        ),
        (FAIL, "a mark of an estimate that is not 0 or 1", "available_estimated NOT IN (0, 1)"),
        (FAIL, "a time that is not UTC text in seconds", _bad_times("detections")),
        (FAIL, "available before it was observed", "available_at < observed_at"),
        (FAIL, "a value of a wrong type", TYPES),
        (FAIL, "a footprint of zero or less", "footprint_m <= 0"),
        (FAIL, "a fire power below zero", "frp_mw < 0"),
        (REVIEW, "a position outside the Pantanal box", BOX),
        (FAIL, "a measured time of availability before the live start", LIVE),
    ],
    "fires": [
        (FAIL, "a number below 1", "number < 1"),
        (FAIL, "an area of zero or less", "area_ha <= 0"),
        (FAIL, "a month that is not 1 to 12", "month NOT BETWEEN 1 AND 12"),
        (FAIL, "a burn day that is not 1 to 366", DAYS),
        (FAIL, "not one of a month only or burn days only", ONE_FORM),
        (FAIL, "a first burn day after the last", "first_burn_day > last_burn_day"),
    ],
    "events": [
        NO_LEVEL,
        (FAIL, "no detection or no pass", "detections < 1 OR passes < 1"),
        (FAIL, "a time that is not UTC text in seconds", _bad_times("events")),
        (FAIL, "a first observation after the last", "first_observed_at > last_observed_at"),
        (FAIL, "available before the first observation", "first_available_at < first_observed_at"),
        (FAIL, "a box that is not in order", "south > north OR west > east"),
        (FAIL, "a centre outside its box", CENTRE),
        (
            FAIL,
            "HIGH with one family, or not HIGH with two",
            "(level = 'HIGH') != (families LIKE '%+%')",
        ),
        (FAIL, "an id of a year that is not the year of its first availability", ID_YEAR),
    ],
    "alerts": [
        NO_LEVEL,
        (FAIL, "no pass", "passes < 1"),
        (FAIL, "a time that is not UTC text in seconds", _bad_times("alerts")),
    ],
    "memberships": [
        NO_LEVEL,
        (
            FAIL,
            "an event and a joined event of different years",
            f"issued_id {YEAR_OF} != event_id {YEAR_OF}",
        ),
    ],
    "merges": [
        (FAIL, "a merge into a newer event: the older event continues", "absorbed_id <= into_id"),
        (FAIL, "two events of different years", f"absorbed_id {YEAR_OF} != into_id {YEAR_OF}"),
        (FAIL, "a time that is not UTC text in seconds", _bad_times("merges")),
    ],
    "live_logs": [
        (FAIL, "a size below zero, or not a live log", "size < 0 OR path NOT GLOB 'live/*.csv'")
    ],
    "stale_years": [(FAIL, "a year that is not a number", "typeof(year) != 'integer'")],
}


def inspect(store: sqlite3.Connection) -> tuple[list[Finding], dict]:
    """Return the findings and the inventory of one store."""
    found, schema = schema_check(store)
    physical, problems = physical_check(store)
    found += problems
    tables, present = {}, usable(store)
    for table in sorted(present):
        tables[table], problems = profile(store, table)
        found += problems
    found += _families(store, present)
    relations, problems = {}, []
    if missing := sorted(store_relations.NEEDED - present):
        text = f"NOT CHECKED: the links need the tables {', '.join(missing)}"
        problems = [Finding(AREA, "relations", FAIL, text)]
    else:
        relations, problems = store_relations.relations(store)
    found += problems
    inventory = {"physical": physical, "schema": schema, "tables": tables, "relations": relations}
    return found, inventory


def physical_check(store: sqlite3.Connection) -> tuple[dict, list[Finding]]:
    """Return the facts of the file and the result of `integrity_check` of SQLite."""
    messages = [row[0] for row in store.execute("PRAGMA integrity_check")]
    keys = [row for table in TABLES for row in store.execute(f"PRAGMA foreign_key_list({table})")]
    facts = {
        name: store.execute(f"PRAGMA {name}").fetchone()[0]
        for name in ("page_size", "page_count", "freelist_count", "journal_mode", "user_version")
    }
    facts |= {"integrity_check": messages, "foreign_keys_declared": len(keys)}
    found = [] if messages == ["ok"] else [Finding(AREA, "file", FAIL, "; ".join(messages[:20]))]
    if not keys:
        text = "the store declares no foreign key: foreign_key_check has nothing to check, and"
        found.append(Finding(AREA, "file", INFO, text + " the relations have their own checks"))
    return facts, found


def schema_check(store: sqlite3.Connection) -> tuple[list[Finding], dict]:
    """Compare the tables, their columns and the indexes with what the checks know."""
    found, have = [], objects(store)
    tables = sorted(name for name, (kind, _) in have.items() if kind == "table")
    for table in sorted(set(TABLES) - set(tables)):
        found.append(Finding(AREA, table, FAIL, "the table is absent"))
    for table in sorted(set(TABLES) & set(tables)):
        if (now := columns(store, table)) != TABLES[table]["columns"]:
            found.append(Finding(AREA, table, FAIL, f"the columns are {list(now)}"))
    for name, (kind, _) in sorted(have.items()):
        if name not in TABLES and name not in INDEXES:
            found.append(Finding(AREA, name, REVIEW, f"a {kind} that the checks do not know"))
    for name in sorted(set(INDEXES) - set(have)):
        found.append(Finding(AREA, name, REVIEW, "the index is absent"))
    return found, {"tables": tables, "objects": {k: list(v) for k, v in have.items()}}


def profile(store: sqlite3.Connection, table: str) -> tuple[dict, list[Finding]]:
    """Return the rows, the missing values, the time range, the duplicates and the broken rules."""
    spec, name = TABLES[table], quoted(table)
    parts = ["COUNT(*)", *(f"COUNT({column})" for column in spec["columns"])]
    parts += [f"MIN({time}), MAX({time})" for time in spec["times"]]
    values = store.execute(f"SELECT {', '.join(parts)} FROM {name}").fetchone()
    rows, counted = values[0], values[1 : 1 + len(spec["columns"])]
    ranges = values[1 + len(spec["columns"]) :]
    keys = ", ".join(spec["unique"])
    duplicates = store.execute(
        f"SELECT COUNT(*), COALESCE(SUM(n), 0) FROM (SELECT COUNT(*) AS n FROM {name}"
        f" GROUP BY {keys} HAVING COUNT(*) > 1)"
    ).fetchone()
    facts = {
        "role": spec["role"],
        "purpose": spec["purpose"],
        "natural_key": spec["identity"],
        "rows": rows,
        "missing": {c: rows - n for c, n in zip(spec["columns"], counted, strict=True) if n < rows},
        "times": {t: list(ranges[2 * i : 2 * i + 2]) for i, t in enumerate(spec["times"])},
        "duplicate_keys": {"keys": duplicates[0], "rows": duplicates[1]},
        "broken_rules": {},
    }
    found = []
    if duplicates[0]:
        text = f"{duplicates[0]} values of ({keys}) are in {duplicates[1]} rows"
        found.append(Finding(AREA, table, FAIL, text))
    for level, rule, condition in RULES[table]:
        count = store.execute(f"SELECT COUNT(*) FROM {name} WHERE {condition}").fetchone()[0]
        facts["broken_rules"][rule] = count
        if count:
            found.append(Finding(AREA, table, level, f"{count} rows: {rule}"))
    return facts, found


def _families(store: sqlite3.Connection, present: set[str]) -> list[Finding]:
    """Each families text is the sorted names of known sensor families, joined with "+"."""
    found = []
    for table in sorted({"events", "alerts"} & present):
        for (text,) in store.execute(f"SELECT DISTINCT families FROM {table}"):
            names = str(text).split("+")
            if names != sorted(set(names)) or not set(names) <= set(FAMILIES):
                found.append(Finding(AREA, table, FAIL, f"the families text {text!r} is not valid"))
    return found
