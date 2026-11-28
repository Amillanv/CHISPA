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


# A grid of 2 by 2 cells of 1 degree: row 0 is from latitude 1 to 2, column 0 from longitude 0 to 1.
UNIT_GRID = Grid(west=0.0, north=2.0, pixel_deg=1.0, width=2, height=2)


def test_a_line_marks_a_cell_that_it_crosses_only_at_a_corner():
    # The review case: the line crosses latitude 1 at longitude 0.99, then longitude 1 at
    # latitude 1.01. It is in the cell of row 0 and column 0 for a short distance.
    rows, cols = osm.crossed_cells(np.array([[0.90, 0.89], [1.10, 1.09]]), UNIT_GRID)
    assert set(zip(rows.tolist(), cols.tolist(), strict=True)) == {(1, 0), (0, 0), (0, 1)}


def test_a_line_that_only_touches_a_corner_does_not_mark_the_cells_at_that_corner():
    rows, cols = osm.crossed_cells(np.array([[0.5, 0.5], [1.5, 1.5]]), UNIT_GRID)
    assert set(zip(rows.tolist(), cols.tolist(), strict=True)) == {(1, 0), (0, 1)}


def test_a_node_and_the_centre_of_an_area_give_one_point_each():
    airstrips = json.loads((SAMPLES / "airstrips.json").read_text())["elements"]
    assert osm.points(airstrips).tolist() == [
        [-21.2731991, -57.9241982],
        [-20.1324457, -56.3711085],
    ]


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
