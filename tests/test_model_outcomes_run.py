"""An end-to-end case of the check T1 of `chispa model-check` (`docs/method.md` 11.47): a store,
a fire grid, a border, a zone and a pool file that a person can calculate on paper. The grid of
the region has some hundred million cells, thus the test gives the check a box of 40 by 40 pixels.
"""

import csv
import json
import sqlite3
from datetime import datetime

import numpy as np
import pytest

from chispa import config
from chispa.trust import store_fires
from chispa.trust.model_check import model_outcomes
from chispa.trust.model_check.model_protocol import EXACT, FAIL, NOT_CHECKED, PASS, ProtocolError

FINE = (-57.0, -17.0, 0.001, 40, 40)  # West, north, pixel, width, height.
RULES = {"margin_m": 250, "day_margin": 7, "months_before": 1, "min_fire_ha": 10}
SPEC = {"years": [2024], "viirs": "viirs", "front_source": "firms", "front_hours": 24}
SPEC |= {"longest_hours": 168, "zone_cells": 1, "tolerance": 1e-9}
SPEC |= {"groups": {"buildings": [["b.npz", "buildings", 1]]}}
SPEC |= {"not_checked": {"hours_roads": "a group of lines"}}
ALERT = 2024 * config.EVENT_IDS_OF_A_YEAR + 1
# Detection 1 is out of the zone and available at 15:00. Detection 2 is in the zone at 03:00.
SEEN = [((5, 5), "2024-08-01T12:00:00+00:00", "2024-08-01T15:00:00+00:00")]
SEEN += [((25, 25), "2024-08-02T03:00:00+00:00", "2024-08-02T06:00:00+00:00")]


def write_store(path) -> None:
    db = sqlite3.connect(path)
    db.execute(
        "CREATE TABLE detections (id INTEGER, sensor_family TEXT, source TEXT, observed_at TEXT,"
        " available_at TEXT, lat REAL, lon REAL, footprint_m REAL)"
    )
    db.execute(
        "CREATE TABLE memberships (detection_id INTEGER, event_id INTEGER, issued_id INTEGER)"
    )
    db.execute("CREATE TABLE merges (at TEXT, absorbed_id INTEGER, into_id INTEGER)")
    db.execute(
        "CREATE TABLE fires (year INTEGER, number INTEGER, area_ha REAL, month INTEGER,"
        " first_burn_day INTEGER, last_burn_day INTEGER)"
    )
    db.execute("INSERT INTO fires VALUES (2024, 1, 50.0, 8, 213, 216)")  # 1 August is day 214.
    west, north, pixel = FINE[:3]
    for number, ((row, col), observed, available) in enumerate(SEEN, start=1):
        place = (north - (row + 0.5) * pixel, west + (col + 0.5) * pixel)
        values = (number, observed, available, *place)
        db.execute("INSERT INTO detections VALUES (?, 'viirs', 'firms', ?, ?, ?, ?, 375)", values)
        db.execute("INSERT INTO memberships VALUES (?, ?, ?)", (number, ALERT, ALERT))
    db.commit()
    db.close()


def write_pool(folder, row: dict) -> None:
    folder.mkdir(exist_ok=True)
    with (folder / "2024.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(row))
        writer.writeheader()
        writer.writerow(row)


@pytest.fixture
def world(tmp_path, monkeypatch) -> tuple:
    monkeypatch.setattr(store_fires, "grids", lambda: (FINE, FINE))
    (tmp_path / "raw" / "border").mkdir(parents=True)
    ring = [[-57.0, -17.04], [-56.96, -17.04], [-56.96, -17.0], [-57.0, -17.0], [-57.0, -17.04]]
    shape = {"features": [{"geometry": {"type": "Polygon", "coordinates": [ring]}}]}
    (tmp_path / "raw" / "border" / "pantanal.geojson").write_text(json.dumps(shape))
    buildings = np.zeros((4, 4), np.int32)  # The layer grid: 10 by 10 pixels in each cell.
    buildings[3, 3] = 2  # With one cell around it, the zone has the rows and the columns 2 and 3.
    np.savez(tmp_path / "raw" / "b.npz", buildings=buildings)
    numbers = np.zeros((40, 40), np.int32)
    numbers[:31, :31] = 1  # Fire 1 of 50 ha holds both detections.
    (tmp_path / "fires").mkdir()
    np.savez(tmp_path / "fires" / "2024.npz", numbers=numbers)
    write_store(tmp_path / "chispa.sqlite")
    first = datetime.fromisoformat(SEEN[0][2]).timestamp()
    row = {
        "year": 2024,
        "alert": ALERT,
        "moment_h": 0,
        "at": first + 1800,
        "first_available": first,
    }
    # At 30 minutes the alert has detection 1: fire 1 (50 ha), which it saw first. Its event has
    # a VIIRS pixel at its first detection. Detection 2 is in the zone 11.5 hours after the moment.
    row |= {"matched": 1, "size_ha": 50, "known": 0, "front_24h": 1, "hours_buildings": 11.5}
    return tmp_path, row | {"hours_roads": ""}


def check(world: tuple, row: dict, spec: dict = SPEC) -> dict:
    folder, _ = world
    write_pool(folder / "pool", row)
    protocol = {"outcomes": spec, "results": {"rules": RULES}}
    return model_outcomes.check(folder / "chispa.sqlite", folder / "pool", protocol)


def test_a_year_of_a_store_and_a_pool_passes_and_a_changed_outcome_fails(world):
    found = check(world, world[1])
    assert (found["2024"]["outcome"], found["2024"]["agreement"]) == (PASS, EXACT)
    assert found["2024"]["notes"][0] == "1 rows: 7 values compared"
    assert found["2024"]["notes"][2:] == [
        "2 detections of the events of the year in the region",
        "moment 0: at = first_available + 1800 s",
    ]
    assert found["all"]["outcome"] == NOT_CHECKED
    found = check(world, world[1] | {"size_ha": 49})
    assert found["2024"]["outcome"] == FAIL
    assert found["2024"]["failures"] == [
        f"size_ha: 1 rows differ: row {ALERT}/0: pool 49.0, second 50.0"
    ]


def test_the_front_column_and_the_hours_columns_come_from_the_protocol(world):
    with pytest.raises(ProtocolError, match="no column front_12h"):
        check(world, world[1], SPEC | {"front_hours": 12})
    found = check(world, world[1], SPEC | {"not_checked": {}})
    assert found["all"]["notes"] == [
        "not checked: hours_roads: the protocol gives no group and no reason"
    ]


def test_a_start_time_that_is_not_that_of_the_store_fails(world):
    # The store has the first detection of the alert available at 15:00. A pool row that starts an
    # hour later, with its moment and its front deadline one hour later, differs in both times.
    _, row = world
    later = {"first_available": row["first_available"] + 3600, "at": row["at"] + 3600}
    found = check(world, row | later)
    failures = found["2024"]["failures"]
    assert found["2024"]["outcome"] == FAIL
    assert [text.split(":")[0] for text in failures] == ["at", "first_available"]


def test_a_pool_with_no_column_or_no_row_of_a_year_never_stops_in_a_check(world):
    # A pool with no column `known` stops with the name of the column. A year with no pool row is
    # NOT CHECKED, and the check reads no store and no grid of that year.
    _, row = world
    with pytest.raises(ProtocolError, match="no column known"):
        check(world, {name: value for name, value in row.items() if name != "known"})
    (world[0] / "fires" / "2024.npz").unlink()
    found = check(world, row | {"year": 2023})
    assert found["2024"]["outcome"] == NOT_CHECKED
    assert found["2024"]["notes"] == ["not checked: 0 pool rows of the year, no value compared"]
