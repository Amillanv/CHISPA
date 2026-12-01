"""The tables of the store as the checks of the store know them, and a connection for a read only.

The checks of the store read SQL only: they use no code of `fusion/`, thus an error in that code
does not repeat in the check. This module gives, for each table, its role, its natural key and the
columns that the checks read. `tests/test_store_tables.py` does a check that it agrees with the
schema that `fusion/store.py` makes. No table is the authority: the raw files are.
"""

import sqlite3
from pathlib import Path

from chispa.trust.raw_manifest import ManifestError

# The roles of a table: what it comes from.
FROM_RAW = "derived from the raw files"
FROM_DETECTIONS = "derived from the detections by the fusion"
STATE = "operational: the state of the work, not data"
DETECTION_KEY = ("source", "platform", "observed_at", "lat", "lon")
DETECTION_FIELDS = ("sensor_family", "available_at", "footprint_m", "frp_mw")
DETECTION_FIELDS += ("source_confidence", "available_estimated")
# The columns in the sequence of the table.
DETECTION_COLUMNS = ("id", "source", "sensor_family", "platform", "observed_at", "available_at")
DETECTION_COLUMNS += (
    "lat",
    "lon",
    "footprint_m",
    "frp_mw",
    "source_confidence",
    "available_estimated",
)
EVENT_FIELDS = ("first_observed_at", "last_observed_at", "first_available_at", "detections", "lat")
EVENT_FIELDS += (
    "lon",
    "south",
    "west",
    "north",
    "east",
    "max_frp_mw",
    "level",
    "families",
    "passes",
)
# For each table: its role, its purpose, its natural key (`identity`), the columns whose repeat is
# a duplicate record (`unique`), its columns, and its time columns. An event, an alert, a
# membership and a merge name events by their ids: their identity is the set of member detections.
TABLES = {
    "detections": {
        "role": FROM_RAW,
        "purpose": "one observation of a possible fire from one sensor at one time",
        "identity": "source, platform, observed_at, lat, lon",
        "unique": DETECTION_KEY,
        "columns": DETECTION_COLUMNS,
        "times": ("observed_at", "available_at"),
    },
    "fires": {
        "role": FROM_RAW,
        "purpose": "the mapped fires of a year: the reference of the evaluation",
        "identity": "year, number: the number of its pixels in the fire grid of the year",
        "unique": ("year", "number"),
        "columns": ("year", "number", "area_ha", "month", "first_burn_day", "last_burn_day"),
        "times": (),
    },
    "events": {
        "role": FROM_DETECTIONS,
        "purpose": "a group of detections that the fusion assigns to one fire",
        "identity": "the set of its member detections",
        "unique": EVENT_FIELDS,
        "columns": ("id", *EVENT_FIELDS),
        "times": ("first_observed_at", "last_observed_at", "first_available_at"),
    },
    "alerts": {
        "role": FROM_DETECTIONS,
        "purpose": "each rise of the level of an event, at the time of the rise",
        "identity": "the event (its members), at, level",
        "unique": ("event_id", "at", "level", "families", "passes"),
        "columns": ("event_id", "at", "level", "families", "passes"),
        "times": ("at",),
    },
    "memberships": {
        "role": FROM_DETECTIONS,
        "purpose": "the event of each detection, its level after it, and the event that it joined",
        "identity": "the detection",
        "unique": ("detection_id",),
        "columns": ("detection_id", "event_id", "level", "issued_id"),
        "times": (),
    },
    "merges": {
        "role": FROM_DETECTIONS,
        "purpose": "an event that stopped and the event that took its detections",
        "identity": "at, the two events (the detections that joined each)",
        "unique": ("at", "absorbed_id", "into_id"),
        "columns": ("at", "absorbed_id", "into_id"),
        "times": ("at",),
    },
    "live_logs": {
        "role": STATE,
        "purpose": "the size of each live log when the store read it",
        "identity": "path",
        "unique": ("path",),
        "columns": ("path", "size"),
        "times": (),
    },
    "stale_years": {
        "role": STATE,
        "purpose": "the years with events that are older than their detections",
        "identity": "year",
        "unique": ("year",),
        "columns": ("year",),
        "times": (),
    },
}
# The indexes that the store makes. SQLite makes the `sqlite_autoindex_` indexes for a UNIQUE
# constraint and for a primary key that is not an integer.
INDEXES = {
    "detections_available_at": "detections",
    "alerts_event": "alerts",
    "memberships_event": "memberships",
    "memberships_issued": "memberships",
    "sqlite_autoindex_detections_1": "detections",
    "sqlite_autoindex_fires_1": "fires",
    "sqlite_autoindex_live_logs_1": "live_logs",
}
LEVELS = ("LOW", "MEDIUM", "HIGH")


def connect(path: Path) -> sqlite3.Connection:
    """Open a store for a read only. An absent file is an error: the check makes no new file."""
    path = Path(path).resolve()
    if not path.is_file():
        raise ManifestError(f"The store {path} is not a file.")
    return sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)


def objects(store: sqlite3.Connection) -> dict[str, tuple[str, str]]:
    """Return each table, index, view and trigger of a store: name -> (type, table)."""
    rows = store.execute("SELECT name, type, tbl_name FROM sqlite_master ORDER BY name")
    return {name: (kind, table) for name, kind, table in rows}


def usable(store: sqlite3.Connection) -> set[str]:
    """Return the tables of the store that have the columns that the checks know. A check reads
    only these: a table that is absent or has other columns gives a finding, not an error."""
    return {table for table, spec in TABLES.items() if columns(store, table) == spec["columns"]}


def columns(store: sqlite3.Connection, table: str) -> tuple[str, ...]:
    """Return the columns of a table in their sequence."""
    return tuple(row[1] for row in store.execute(f"PRAGMA table_info({quoted(table)})"))


def quoted(name: str) -> str:
    """Return a name for SQL: a table name in the store can have any text."""
    return '"' + '""'.join(name.split('"')) + '"'  # A quote in the name is written two times.
