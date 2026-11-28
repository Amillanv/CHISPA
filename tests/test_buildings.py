"""Tests of the building counts: the tiles of the download go to their place in the grid."""

import numpy as np

from chispa.grid import Grid
from chispa.sources import buildings

# A grid of 7 columns and 5 rows. Tiles of 3 cells give partial tiles at the east and south edges.
GRID = Grid(west=0.0, north=0.05, pixel_deg=0.01, width=7, height=5)


def test_each_tile_goes_to_its_rows_and_columns(tmp_path, monkeypatch):
    monkeypatch.setattr("chispa.config.BUILDINGS_TILE_PX", 3)
    monkeypatch.setattr(buildings.ee, "Initialize", lambda project: None)
    asked = []

    def tile(grid: Grid, start: tuple[int, int], size: tuple[int, int]) -> np.ndarray:
        # The value of a cell says its row and its column: 100 times the row, plus the column.
        (row, col), (width, height) = start, size
        asked.append((start, size))
        return 100 * (row + np.arange(height))[:, None] + (col + np.arange(width))[None, :]

    monkeypatch.setattr(buildings, "_tile", tile)
    buildings.download("project", tmp_path, GRID)
    counts = buildings.read(tmp_path)
    assert counts.tolist() == (100 * np.arange(5)[:, None] + np.arange(7)[None, :]).tolist()
    # The tile at the south-east corner has 1 column and 2 rows: (width, height).
    assert ((3, 6), (1, 2)) in asked
