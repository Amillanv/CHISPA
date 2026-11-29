"""Tests of the rows of the chance to come to an asset and of the facts of a place, with cases
small enough for paper."""

from pathlib import Path

import numpy as np
import pytest

from chispa import config, reach
from chispa.evaluation import reach_rows
from chispa.grid import Grid
from chispa.inputs import alert_assets

# A layer grid of 4 by 4 cells of 0.01 degree at the equator. Row 0 is the north edge.
GRID = Grid(west=0.0, north=0.04, pixel_deg=0.01, width=4, height=4)
GROUPS = tuple(config.REACH_GROUPS)


def test_the_first_viirs_pixel_of_the_fire_in_the_zone_gives_the_hours(monkeypatch):
    monkeypatch.setattr(reach_rows, "layer_grid", lambda: GRID)
    zone = np.zeros((4, 4), dtype=bool)
    zone[1, 1] = True
    hour = 3600.0
    detections = {
        "family": np.array(["viirs", "viirs", "abi", "viirs"]),
        # Detections 0 to 2 are in cell (1, 1). Detection 3 is in cell (3, 3), out of the zone.
        "lat": np.array([0.025, 0.025, 0.025, 0.005]),
        "lon": np.array([0.015, 0.015, 0.015, 0.035]),
        "observed": np.array([11 * hour, 31 * hour, 2 * hour, hour]),
    }
    pairs = (np.array([0, 1, 2, 3]), np.array([1, 1, 1, 1]))
    rows = [{"alert": 7, "at": hour}, {"alert": 8, "at": hour}]  # Alert 7 saw fire 1 first.
    hours = reach_rows.arrival_hours(rows, (detections, pairs), {1: 7}, {"buildings": zone})
    # The GOES pixel at 1 hour is not VIIRS. The first VIIRS pixel in the zone is 10 hours later.
    assert hours["buildings"].tolist() == [10.0, np.inf]


def test_a_match_goes_to_the_row_of_the_alert_that_saw_its_fire_first():
    rows = [{"alert": 20240000005}, {"alert": 20240000002}]
    first = {1: 20240000002, 2: 20240000005, 3: 99}
    found = reach_rows.row_of_match(rows, np.array([1, 2, 3, 4]), first)
    # Alert 99 has no row, and fire 4 is not a counted fire.
    assert found.tolist() == [1, 0, -1, -1]


def test_each_answer_is_in_one_band_of_hours():
    hours = (-1.0, 0.0, 12.0, 12.5, 200.0, np.inf)
    rows = [
        {"at_group": dict.fromkeys(GROUPS, False)} | {"hours": dict.fromkeys(GROUPS, h)}
        for h in hours
    ]
    rows.append({"at_group": dict.fromkeys(GROUPS, True), "hours": dict.fromkeys(GROUPS, 5.0)})
    entry = reach_rows.arrival_table(rows)[0]
    assert (entry["rows"], entry["came"], entry["before_moment"]) == (6, 5, 1)
    assert entry["from_0_to_12_h"] == 2 and entry["from_12_to_24_h"] == 1
    assert entry["from_24_to_72_h"] == 0 and entry["after_168_h"] == 1


def test_a_group_with_no_cell_stops_with_a_message(monkeypatch):
    monkeypatch.setattr(config, "REACH_GROUPS", {"buildings": ("buildings_1",)})
    empty = {"buildings_1": np.zeros((4, 4), dtype=bool)}
    monkeypatch.setattr(alert_assets, "asset_cells", lambda raw_dir, year: empty)
    with pytest.raises(RuntimeError, match="buildings has no cell"):
        alert_assets.group_cells(Path("raw"), 2023)


def test_an_alert_needs_each_hour_of_its_questions_in_its_year(monkeypatch):
    # 2023-12-25 00:00 UTC is 168 hours before the end of 2023: the January pixels are absent.
    last = 1_703_462_400.0
    rows = {reach_rows.FIRST: [{"at": last}, {"at": last + 3600.0}]}
    monkeypatch.setattr(reach_rows, "year_rows", lambda year, store, raw: (rows, "matched"))
    found, _, _ = reach_rows.matched_rows(2023, Path("store"), Path("raw"))
    assert [row["at"] for row in found[reach_rows.FIRST]] == [last]


def test_an_alert_with_a_detection_in_the_zone_is_at_the_group(monkeypatch):
    monkeypatch.setattr(config, "REACH_COUNT_CELLS", 3)
    buildings = np.zeros((4, 4), dtype=bool)
    buildings[0, 3] = True  # North-east corner. The zone is rows 0 and 1, columns 2 and 3.
    groups = alert_assets.groups_of({"buildings": buildings}, GRID)
    corner = np.array([0.005])  # The centre of the south-west cell (3, 0).
    # Three alerts. The first has its mean place in cell (2, 1) and a detection in cell (1, 2).
    own = [
        (np.array([0.005, 0.025]), np.array([0.005, 0.025])),
        (corner, corner),
        (np.array([0.035]), np.array([0.035])),
    ]
    facts = [alert_assets.facts(groups, lat, lon)["buildings"] for lat, lon in own]
    assert [one["detections_in_zone"] for one in facts] == [1, 0, 1]
    assert [one["at_group"] for one in facts] == [True, False, True]
    # From cell (3, 0) to cell (1, 2): 2 cells north of 1.10574 km and 2 cells east of 1.1132 km.
    assert np.isclose(facts[1]["km"], np.hypot(2 * 1.10574, 2 * 1.1132), atol=1e-4)
    north_east = np.degrees(np.arctan2(1.1132, 1.10574))
    assert np.isclose(facts[1]["direction_deg"], north_east, atol=0.01)
    assert facts[2]["km"] == 0 and facts[2]["direction_deg"] is None
    # Only the third alert has the building cell in the square of 3 cells around its place.
    assert [one["cells"] for one in facts] == [0, 0, 1]
    # The inputs of the row say "zone" and "near". The trees keep the names that they learned.
    assert alert_assets.values({"buildings": facts[1]}) == {
        "buildings_zone_km_log": np.log1p(facts[1]["km"]),
        "buildings_cells_near_log": 0.0,
    }
    assert list(reach.asset_inputs({"buildings": facts[2]}, "buildings").values()) == [
        0.0,
        float(np.log1p(np.float32(1))),
    ]
