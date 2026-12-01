"""An independent reader of the mapped fires of a year: what the raw maps say of each fire pixel.

It reads the burn scar tiles, the burn day files and the biome border with NumPy and the module
json, not with the modules of `sources/` or `fusion/`. A grid is (west, north, pixel size in
degrees, width, height), with row 0 at the north edge; the caller gives it. For each number of a
fire grid it gives the pixel count, the area, the months and the burn days, by rule 1 of
`docs/method.md` 11.3: a burned pixel gets the burn day of its cell in the map month, or in a month
before it. The groups of cells (rules 2 and 3) are not here: a check of them is a second
implementation of the fire rules.
"""

import json
import re
from pathlib import Path

import numpy as np

# The metres of one degree of longitude at the equator and of one degree of latitude.
M_PER_DEG_LON, M_PER_DEG_LAT = 111_320, 110_574
TILE = re.compile(r"r(\d+)_c(\d+)\.npz")
NO_DAY = 999  # Above each day of a year: the first day of a fire with no burn day.


def scar_months(folder: Path, shape: tuple[int, int]) -> tuple[np.ndarray, int]:
    """Join the scar tiles of a year into one grid of map months (0 for no burn). Return it and
    the count of pixels that no tile or two tiles cover, with each pixel of a tile that goes past
    the edge of the grid: such a tile is not used."""
    months, cover, outside = np.zeros(shape, np.uint8), np.zeros(shape, np.uint8), 0
    for path in sorted(folder.glob("r*_c*.npz")):
        row, col = (int(text) for text in TILE.fullmatch(path.name).groups())
        with np.load(path, allow_pickle=False) as tile:
            month = tile["month"]
        height, width = month.shape
        if row + height > shape[0] or col + width > shape[1]:
            outside += month.size
            continue
        months[row : row + height, col : col + width] = month
        cover[row : row + height, col : col + width] += 1
    return months, int(np.count_nonzero(cover != 1)) + outside


def burn_days(folder: Path, shape: tuple[int, int]) -> tuple[np.ndarray, list[int]]:
    """Return the burn days of a year, one layer for each month (0 for no burn), and the months
    with no file."""
    layers, absent = [], []
    for month in range(1, 13):
        path = folder / f"{month:02d}.npz"
        if path.is_file():
            with np.load(path, allow_pickle=False) as data:
                layers.append(np.asarray(data["day"]))
        else:
            layers.append(np.zeros(shape, np.uint16))
            absent.append(month)
    return np.stack(layers), absent


def centres(rows: np.ndarray, cols: np.ndarray, grid: tuple) -> tuple[np.ndarray, np.ndarray]:
    """Return the latitude and the longitude of the centre of each pixel."""
    west, north, pixel = grid[:3]
    return north - (rows + 0.5) * pixel, west + (cols + 0.5) * pixel


def measures(numbers: np.ndarray, months: np.ndarray, days: np.ndarray, grids: tuple) -> dict:
    """Return, for each fire number (the index), its pixels, its area in hectares, its lowest and
    highest map month, its first and last burn day, and its pixels that are not burned.

    `grids` is (the fire grid, the burn day grid, the months before the map month)."""
    fine, coarse, back = grids
    rows, cols = np.nonzero(numbers)
    fire, month = numbers[rows, cols].astype(np.int64), months[rows, cols].astype(np.int64)
    size = int(fire.max(initial=0)) + 1
    lats, lons = centres(rows, cols, fine)
    area = pixel_area(lats, fine[2])
    day = pixel_days(lats, lons, month, days, (coarse, back))
    found = {"pixels": np.bincount(fire, minlength=size)}
    found["area_ha"] = np.bincount(fire, weights=area, minlength=size)
    found["not_burned"] = np.bincount(fire[month == 0], minlength=size)
    for name, start, step in (("month_low", 99, np.minimum), ("month_high", 0, np.maximum)):
        found[name] = np.full(size, start)
        step.at(found[name], fire, month)
    dated = day > 0
    found["first_day"], found["last_day"] = np.full(size, NO_DAY), np.zeros(size, np.int64)
    np.minimum.at(found["first_day"], fire[dated], day[dated])
    np.maximum.at(found["last_day"], fire[dated], day[dated])
    return found


def pixel_days(lats, lons, month: np.ndarray, days: np.ndarray, rule: tuple) -> np.ndarray:
    """Return the burn day of each pixel: the day of its cell in its map month, or in a month
    before it if that month has none (0 for no day). `rule` is (the burn day grid, the months)."""
    grid, back = rule
    rows, cols, inside = burn_cells(lats, lons, grid)
    day = np.zeros(len(month), np.int64)
    for before in range(back + 1):
        layer = month - 1 - before
        usable = inside & (day == 0) & (layer >= 0)
        day[usable] = days[layer[usable], rows[usable], cols[usable]]
    return day


def burn_cells(lats: np.ndarray, lons: np.ndarray, grid: tuple) -> tuple[np.ndarray, ...]:
    """Return the row and the column of the burn day cell of each point, and True for a point in
    the grid."""
    west, north, pixel, width, height = grid
    rows = np.floor((north - lats) / pixel).astype(np.int64)
    cols = np.floor((lons - west) / pixel).astype(np.int64)
    return rows, cols, (rows >= 0) & (rows < height) & (cols >= 0) & (cols < width)


def pixel_area(lats: np.ndarray, pixel: float) -> np.ndarray:
    """Return the area of each pixel in hectares: it gets smaller away from the equator."""
    return (pixel * M_PER_DEG_LON * np.cos(np.deg2rad(lats))) * (pixel * M_PER_DEG_LAT) / 1e4


def read_border(path: Path) -> list[np.ndarray]:
    """Return each ring of the border as an array of (lon, lat) points, from the GeoJSON file."""
    geometry = json.loads(path.read_text(encoding="utf-8"))["features"][0]["geometry"]
    polygons = geometry["coordinates"]
    polygons = polygons if geometry["type"] == "MultiPolygon" else [polygons]
    return [np.asarray(ring, dtype=float)[:, :2] for polygon in polygons for ring in polygon]


def in_border(lats: np.ndarray, lons: np.ndarray, rings: list[np.ndarray]) -> np.ndarray:
    """Return True for each point in the border: an odd count of edges east of it on its
    latitude. A hole is a ring, thus it adds two crossings and stays out."""
    inside = np.zeros(len(lats), bool)
    for ring in rings:
        x1, y1, x2, y2 = ring[:-1, 0], ring[:-1, 1], ring[1:, 0], ring[1:, 1]
        for start in range(0, len(lats), 200):  # 200 points at a time: a small matrix.
            lat, lon = lats[start : start + 200, None], lons[start : start + 200, None]
            crosses = (y1 <= lat) != (y2 <= lat)
            with np.errstate(divide="ignore", invalid="ignore"):
                east = x1 + (lat - y1) * (x2 - x1) / (y2 - y1)
            odd = np.count_nonzero(crosses & (lon < east), axis=1) % 2 == 1
            inside[start : start + 200] ^= odd
    return inside
