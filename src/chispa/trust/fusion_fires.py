"""The check of the grouping of burned pixels into fires (method 11.3, rules 2 to 4) against a
second implementation of the written rules (`independent/fire_groups.py`).

The pixels of a year are the pixels of its fire grid. Phase 2 found that each of them is a burned
pixel of the scar tiles, with the month and the burn day of rule 1 (`chispa store-check --raw`).
This check groups them again, with no code of `fusion/` or `sources/`, and compares the groups with
the fire numbers of the grid: a fire is the set of its pixels, not its number. The reading
"written" gives no fire to the pixels of a tie; the reading "code" gives the choice of the code. It
also measures the chains of rule 2, the ties of rule 3, and the count of fires of the minimum area.
"""

from pathlib import Path

import numpy as np

from chispa import config
from chispa.trust import store_fires
from chispa.trust.independent import fire_groups, fires
from chispa.trust.store_tables import connect
from chispa.trust.store_tally import same_groups

COUNTED = "SELECT COUNT(*) FROM fires WHERE year = ? AND area_ha >= ?"
EXAMPLES = 10


def run(task: dict) -> dict:
    """Group the pixels of one year again with each reading, and compare with the fire grid."""
    year, raw = task["year"], Path(task["raw"])
    fine, coarse = store_fires.grids()
    with np.load(Path(task["store"]).parent / "fires" / f"{year}.npz", allow_pickle=False) as data:
        numbers = data["numbers"]
    rows, cols = np.nonzero(numbers)
    stored = numbers[rows, cols].astype(np.int64)
    del numbers
    months = fires.scar_months(raw / "scars" / str(year), (fine[4], fine[3]))[0]
    month = months[rows, cols].astype(np.int64)  # A signed month: January has no month before it.
    del months
    days, _ = fires.burn_days(raw / "burnday" / str(year), (coarse[4], coarse[3]))
    lats, lons = fires.centres(rows, cols, fine)
    day = fires.pixel_days(lats, lons, month, days, (coarse, config.EVAL_MONTHS_BEFORE))
    cell_row, cell_col, _ = fires.burn_cells(lats, lons, coarse)
    scar = fire_groups.scars(rows, cols, month, config.SCAR_CONNECTIVITY)
    margin = config.EVAL_DAY_MARGIN
    dated, first = fire_groups.dated_fires(cell_row * coarse[3] + cell_col, day, coarse[3], margin)
    area = fires.pixel_area(lats, fine[2])
    report = {"year": year, "pixels": len(stored), "fires in the grid": len(np.unique(stored))}
    labels = {}
    for reading in fire_groups.READINGS:
        labels[reading], ties = fire_groups.fill(dated, scar, reading)
        report[reading] = compare(stored, labels[reading], rows, cols) | ties
    report["chains"] = chains(labels["code"], first, area)
    report["counted fires"] = counted(task["store"], year, labels["code"], area)
    report["ties"] = tie_fires(labels["code"], labels["written"], area)
    return report


def compare(stored: np.ndarray, labels: np.ndarray, rows: np.ndarray, cols: np.ndarray) -> dict:
    """Compare the groups of the pixels that the reading gives a fire. A pixel of a fire with other
    pixels is a difference: its row and column in the grid are an example."""
    given = labels != fire_groups.UNDEFINED
    same = same_groups(stored[given], labels[given])
    other = np.flatnonzero(given)[~same]
    fires_other = np.unique(stored[other])
    return {
        "pixels compared": int(np.count_nonzero(given)),
        "pixels with no fire by the reading": int(np.count_nonzero(~given)),
        "pixels in a fire with other pixels": len(other),
        "fires of the grid with other pixels": len(fires_other),
        "examples": [[int(rows[i]), int(cols[i])] for i in other[:EXAMPLES].tolist()],
    }


def chains(labels: np.ndarray, first: np.ndarray, area: np.ndarray) -> dict:
    """Count the fires whose cells have first burn days farther apart than the day margin: the
    links of rule 2 chain them."""
    dated = first > 0
    top = int(labels.max(initial=0)) + 1
    low, high = np.full(top, fire_groups.NO_DAY), np.zeros(top, np.int64)
    np.minimum.at(low, labels[dated], first[dated])
    np.maximum.at(high, labels[dated], first[dated])
    with_days = high > 0
    wide = with_days & (high - low > config.EVAL_DAY_MARGIN)
    hectares = np.bincount(labels, weights=area, minlength=top)
    return {
        "fires with burn days": int(np.count_nonzero(with_days)),
        "fires with a span of first days above the margin": int(np.count_nonzero(wide)),
        "hectares of those fires": round(float(hectares[wide].sum()), 1),
        "hectares of all fires with burn days": round(float(hectares[with_days].sum()), 1),
        "largest span of first days": int((high - low)[with_days].max(initial=0)),
    }


def counted(store: str, year: int, labels: np.ndarray, area: np.ndarray) -> dict:
    """Count the fires of the minimum area or more: the second grouping and the table."""
    hectares = np.bincount(labels, weights=area)
    minimum = config.EVAL_MIN_FIRE_HA
    table = connect(Path(store)).execute(COUNTED, (year, minimum)).fetchone()[0]
    return {"second grouping": int(np.count_nonzero(hectares >= minimum)), "table": table}


def tie_fires(code: np.ndarray, written: np.ndarray, area: np.ndarray) -> dict:
    """Return the fires that a tie touches, and the hectares of the pixels of the ties."""
    tied = written == fire_groups.UNDEFINED
    touched = np.unique(code[tied])
    hectares = np.bincount(code, weights=area)
    minimum = config.EVAL_MIN_FIRE_HA
    return {
        "fires that a tie touches": len(touched),
        "of them, fires of the minimum area or more": int(
            np.count_nonzero(hectares[touched] >= minimum)
        ),
        "hectares of the pixels of the ties": round(float(area[tied].sum()), 2),
    }
