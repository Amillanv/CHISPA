"""The comparison of the tables of two stores that name events by id, of the small tables, of the
schema and of the fire grids.

An event, an alert and a merge name an event by the SHA-256 of its members (`store_compare.py`),
thus two stores that number the same events in another sequence agree. The fires keep their
numbers: a fire number names the pixels of the fire grid of its year. Thus the fires are the same
only if the grids are the same, and the comparison of the grids comes first in the report. The
grids are compared value by value. This module reads the stores and the grids, and writes nothing.
"""

import sqlite3
import zipfile
from pathlib import Path

import numpy as np

from chispa.trust.raw_manifest import REVIEW, Finding
from chispa.trust.raw_scope import EXACT, UNEXPLAINED
from chispa.trust.store_tables import EVENT_FIELDS, TABLES
from chispa.trust.store_tally import Tally, merged, pair

AREA = "comparison"
# The tables of plain values: the SQL of each in key sequence (the key, the values, then None for
# no id), the number of key columns, and the names of the values.
FIRES = "SELECT year, number, area_ha, month, first_burn_day, last_burn_day, NULL FROM fires"
PLAIN = {
    "fires": (f"{FIRES} ORDER BY year, number", 2, TABLES["fires"]["columns"][2:]),
    "live_logs": ("SELECT path, size, NULL FROM live_logs ORDER BY path", 1, ("size",)),
    "stale_years": ("SELECT year, NULL FROM stale_years ORDER BY year", 1, ()),
}


def tables(stores: tuple, names: tuple, present: set[str]) -> dict[str, dict]:
    """Compare the events, the alerts, the merges and the plain tables that both stores have."""
    sides = list(zip(stores, names, strict=True))
    rows = {"events": (_events, 0, 1, EVENT_FIELDS), "alerts": (_alerts, 0, 5, ())}
    rows["merges"] = (_merges, 1, 3, ())
    found = {
        table: _keyed([read(store, side[which]) for store, side in sides], width, fields)
        for table, (read, which, width, fields) in rows.items()
        if table in present
    }
    for table, (sql, width, fields) in PLAIN.items():
        if table in present:
            found[table] = _keyed([list(store.execute(sql)) for store in stores], width, fields)
    for table, result in found.items():
        result["rows"] = dict(
            zip(result["rows"], (_count(store, table) for store in stores), strict=True)
        )
    return found


def _count(store: sqlite3.Connection, table: str) -> int:
    return store.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def _keyed(sides: list[list[tuple]], width: int, fields: tuple[str, ...]) -> dict:
    """Compare two lists of rows in key sequence: a key of `width` values, the values that
    `fields` names, then an id. An alert or a merge is all key: a multiset of whole rows."""
    tally = Tally()
    for key, *rows in merged(*sides, width):
        pair(tally, key, tuple(rows), fields)
    return tally.result((0, 0))


def _name(names: dict[int, str], number: int) -> str:
    return names.get(number, f"no event: id {number}")


def _events(store: sqlite3.Connection, names: dict[int, str]) -> list[tuple]:
    """Each event as (the name of its members, its values, its id), in the sequence of the name."""
    rows = store.execute(f"SELECT id, {', '.join(EVENT_FIELDS)} FROM events")
    return sorted((_name(names, row[0]), *row[1:], row[0]) for row in rows)


def _alerts(store: sqlite3.Connection, names: dict[int, str]) -> list[tuple]:
    """Each alert as (event, at, level, families, passes, None): a multiset of whole rows."""
    rows = store.execute(f"SELECT {', '.join(TABLES['alerts']['columns'])} FROM alerts")
    return sorted((_name(names, row[0]), *row[1:], None) for row in rows)


def _merges(store: sqlite3.Connection, names: dict[int, str]) -> list[tuple]:
    """Each merge as (at, the event that stopped, the event that continues, None). Each is named
    by the detections that joined it at their time."""
    rows = store.execute("SELECT at, absorbed_id, into_id FROM merges")
    return sorted(
        (at, _name(names, absorbed), _name(names, into), None) for at, absorbed, into in rows
    )


def schemas(stores: tuple) -> tuple[dict, list[Finding]]:
    """Compare the tables, the indexes and their SQL text, with the spaces made the same."""
    sides = [
        sorted(
            (kind, name, " ".join((sql or "").split()), None)
            for kind, name, sql in store.execute("SELECT type, name, sql FROM sqlite_master")
        )
        for store in stores
    ]
    result = _keyed(sides, 2, ("sql",))
    if result["outcome"] != UNEXPLAINED:
        return result, []
    counts = ", ".join(f"{n} {kind}" for kind, n in result["counts"].items())
    return result, [Finding(AREA, "schema", REVIEW, f"{UNEXPLAINED}: {counts}")]


def fire_grids(existing: Path, rebuilt: Path) -> dict[str, dict]:
    """Compare the fire grid of each year, value by value: the array `numbers` of `<year>.npz`."""
    years = sorted({path.stem for folder in (existing, rebuilt) for path in folder.glob("*.npz")})
    return {year: _grid(existing / f"{year}.npz", rebuilt / f"{year}.npz") for year in years}


def _grid(existing: Path, rebuilt: Path) -> dict:
    absent = [
        side for side, path in (("in use", existing), ("rebuilt", rebuilt)) if not path.is_file()
    ]
    if absent:
        return {"outcome": UNEXPLAINED, "text": f"the grid is absent in the store {absent[0]}"}
    members = [sorted(zipfile.ZipFile(path).namelist()) for path in (existing, rebuilt)]
    if members[0] != members[1]:
        return {"outcome": UNEXPLAINED, "text": f"the arrays are {members[0]} and {members[1]}"}
    one, two = (np.load(path, allow_pickle=False)["numbers"] for path in (existing, rebuilt))
    facts = {"shape": list(one.shape), "dtype": str(one.dtype), "fires": int(one.max(initial=0))}
    facts["pixels_with_a_fire"] = int(np.count_nonzero(one))
    if one.shape != two.shape or one.dtype != two.dtype:
        text = f"the arrays are {one.dtype} {one.shape} and {two.dtype} {two.shape}"
        return facts | {"outcome": UNEXPLAINED, "text": text}
    different = int(np.count_nonzero(one != two))
    if different:
        text = f"{different} pixels have another fire number"
        return facts | {"outcome": UNEXPLAINED, "text": text, "pixels_different": different}
    return facts | {"outcome": EXACT, "text": "each pixel has the same fire number"}
