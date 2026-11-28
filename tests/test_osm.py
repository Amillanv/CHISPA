"""Tests of the OpenStreetMap source, with small real answers of the Overpass API.

The samples are parts of the answers of 2026-11-28: one road with 4 points near the Paraguay
River, one airstrip node and one airstrip area with its centre.
"""

import json
from pathlib import Path

import numpy as np
import pytest
from scipy import ndimage

from chispa.grid import Grid
from chispa.sources import osm

SAMPLES = Path(__file__).parent / "samples" / "osm"
# A grid of cells of 0.001 degree over the road of the sample.
ROAD_GRID = Grid(west=-57.707, north=-16.069, pixel_deg=0.001, width=4, height=6)


def raw_dir_with(tmp_path: Path, cut_short: str | None = None) -> Path:
    """Return a raw folder with an answer for each kind: the road for a line, else the airstrips.

    The kind `cut_short` gets the remark of an answer that the server did not complete.
    """
    folder = tmp_path / "osm"
    folder.mkdir()
    for kind, (_, form) in osm.KINDS.items():
        sample = "main_roads" if form == "geom" else "airstrips"
        answer = json.loads((SAMPLES / f"{sample}.json").read_text())
        if kind == cut_short:
            answer["remark"] = (
                "runtime error: Query timed out in query at line 1 after 901 seconds."
            )
        (folder / f"{kind}.json").write_text(json.dumps(answer))
    return tmp_path


def test_a_line_gets_points_with_no_gap_larger_than_the_step():
    road = json.loads((SAMPLES / "main_roads.json").read_text())["elements"]
    points = osm.positions(road, step_deg=0.0005)
    assert np.abs(np.diff(points, axis=0)).max() <= 0.0005 + 1e-12
    assert points[0].tolist() == [-16.0737271, -57.7037984]
    assert points[-1].tolist() == [-16.0700874, -57.7063519]


def test_a_node_and_the_centre_of_an_area_give_one_point_each():
    airstrips = json.loads((SAMPLES / "airstrips.json").read_text())["elements"]
    points = osm.positions(airstrips, step_deg=0.001)
    assert points.tolist() == [[-21.2731991, -57.9241982], [-20.1324457, -56.3711085]]


def test_a_road_marks_a_chain_of_cells_with_no_hole(tmp_path):
    cells = osm.read(raw_dir_with(tmp_path), ROAD_GRID)
    road = cells["main_roads"]
    # The road goes 0.0036 degree north and 0.0026 degree west: 4 rows or more, 3 columns or more.
    assert road.sum() >= 4
    _, groups = ndimage.label(road, structure=np.ones((3, 3)))
    assert groups == 1
    # The airstrips are far from this grid: a point off the grid does not count.
    assert not cells["airstrips"].any()


def test_an_answer_that_the_server_cut_short_stops_the_read(tmp_path):
    with pytest.raises(RuntimeError, match="lodges is not complete"):
        osm.read(raw_dir_with(tmp_path, cut_short="lodges"), ROAD_GRID)
