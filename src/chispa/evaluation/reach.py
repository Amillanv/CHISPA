"""What the fires of a year reached: how far each fire went, and which kinds of asset it burned.

The question "what can a fire reach?" needs the answer of the past first. For each counted fire
that an alert saw first, this module measures the farthest pixel of the final mapped fire from
the detection that first matched it, and the kinds of asset in the cells of the fire. It is a
description of a year with a map: no model, and no field of the event record.
`docs/method.md` section 11.36 gives the rules and the result.
"""

from pathlib import Path

import numpy as np
from scipy import ndimage

from chispa import config, severity
from chispa.evaluation.run import prepare
from chispa.grid import layer_grid, pantanal_grid
from chispa.sources import buildings, landcover, osm, protected, settlements

Fields = dict[str, np.ndarray]
Cells = tuple[np.ndarray, np.ndarray]  # rows, columns
# Kilometres in one degree of latitude, and of longitude at the equator.
KM_NORTH, KM_EAST = 110.574, 111.32


def reach_tables(year: int, store_path: Path, raw_dir: Path) -> dict[str, list[dict]]:
    """Return the three tables of one year with a map: the distance, the assets, the near assets."""
    detections, pairs, fires, _ = prepare(year, store_path, raw_dir)
    numbers, lat, lon = first_matches(detections, pairs, fires)
    grid_numbers = np.load(store_path.parent / "fires" / f"{year}.npz")["numbers"]
    owner, rows, cols = fire_pixels(grid_numbers, numbers)
    del grid_numbers  # The grid of a year needs some GB of memory.
    grid = pantanal_grid()
    far = farthest_km(owner, (grid.lats()[rows], grid.lons()[cols]), (lat, lon))
    area = fires["area_ha"][numbers]
    held = asset_cells(raw_dir, year)
    fire_cells = (rows // config.LAYER_CELLS, cols // config.LAYER_CELLS)
    start = layer_grid().rows_cols(lat, lon)
    reached, inside = reach_of(held, owner, fire_cells, start)
    return {
        "reach_distance": distance_table(far, area),
        "reach_assets": asset_table(held, reached, inside, area),
        "reach_near": near_table(held, reached, inside, start),
    }


def first_matches(detections: Fields, pairs: tuple, fires: Fields) -> tuple[np.ndarray, ...]:
    """Return each counted fire with a match, and the place of the detection that matched it first.

    The first match has the earliest `available` time, as in `risk.seen_first`.
    """
    counted = fires["counted"][pairs[1]]
    position, fire = pairs[0][counted], pairs[1][counted]
    order = np.lexsort((detections["issued"][position], detections["available"][position], fire))
    numbers, starts = np.unique(fire[order], return_index=True)
    first = position[order][starts]
    return numbers, detections["lat"][first], detections["lon"][first]


def fire_pixels(grid_numbers: np.ndarray, numbers: np.ndarray) -> tuple[np.ndarray, ...]:
    """Return, for each pixel of the given fires, the index of its fire in `numbers`, its row and
    its column on the scar grid."""
    rows, cols = np.nonzero(grid_numbers)
    index = np.full(int(grid_numbers.max()) + 1, -1)
    index[numbers] = np.arange(len(numbers))
    owner = index[grid_numbers[rows, cols]]
    keep = owner >= 0
    return owner[keep], rows[keep], cols[keep]


def farthest_km(owner: np.ndarray, pixels: tuple, starts: tuple) -> np.ndarray:
    """Return, for each fire, the distance from its first match to its farthest pixel, in km.

    `pixels` and `starts` are latitudes and longitudes. A fire with no pixel has no value (NaN).
    """
    start_lat, start_lon = starts[0][owner], starts[1][owner]
    north = (pixels[0] - start_lat) * KM_NORTH
    east = (pixels[1] - start_lon) * KM_EAST * np.cos(np.deg2rad(start_lat))
    far = np.full(len(starts[0]), -np.inf)
    np.maximum.at(far, owner, np.hypot(north, east))
    return np.where(np.isfinite(far), far, np.nan)


def cell_km() -> tuple[float, float]:
    """Return the height and the width of a cell of the layer grid in km, at the mean latitude."""
    grid = layer_grid()
    lat = np.deg2rad(grid.lats().mean())
    return grid.pixel_deg * KM_NORTH, grid.pixel_deg * KM_EAST * float(np.cos(lat))


def size_classes() -> list[tuple[float, float]]:
    """Return the lower and the upper limit of each size class, in hectares."""
    limits = (*config.REACH_SIZE_CLASSES_HA, np.inf)
    return list(zip(limits[:-1], limits[1:], strict=True))


def distance_table(far_km: np.ndarray, area_ha: np.ndarray) -> list[dict]:
    """Return, for each size class, how far the fires went from their first match.

    The radius is that of a circle with the area of the fire. A fire that is a circle, with its
    first match at the centre, has a farthest distance of one radius. A fire with no pixel in
    the map has no distance: it is not in the table.
    """
    table = []
    for low, high in size_classes():
        chosen = (area_ha >= low) & (area_ha < high) & ~np.isnan(far_km)
        far = far_km[chosen]
        radius_km = np.sqrt(area_ha[chosen] * 1e4 / np.pi) / 1000
        some = bool(chosen.any())
        table.append(
            {
                "from_ha": low,
                "fires": int(chosen.sum()),
                "farthest_km_median": round(float(np.median(far)), 2) if some else None,
                "farthest_km_p90": round(float(np.quantile(far, 0.9)), 2) if some else None,
                "farthest_to_radius_median": (
                    round(float(np.median(far / radius_km)), 2) if some else None
                ),
            }
        )
    return table


def asset_cells(raw_dir: Path, year: int) -> dict[str, np.ndarray]:
    """Return each kind of asset as the cells of the layer grid that hold it."""
    people = settlements.read(raw_dir)
    count = buildings.read(raw_dir)
    areas, _ = protected.read(raw_dir)
    cover = landcover.read_year(severity.cover_year(year), raw_dir)
    held = {f"people_{least:g}": people >= least for least in config.REACH_PEOPLE_MIN}
    held |= {kind: ids > 0 for kind, ids in areas.items()}
    held |= {group: np.isin(cover, config.COVER_GROUPS[group]) for group in config.REACH_COVER}
    held |= {f"buildings_{least}": count >= least for least in config.REACH_BUILDINGS_MIN}
    return held | osm.read(raw_dir, layer_grid())


def reach_of(held: dict, owner: np.ndarray, fire_cells: Cells, start: Cells) -> tuple[dict, dict]:
    """Return, for each kind, which fires reached it and which fires started in it.

    A fire reached a kind if one of its pixels is in a cell of that kind. It started in it if the
    cell of its first match is such a cell.
    """
    grid, count = layer_grid(), len(start[0])
    rows, cols = np.clip(start[0], 0, grid.height - 1), np.clip(start[1], 0, grid.width - 1)
    reached = {
        kind: np.bincount(owner, cells[fire_cells], minlength=count) > 0
        for kind, cells in held.items()
    }
    inside = {kind: cells[rows, cols] for kind, cells in held.items()}
    return reached, inside


def asset_table(held: dict, reached: dict, inside: dict, area_ha: np.ndarray) -> list[dict]:
    """Return, for each kind of asset, the fires that started in it and that reached it.

    "From outside" is a fire that reached the kind and did not start in it.
    """
    table = []
    for kind, cells in held.items():
        outside = reached[kind] & ~inside[kind]
        row = {
            "asset": kind,
            "cells": int(cells.sum()),
            "fires": len(area_ha),
            "started_in": int(inside[kind].sum()),
            "reached": int(reached[kind].sum()),
            "from_outside": int(outside.sum()),
        }
        for low, high in size_classes():
            chosen = (area_ha >= low) & (area_ha < high)
            row[f"from_outside_{low:g}_ha"] = int((outside & chosen).sum())
        table.append(row)
    return table


def near_table(held: dict, reached: dict, inside: dict, start: Cells) -> list[dict]:
    """Return, for each kind, the fires that started near it and how many of them reached it.

    The distance is from the cell of the first match to the nearest cell of the kind. Only the
    fires that did not start in the kind count.
    """
    grid = layer_grid()
    rows, cols = np.clip(start[0], 0, grid.height - 1), np.clip(start[1], 0, grid.width - 1)
    table = []
    for kind, cells in held.items():
        distance = np.full(len(rows), np.inf)
        if cells.any():
            distance = ndimage.distance_transform_edt(~cells, sampling=cell_km())[rows, cols]
        row = {"asset": kind}
        for km in config.REACH_NEAR_KM:
            near = (distance <= km) & ~inside[kind]
            row[f"within_{km:g}_km"] = int(near.sum())
            row[f"within_{km:g}_km_reached"] = int((near & reached[kind]).sum())
        table.append(row)
    return table
