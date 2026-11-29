"""The facts of a place and the values of the chance that a fire comes to an asset.

The evaluation (`evaluation/reach_rows.py`) and the live answer (`reach_live.py`) use the
functions of this module: an alert of today gets its facts and its values from the same code as
an alert of a recorded year. For each group of assets, the facts of an alert are the distance to
the zone of the group, the direction to it, the cells of the group near the alert, and whether
the alert is at the group. It reads the cells of each kind of asset from the files of the sources.
It also saves and loads the trees of the live answer. It imports no module of the evaluation.
`docs/method.md` sections 11.36 to 11.38 give the rules.
"""

import os
import pickle
from pathlib import Path

import numpy as np
import sklearn
from scipy import ndimage

from chispa import config
from chispa.config_hash import config_hash
from chispa.grid import layer_grid
from chispa.inputs import alert_layers
from chispa.sources import buildings, landcover, osm, protected, settlements

# Kilometres in one degree of latitude, and of longitude at the equator.
KM_NORTH, KM_EAST = 110.574, 111.32
Places = tuple[np.ndarray, np.ndarray]  # Latitudes and longitudes.


def cell_km() -> tuple[float, float]:
    """Return the height and the width of a cell of the layer grid in km, at the mean latitude."""
    grid = layer_grid()
    lat = np.deg2rad(grid.lats().mean())
    return grid.pixel_deg * KM_NORTH, grid.pixel_deg * KM_EAST * float(np.cos(lat))


def asset_cells(raw_dir: Path, year: int) -> dict[str, np.ndarray]:
    """Return each kind of asset as the cells of the layer grid that hold it."""
    people = settlements.read(raw_dir)
    count = buildings.read(raw_dir)
    areas, _ = protected.read(raw_dir)
    cover = landcover.read_year(alert_layers.cover_year(year), raw_dir)
    held = {f"people_{least:g}": people >= least for least in config.REACH_PEOPLE_MIN}
    held |= {kind: ids > 0 for kind, ids in areas.items()}
    held |= {group: np.isin(cover, config.COVER_GROUPS[group]) for group in config.REACH_COVER}
    held |= {f"buildings_{least}": count >= least for least in config.REACH_BUILDINGS_MIN}
    return held | osm.read(raw_dir, layer_grid())


def group_cells(raw_dir: Path, year: int) -> dict[str, np.ndarray]:
    """Return the cells of the layer grid of each group of assets: the cells of its kinds.

    A group with no cell has no distance: the files of its kinds are not complete.
    """
    kinds = asset_cells(raw_dir, year)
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


def on_grid(lat: np.ndarray, lon: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return the row and the column of the layer grid of each place, in the grid."""
    grid = layer_grid()
    rows, cols = grid.rows_cols(lat, lon)
    return np.clip(rows, 0, grid.height - 1), np.clip(cols, 0, grid.width - 1)


def place_facts(cells: dict[str, np.ndarray], places: Places, own: list[Places]) -> dict:
    """Return, for each group and each alert, the facts of rules 3 and 5.

    `places` has the place of each alert: the mean of its detections at the moment. `own` has
    the detections of each alert at the moment. The distance is to the nearest cell of the zone,
    in km, and the direction to it is in degrees from north. An alert is at a group if its place
    or one of its detections is in the zone: the alert gives that as a fact.
    """
    spot = on_grid(*places)
    detections = [on_grid(*one) for one in own]
    height, width = cell_km()
    facts = {}
    for group, found in cells.items():
        zone = zone_of(found)
        far, nearest = ndimage.distance_transform_edt(
            ~zone, sampling=(height, width), return_indices=True
        )
        near = ndimage.uniform_filter(
            found.astype(np.float32), config.REACH_COUNT_CELLS, mode="constant"
        )
        km = far[spot]
        north, east = (spot[0] - nearest[0][spot]) * height, (nearest[1][spot] - spot[1]) * width
        inside = np.array([int(zone[one].sum()) for one in detections], dtype=np.int64)
        facts[group] = {
            "km": km,
            "direction_deg": np.where(km > 0, np.degrees(np.arctan2(east, north)) % 360, np.nan),
            "cells": np.rint(near * config.REACH_COUNT_CELLS**2)[spot],
            "detections_in_zone": inside,
            "at_group": (km == 0) | (inside > 0),
        }
    return facts


def asset_inputs(facts: dict, group: str) -> dict[str, np.ndarray]:
    """Return the two inputs of a group for each alert (rule 5): the distance and the cells near."""
    return {
        f"{group}_km_log": np.log1p(facts[group]["km"]),
        f"{group}_cells_log": np.log1p(facts[group]["cells"]),
    }


def tree_values(trees: dict[int, object], table: np.ndarray) -> dict[int, np.ndarray]:
    """Return the value of the trees of one group for each number of hours.

    A value for more hours is not smaller than the value for fewer hours (rule 9).
    """
    found, larger = {}, np.zeros(len(table))
    for hours in config.REACH_HOURS:
        larger = found[hours] = np.maximum(larger, trees[hours].predict_proba(table)[:, 1])
    return found


def models_mark() -> str:
    """Return the mark of saved trees: the configuration and the version of scikit-learn."""
    return f"{config_hash()}-{sklearn.__version__}"


def save_models(saved: dict) -> None:
    """Save the trees of the live answer, with the mark of now."""
    path = config.REACH_MODELS_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    # An update can load the file at the moment of a save: the name changes last. Two updates
    # can make the file at one time: each has its own part.
    part = path.with_name(f"{path.name}.{os.getpid()}.part")
    part.write_bytes(pickle.dumps(saved | {"mark": models_mark()}))
    part.replace(path)


def load_models() -> dict | None:
    """Return the saved trees. None: no file, or a file of other settings.

    `chispa update` makes the file (`reach_save.py`): some minutes.
    """
    path = config.REACH_MODELS_PATH
    if not path.exists():
        return None
    saved = pickle.loads(path.read_bytes())
    return saved if saved.get("mark") == models_mark() else None
