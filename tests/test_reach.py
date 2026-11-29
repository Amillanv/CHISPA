"""Tests of the measure of what fires reached, with cases small enough for paper."""

import numpy as np

from chispa.evaluation import reach
from chispa.grid import Grid

# A layer grid of 4 by 4 cells of 0.01 degree at the equator. Row 0 is the north edge.
GRID = Grid(west=0.0, north=0.04, pixel_deg=0.01, width=4, height=4)


def test_first_match_is_the_detection_that_was_available_first():
    detections = {
        "lat": np.array([1.0, 2.0, 3.0]),
        "lon": np.array([10.0, 20.0, 30.0]),
        "available": np.array([300, 100, 200]),
        "issued": np.array([1, 2, 3]),
    }
    # Detection 0 and 1 match fire 1, detection 2 matches fire 2. Fire 3 is not counted.
    pairs = (np.array([0, 1, 2, 2]), np.array([1, 1, 2, 3]))
    fires = {"counted": np.array([False, True, True, False])}
    numbers, lat, lon = reach.first_matches(detections, pairs, fires)
    assert numbers.tolist() == [1, 2]
    assert lat.tolist() == [2.0, 3.0] and lon.tolist() == [20.0, 30.0]


def test_pixels_of_other_fires_do_not_count():
    numbers = np.array([[0, 5, 5], [7, 0, 9]])
    owner, rows, cols = reach.fire_pixels(numbers, np.array([9, 5]))
    assert sorted(zip(owner.tolist(), rows.tolist(), cols.tolist(), strict=True)) == [
        (0, 1, 2),
        (1, 0, 1),
        (1, 0, 2),
    ]


def test_farthest_pixel_is_the_largest_distance_of_each_fire():
    # Fire 0 starts at (0, 0): its pixels are 0.01 degree north and 0.02 degree east.
    # Fire 1 has no pixel.
    owner = np.array([0, 0])
    pixels = (np.array([0.01, 0.0]), np.array([0.0, 0.02]))
    far = reach.farthest_km(owner, pixels, (np.array([0.0, 5.0]), np.array([0.0, 5.0])))
    assert far[0].round(3) == 2.226 and np.isnan(far[1])  # 0.02 * 111.32 km


def test_distance_table_compares_the_farthest_pixel_with_the_radius(monkeypatch):
    monkeypatch.setattr("chispa.config.REACH_SIZE_CLASSES_HA", (10.0, 1000.0))
    # A fire of 314.16 hectares is a circle of radius 1 km.
    # The fourth fire has no pixel in the map: it has no distance, and it is not in the table.
    far, area = np.array([1.0, 3.0, 9.0, np.nan]), np.array([314.16, 314.16, 5000.0, 314.16])
    small, large = reach.distance_table(far, area)
    assert (small["fires"], small["farthest_km_median"]) == (2, 2.0)
    assert small["farthest_to_radius_median"] == 2.0
    assert (large["from_ha"], large["fires"], large["farthest_km_median"]) == (1000.0, 1, 9.0)


def assets_and_fires(monkeypatch):
    """Two kinds on the grid, and three fires that start in the cells of row 3."""
    monkeypatch.setattr("chispa.evaluation.reach.layer_grid", lambda: GRID)
    monkeypatch.setattr("chispa.reach.layer_grid", lambda: GRID)
    road, park = np.zeros((4, 4), dtype=bool), np.zeros((4, 4), dtype=bool)
    road[0, :] = True  # The north row.
    park[3, 3] = True  # The south-east cell.
    # Fire 0 starts in cell (3, 0) and burns to row 0. Fire 1 starts in the park and stays there.
    # Fire 2 starts in cell (3, 2), next to the park, and does not reach it.
    owner = np.array([0, 0, 0, 1, 2])
    fire_cells = (np.array([3, 1, 0, 3, 3]), np.array([0, 0, 0, 3, 2]))
    start = (np.array([3, 3, 3]), np.array([0, 3, 2]))
    held = {"road": road, "park": park}
    return held, reach.reach_of(held, owner, fire_cells, start), start


def test_fire_reached_a_kind_from_outside_or_started_in_it(monkeypatch):
    monkeypatch.setattr("chispa.config.REACH_SIZE_CLASSES_HA", (10.0, 1000.0))
    held, (reached, inside), _ = assets_and_fires(monkeypatch)
    road, park = reach.asset_table(held, reached, inside, np.array([2000.0, 50.0, 50.0]))
    assert (road["cells"], road["started_in"], road["reached"], road["from_outside"]) == (
        4,
        0,
        1,
        1,
    )
    assert (road["from_outside_10_ha"], road["from_outside_1000_ha"]) == (0, 1)
    assert (park["started_in"], park["reached"], park["from_outside"]) == (1, 1, 0)


def test_near_table_counts_the_fires_that_started_near_a_kind(monkeypatch):
    monkeypatch.setattr("chispa.config.REACH_NEAR_KM", (1.2, 4.0))
    held, (reached, inside), start = assets_and_fires(monkeypatch)
    road, park = reach.near_table(held, reached, inside, start)
    # The cells of row 3 are three cells (3.3 km) from the road. Fire 0 reached it.
    assert (road["within_1.2_km"], road["within_4_km"], road["within_4_km_reached"]) == (0, 3, 1)
    # Fire 2 is one cell (1.1 km) from the park and did not reach it. Fire 1 started in it.
    assert (park["within_1.2_km"], park["within_1.2_km_reached"]) == (1, 0)
    assert park["within_4_km"] == 2
