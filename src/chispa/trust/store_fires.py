"""The check of the mapped fires of the store against the raw maps: the ground truth.

For each year of the table `fires`, `independent/fires.py` reads the fire grid beside the store
(`fires/<year>.npz`), the burn scar tiles, the burn day files and the biome border. Each fire pixel
must be a burned pixel, the numbers of the grid must be the numbers of the table, and each fire
must have the pixels, the area, the month and the burn days that the maps give. A seeded sample of
pixels does the check of the biome border: a fire pixel is in it, and a burned pixel with no fire
is not. `docs/contributing.md` 14.6 gives the procedure. It reads files and the store only.
"""

import math
import sqlite3
from pathlib import Path

import numpy as np

from chispa import config
from chispa.trust.independent import fires
from chispa.trust.raw_manifest import FAIL, REVIEW, Finding

AREA = "sources"
SEED, SAMPLE = 20261201, 2000  # Fixed before the first run.
TABLE = "SELECT number, area_ha, month, first_burn_day, last_burn_day FROM fires WHERE year = ?"
NO_FILE = "months with no burn day file"


def grids() -> tuple[tuple, tuple]:
    """Return the fire grid and the burn day grid of the box: (west, north, pixel, width, height).
    The fire grid counts whole pixels of the MapBiomas grid from its origin (8.5): no resample."""
    west, south, east, north = config.PANTANAL_BOX
    origin_west, origin_north = config.SCAR_ORIGIN
    pixel = config.SCAR_PIXEL_DEG
    first_col = math.floor((west - origin_west) / pixel)
    first_row = math.floor((origin_north - north) / pixel)
    width = math.ceil((east - origin_west) / pixel) - first_col
    height = math.ceil((origin_north - south) / pixel) - first_row
    fine = (origin_west + first_col * pixel, origin_north - first_row * pixel, pixel, width, height)
    step = config.BURNDAY_PIXEL_DEG
    coarse = (west, north, step, round((east - west) / step), round((north - south) / step))
    return fine, coarse


def check(store: sqlite3.Connection, fire_grids: Path, raw: Path) -> tuple[list[Finding], dict]:
    """Return the findings and the account of each year of the table, of the fire grids and of the
    scar tiles. A year must be in the three before the check of its content."""
    have = {
        "fires in the table": {row[0] for row in store.execute("SELECT DISTINCT year FROM fires")},
        "a fire grid": _years(fire_grids.glob("*.npz"), "stem"),
        "scar tiles": _years((raw / "scars").glob("*"), "name"),
    }
    years = sorted(set().union(*have.values()))
    rings = fires.read_border(raw / "border" / "pantanal.geojson") if years else []
    found, report = [], {}
    for year in years:
        absent = [name for name, chosen in have.items() if year not in chosen]
        if absent:
            present = " and ".join(name for name in have if name not in absent)
            report[year] = {"problems": {f"no {', '.join(absent)}: the year has {present}": 1}}
        else:
            table = store.execute(TABLE, (year,)).fetchall()
            report[year] = _year(year, table, fire_grids / f"{year}.npz", raw, rings)
        for kind, count in report[year]["problems"].items():
            level = REVIEW if kind == NO_FILE else FAIL
            found += [Finding(AREA, f"fires {year}", level, f"{count}: {kind}")] if count else []
    return found, report


def _years(paths, part: str) -> set[int]:
    """Return the years in the names of some files or folders: `2024.npz`, `scars/2024`."""
    return {int(getattr(path, part)) for path in paths if getattr(path, part).isdigit()}


def _year(year: int, table: list[tuple], path: Path, raw: Path, rings: list) -> dict:
    """Return the facts and the count of each problem of one year."""
    fine, coarse = grids()
    with np.load(path, allow_pickle=False) as data:
        numbers = data["numbers"]
    if numbers.shape != (fine[4], fine[3]):
        return {"shape": list(numbers.shape), "problems": {"a fire grid of another shape": 1}}
    months, uncovered = fires.scar_months(raw / "scars" / str(year), numbers.shape)
    days, absent = fires.burn_days(raw / "burnday" / str(year), (coarse[4], coarse[3]))
    found = fires.measures(numbers, months, days, (fine, coarse, config.EVAL_MONTHS_BEFORE))
    problems = {"scar pixels that no tile or two tiles cover, or past the edge": uncovered}
    problems[NO_FILE] = len(absent)
    compared, facts = _against_table(found, table)
    sample = _border(numbers, months, rings, fine)
    problems |= compared | {
        key: value for key, value in sample.items() if key.startswith("sampled")
    }
    facts |= {"fires": len(table), "fire_pixels": int(found["pixels"][1:].sum())}
    facts |= {"burned_pixels": int(np.count_nonzero(months)), "absent_burn_day_months": absent}
    return facts | {"border_sample": sample, "problems": problems}


def _against_table(found: dict, table: list[tuple]) -> tuple[dict, dict]:
    """Compare the measures of each fire number with its row of the table. Return the count of
    each problem, and the facts of the areas."""
    in_grid = set((np.nonzero(found["pixels"][1:])[0] + 1).tolist())
    listed = {row[0] for row in table}
    rows = [row for row in table if row[0] in in_grid]
    number = np.array([row[0] for row in rows], np.int64)
    area = np.array([row[1] for row in rows], float)
    dated = np.array([row[3] is not None for row in rows], bool)
    month, first, last = (np.array([row[k] or 0 for row in rows], np.int64) for k in (2, 3, 4))
    measured, low = found["area_ha"][number], found["month_low"][number]
    relative = config.STORE_CHECK_AREA_RELATIVE
    one_month = (low == found["month_high"][number]) & (low == month)
    problems = {
        "fire pixels that are not burned": int(found["not_burned"].sum()),
        "numbers of the grid that the table does not have": len(in_grid - listed),
        "numbers of the table that the grid does not have": len(listed - in_grid),
        f"areas that differ by more than {relative} of the area": _count(
            np.abs(measured - area) > relative * area
        ),
        "fires with burn days in one and none in the other": _count(
            dated != (found["last_day"][number] > 0)
        ),
        "first burn days that differ": _count(dated & (found["first_day"][number] != first)),
        "last burn days that differ": _count(dated & (found["last_day"][number] != last)),
        "fires with no burn day and another month": _count(~dated & ~one_month),
    }
    return problems, {"areas_compared": len(rows), "areas_exactly_equal": _count(measured == area)}


def _count(chosen: np.ndarray) -> int:
    return int(np.count_nonzero(chosen))


def _border(numbers: np.ndarray, months: np.ndarray, rings: list, fine: tuple) -> dict:
    """Test a seeded sample of fire pixels and of burned pixels with no fire against the border."""
    generator = np.random.default_rng(SEED)
    found = {}
    for name, chosen, wanted in (
        ("fire pixels", numbers > 0, True),
        ("burned pixels with no fire", (numbers == 0) & (months > 0), False),
    ):
        flat = np.flatnonzero(chosen)
        picked = np.sort(generator.choice(flat, min(SAMPLE, len(flat)), replace=False))
        lats, lons = fires.centres(*np.unravel_index(picked, numbers.shape), fine)
        inside = fires.in_border(lats, lons, rings)
        found[name] = {"sampled": len(picked), "of": len(flat), "in the border": int(inside.sum())}
        found[f"sampled {name} on the wrong side of the border"] = _count(inside != wanted)
    return found
