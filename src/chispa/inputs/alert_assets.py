"""The assets near an alert: buildings, roads, power lines and protected land.

`alert_inputs.py` makes the row of an alert at a moment. This module gives that row its facts
for each group of assets: the distance to the zone of the group, the direction to it, the
cells of the group near the alert, and whether the alert is at the group. It reads the cells
of each kind of asset from the files of the sources, and it makes the layers of each group one
time for a record. It imports no model.
`docs/method.md` sections 11.36 to 11.38 give the rules.
"""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy import ndimage

from chispa import config
from chispa.grid import Grid, layer_grid
from chispa.sources import buildings, landcover, osm, protected, settlements

# Kilometres in one degree of latitude, and of longitude at the equator.
KM_NORTH, KM_EAST = 110.574, 111.32


@dataclass(frozen=True)
class Group:
    """One group of assets on the layer grid: what the facts of an alert read."""

    zone: np.ndarray  # True for each cell of the group and for the cells around it.
    km: np.ndarray  # The distance from each cell to the nearest cell of the zone.
    nearest: tuple[np.ndarray, np.ndarray]  # The row and the column of that cell of the zone.
    cells: np.ndarray  # The number of cells of the group in the square around each cell.


@dataclass(frozen=True)
class Assets:
    """The groups of assets of a record, and the grid of their layers: the layer grid."""

    grid: Grid
    groups: dict[str, Group]


def cell_km(grid: Grid) -> tuple[float, float]:
    """Return the height and the width of a cell of a grid in km, at its mean latitude."""
    lat = np.deg2rad(grid.lats().mean())
    return grid.pixel_deg * KM_NORTH, grid.pixel_deg * KM_EAST * float(np.cos(lat))


def asset_cells(raw_dir: Path, cover_year: int) -> dict[str, np.ndarray]:
    """Return each kind of asset as the cells of the layer grid that hold it. The kinds of
    land cover are those of the map of one year."""
    people = settlements.read(raw_dir)
    count = buildings.read(raw_dir)
    areas, _ = protected.read(raw_dir)
    cover = landcover.read_year(cover_year, raw_dir)
    held = {f"people_{least:g}": people >= least for least in config.REACH_PEOPLE_MIN}
    held |= {kind: ids > 0 for kind, ids in areas.items()}
    held |= {group: np.isin(cover, config.COVER_GROUPS[group]) for group in config.REACH_COVER}
    held |= {f"buildings_{least}": count >= least for least in config.REACH_BUILDINGS_MIN}
    return held | osm.read(raw_dir, layer_grid())


def group_cells(raw_dir: Path, cover_year: int) -> dict[str, np.ndarray]:
    """Return the cells of the layer grid of each group of assets: the cells of its kinds.

    A group with no cell has no distance: the files of its kinds are not complete.
    """
    kinds = asset_cells(raw_dir, cover_year)
    cells = {
        group: np.logical_or.reduce([kinds[kind] for kind in names])
        for group, names in config.REACH_GROUPS.items()
    }
    for group, found in cells.items():
        if not found.any():
            names = ", ".join(config.REACH_GROUPS[group])
            raise RuntimeError(
                f"The group {group} has no cell. Do a check of the files of {names}."
            )
    return cells


def zone_of(cells: np.ndarray) -> np.ndarray:
    """Return the zone of a group: its cells and the cells around them."""
    square = np.ones((3, 3), dtype=bool)
    return ndimage.binary_dilation(cells, square, iterations=config.REACH_ZONE_CELLS)


def groups_of(cells: dict[str, np.ndarray], grid: Grid) -> Assets:
    """Return the layers that the facts of an alert read, from the cells of each group on a
    grid."""
    height, width = cell_km(grid)
    side, groups = config.REACH_COUNT_CELLS, {}
    for group, found in cells.items():
        zone = zone_of(found)
        far, nearest = ndimage.distance_transform_edt(
            ~zone, sampling=(height, width), return_indices=True
        )
        near = ndimage.uniform_filter(found.astype(np.float32), side, mode="constant")
        groups[group] = Group(zone, far, (nearest[0], nearest[1]), np.rint(near * side**2))
    return Assets(grid, groups)


def on_grid(grid: Grid, lat: np.ndarray, lon: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return the row and the column of each place on a grid, not out of the grid."""
    rows, cols = grid.rows_cols(lat, lon)
    return np.clip(rows, 0, grid.height - 1), np.clip(cols, 0, grid.width - 1)


def facts(assets: Assets, lat: np.ndarray, lon: np.ndarray) -> dict[str, dict]:
    """Return, for each group, the facts of one alert from the detections of its event at a
    moment.

    The place of the alert is the mean of its detections. The distance is from that place to
    the nearest cell of the zone, in km, and the direction to it is in degrees from north. An
    alert is at a group if its place or one of its detections is in the zone.
    """
    spot, own = on_grid(assets.grid, lat.mean(), lon.mean()), on_grid(assets.grid, lat, lon)
    height, width = cell_km(assets.grid)
    found = {}
    for group, one in assets.groups.items():
        km = float(one.km[spot])
        north = (spot[0] - one.nearest[0][spot]) * height
        east = (one.nearest[1][spot] - spot[1]) * width
        inside = int(one.zone[own].sum())
        found[group] = {
            "km": km,
            "direction_deg": float(np.degrees(np.arctan2(east, north)) % 360) if km > 0 else None,
            "cells": int(one.cells[spot]),
            "detections_in_zone": inside,
            "at_group": km == 0 or inside > 0,
        }
    return found


def values(found: dict[str, dict]) -> dict[str, float]:
    """Return the inputs of an alert from its facts of each group: the distance to the zone of
    the group and the cells of the group near the alert. The names say "zone" and "near": the
    inputs of the place of an alert have a distance to protected land that is not this one."""
    inputs = {}
    for group, of_group in found.items():
        inputs[f"{group}_zone_km_log"] = float(np.log1p(of_group["km"]))
        inputs[f"{group}_cells_near_log"] = float(np.log1p(of_group["cells"]))
    return inputs
