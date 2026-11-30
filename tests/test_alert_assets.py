"""Tests of the assets near an alert, with cases small enough for paper."""

from pathlib import Path

import numpy as np
import pytest

from chispa import config
from chispa.grid import Grid
from chispa.inputs import alert_assets

# A layer grid of 4 by 4 cells of 0.01 degree at the equator. Row 0 is the north edge.
GRID = Grid(west=0.0, north=0.04, pixel_deg=0.01, width=4, height=4)


def test_a_group_with_no_cell_stops_with_a_message(monkeypatch):
    monkeypatch.setattr(config, "REACH_GROUPS", {"buildings": ("buildings_1",)})
    empty = {"buildings_1": np.zeros((4, 4), dtype=bool)}
    monkeypatch.setattr(alert_assets, "asset_cells", lambda raw_dir, year: empty)
    with pytest.raises(RuntimeError, match="buildings has no cell"):
        alert_assets.group_cells(Path("raw"), 2023)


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
    # The inputs of the row say "zone" and "near".
    assert alert_assets.values({"buildings": facts[1]}) == {
        "buildings_zone_km_log": np.log1p(facts[1]["km"]),
        "buildings_cells_near_log": 0.0,
    }
