"""The comparison of two stores by their content: the store in use, and a store that `chispa build
--offline` and `chispa fuse` made again from the same raw files.

It compares each table by its natural key and its full content, never by a row id or by the bytes
of the file. A detection is its source, platform, observation time and position. An event is the
set of its member detections: two stores can give one event two different ids. A membership, an
alert and a merge name events by id: the comparison puts the members of the event in place of the
id. Each value is compared exactly: two floats are equal, or they are a difference with the two
values. `store_content.py` compares the other tables and the fire grids. It opens the two stores
for a read only.
"""

import hashlib
import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path

from chispa.trust import store_content
from chispa.trust.raw_manifest import FAIL, REVIEW, Finding
from chispa.trust.raw_scope import UNEXPLAINED
from chispa.trust.store_tables import (
    DETECTION_FIELDS,
    DETECTION_KEY,
    STATE,
    TABLES,
    connect,
    objects,
    usable,
)
from chispa.trust.store_tally import ONLY, Tally, merged, pair

AREA = "comparison"
NO_EVENT = "no event"
KEY = ", ".join(f"d.{column}" for column in DETECTION_KEY)
MEMBERS = f"SELECT {KEY}, m.event_id, m.issued_id FROM detections d"
MEMBERS += f" JOIN memberships m ON m.detection_id = d.id ORDER BY {KEY}"
DETECTIONS = f"SELECT {KEY}, {', '.join(f'd.{c}' for c in DETECTION_FIELDS)},"
DETECTIONS += " m.event_id, m.level, m.issued_id, d.id FROM detections d"
DETECTIONS += f" LEFT JOIN memberships m ON m.detection_id = d.id ORDER BY {KEY}"
MEMBERSHIP_FIELDS = ("event", "level after it", "joined event")
ORPHANS = "SELECT COUNT(*) FROM memberships m LEFT JOIN detections d ON d.id = m.detection_id"
ORPHANS += " WHERE d.id IS NULL"
YEARS = "SELECT DISTINCT year FROM fires"
FIELDS = len(DETECTION_FIELDS)


def compare(existing: Path, rebuilt: Path) -> tuple[list[Finding], dict]:
    """Compare two stores and the fire grids in the folder `fires` beside each store."""
    stores = (connect(existing), connect(rebuilt))
    both = usable(stores[0]) & usable(stores[1])
    names, tables = ({}, {}), {}
    if {"detections", "memberships"} <= both:  # An absent table is INCOMPLETE (`_coverage`).
        names = tuple(event_names(store) for store in stores)
        tables = dict(zip(("detections", "memberships"), detections(stores, names), strict=True))
    tables |= store_content.tables(stores, names, both)
    years = (
        {row[0] for store in stores for row in store.execute(YEARS)} if "fires" in both else set()
    )
    grids = store_content.fire_grids(existing.parent / "fires", rebuilt.parent / "fires", years)
    found = [
        Finding(AREA, table, REVIEW if TABLES[table]["role"] == STATE else FAIL, _text(result))
        for table, result in sorted(tables.items())
        if result["outcome"] == UNEXPLAINED
    ]
    found += [
        Finding(AREA, f"fires/{year}.npz", FAIL, f"{UNEXPLAINED}: {result['text']}")
        for year, result in sorted(grids.items())
        if result["outcome"] == UNEXPLAINED
    ]
    found += _coverage(stores)
    schema, problems = store_content.schemas(stores)
    report = {"tables": tables, "fire_grids": grids, "schema": schema}
    return found + problems, report


def _text(result: dict) -> str:
    """Return the text of a difference: its counts and its exact digest."""
    counts = ", ".join(f"{n} {kind}" for kind, n in result["counts"].items())
    return f"{UNEXPLAINED}: {counts} (difference SHA-256 {result['difference_sha256']})"


def _coverage(stores: tuple) -> list[Finding]:
    """Each table of each store has a comparison: a table with none is not left out in silence."""
    found = []
    for side, store in zip(("in use", "rebuilt"), stores, strict=True):
        tables = _tables(store)
        for table in sorted(tables - set(TABLES)):
            text = f"NOT CHECKED: the table is in the store {side}, and no comparison knows it"
            found.append(Finding(AREA, table, FAIL, text))
        for table in sorted(set(TABLES) - tables):
            text = f"INCOMPLETE: the table is absent in the store {side}"
            found.append(Finding(AREA, table, FAIL, text))
        for table in sorted(set(TABLES) & tables - usable(store)):
            text = f"INCOMPLETE: the table has other columns in the store {side}"
            found.append(Finding(AREA, table, FAIL, text))
    return found


def _tables(store: sqlite3.Connection) -> set[str]:
    return {name for name, (kind, _) in objects(store).items() if kind == "table"}


def member_line(key: tuple) -> bytes:
    """Return the canonical line of one member: JSON gives each float as its shortest exact text."""
    return (json.dumps(list(key)) + "\n").encode()


def event_names(store: sqlite3.Connection) -> tuple[dict[int, str], dict[int, str]]:
    """Return the name of each event id and of each joined id: the SHA-256 of its members.

    The members come in key sequence, thus each name is the same for the same set of members.
    """
    events, joined = {}, {}
    for *key, event, issued in store.execute(MEMBERS):
        line = member_line(tuple(key))
        events.setdefault(event, hashlib.sha256()).update(line)
        joined.setdefault(issued, hashlib.sha256()).update(line)
    return (
        {number: digest.hexdigest() for number, digest in events.items()},
        {number: digest.hexdigest() for number, digest in joined.items()},
    )


def name_of(names: dict[int, str], number: int | None) -> str:
    """Return the name of an event id. An id with no member keeps its number, with a mark."""
    if number is None:
        return NO_EVENT
    return names.get(number, f"{NO_EVENT}: id {number}")


def detections(stores: tuple, names: tuple) -> tuple[dict, dict]:
    """Compare the detections and their memberships of two stores in one pass of each."""
    tallies = (Tally(), Tally())
    streams = [_detection_rows(store, side) for store, side in zip(stores, names, strict=True)]
    for key, *sides in merged(*streams, len(DETECTION_KEY)):
        found = [[(*row[:FIELDS], row[-1]) for row in side] for side in sides]
        pair(tallies[0], key, tuple(found), DETECTION_FIELDS)
        # A detection with no membership has no row in that table: a None level.
        joined = [[(*row[FIELDS:-1], None) for row in side if row[FIELDS + 1]] for side in sides]
        pair(tallies[1], key, tuple(joined), MEMBERSHIP_FIELDS)
    for side, store in enumerate(stores):  # A membership with no detection is not in the pass.
        for _ in range(store.execute(ORPHANS).fetchone()[0]):
            tallies[1].add(ONLY[side], {"key": None, "row": "a membership with no detection"})
    counts = [
        tuple(store.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for store in stores)
        for table in ("detections", "memberships")
    ]
    return tallies[0].result(counts[0]), tallies[1].result(counts[1])


def _detection_rows(store: sqlite3.Connection, names: tuple) -> Iterator[tuple]:
    """Give each detection with the names of its event and of its joined event, then its id."""
    for row in store.execute(DETECTIONS):
        *values, event, level, issued, number = row
        yield (*values, name_of(names[0], event), level, name_of(names[1], issued), number)
