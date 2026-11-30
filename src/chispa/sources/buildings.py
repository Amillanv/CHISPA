"""The number of buildings in each cell of the layer grid, from Google Open Buildings.

A fire can reach a house, a ranch or a lodge that the map of people does not show. Open Buildings
is a map of the outlines of buildings that a model found in satellite images (`docs/sources.md`
section 8.23). We count the buildings with their centre in each cell. The measure of what fires
reached reads the counts (`evaluation/checks/reach.py`).
"""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import ee
import numpy as np

from chispa import config
from chispa.grid import Grid
from chispa.sources.earthengine import again, read_window

ASSET = "GOOGLE/Research/open-buildings/v3/polygons"


def download(project: str, raw_dir: Path, grid: Grid) -> list[Path]:
    """Save the number of buildings in each cell of the layer grid and return the path."""
    path = raw_dir / "buildings" / "buildings.npz"
    if path.exists():
        return [path]
    ee.Initialize(project=project)
    side = config.BUILDINGS_TILE_PX
    starts = [
        (row, col) for row in range(0, grid.height, side) for col in range(0, grid.width, side)
    ]
    counts = np.zeros((grid.height, grid.width), dtype=np.int32)

    def fill(start: tuple[int, int]) -> None:
        row, col = start
        size = (min(side, grid.width - col), min(side, grid.height - row))
        counts[row : row + size[1], col : col + size[0]] = again(lambda: _tile(grid, start, size))

    # Each tile is a separate request. Some requests at one time make the download quicker.
    with ThreadPoolExecutor(config.BUILDINGS_THREADS) as pool:
        list(pool.map(fill, starts))  # The list gets each result: an error stops the download.
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(path, buildings=counts)
    return [path]


def _tile(grid: Grid, start: tuple[int, int], size: tuple[int, int]) -> np.ndarray:
    """Return the number of buildings in each cell of one tile of the grid."""
    row, col = start
    west, north = grid.west + col * grid.pixel_deg, grid.north - row * grid.pixel_deg
    east, south = west + size[0] * grid.pixel_deg, north - size[1] * grid.pixel_deg
    # A request with no bounds before the centres did not end in 10 minutes for one small tile.
    found = ee.FeatureCollection(ASSET).filterBounds(
        ee.Geometry.Rectangle([west, south, east, north])
    )
    # One point for each building, at its centre: it counts in the one cell that holds it.
    centres = found.map(lambda building: ee.Feature(building.geometry().centroid(1), {"one": 1}))
    image = centres.reduceToImage(["one"], ee.Reducer.sum()).unmask(0).toInt32()
    tile = read_window(image, grid, start, size)
    return tile[tile.dtype.names[0]]


def read(raw_dir: Path) -> np.ndarray:
    """Return the number of buildings in each cell of the layer grid."""
    path = raw_dir / "buildings" / "buildings.npz"
    if not path.exists():
        raise RuntimeError("Run `chispa fetch buildings` first.")
    return np.load(path)["buildings"]
