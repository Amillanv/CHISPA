"""An independent grouping of burned pixels into fires: rules 2 to 4 of `docs/method.md` 11.3.

It follows the written rules, not the code of `fusion/fires.py` or `sources/scars.py`:

- A scar is a group of burned pixels with one map month that touch (8 links: also at a corner).
- Two burn day cells that touch, also at a corner, are one fire if their first burn days are not
  more than the day margin apart. The links chain. The first day of a cell is its smallest day.
- A pixel with no burn day goes to the fire with most of the dated pixels of its scar. A scar with
  no dated pixel is one fire.

The written rules give no fire for a tie: two fires with the same count of dated pixels in one
scar that has pixels with no burn day. The reading "written" marks those pixels `UNDEFINED`. The
reading "code" gives them the fire whose first cell has the larger number: the code of 2026-12-01
does this. A fire label is the index of its first cell among the dated cells, or a number after
them for a scar with no dated pixel. The caller gives the pixels in row sequence (as
`numpy.nonzero` gives them).
"""

import numpy as np

UNDEFINED = -1
NO_DAY = 999  # Above each day of a year.
READINGS = ("written", "code")


def components(count: int, left: np.ndarray, right: np.ndarray) -> np.ndarray:
    """Return, for each of `count` nodes, the smallest node of its group. The links are pairs of
    nodes. A union-find in plain Python: no library of graphs."""
    parent = list(range(count))
    for one, two in zip(left.tolist(), right.tolist(), strict=True):
        while parent[one] != one:
            parent[one] = parent[parent[one]]
            one = parent[one]
        while parent[two] != two:
            parent[two] = parent[parent[two]]
            two = parent[two]
        if one != two:
            parent[max(one, two)] = min(one, two)
    for node in range(count):  # The parent of a node is smaller: one pass gives each root.
        parent[node] = parent[parent[node]]
    return np.asarray(parent, dtype=np.int64)


def scars(rows: np.ndarray, cols: np.ndarray, month: np.ndarray, links: int) -> np.ndarray:
    """Return a scar label for each pixel: runs of one month in a row, joined with the runs of the
    row before that touch them. `links` is 8 (also at a corner) or 4."""
    count = len(rows)
    if count == 0:
        return np.zeros(0, np.int64)
    start = np.ones(count, bool)
    start[1:] = (rows[1:] != rows[:-1]) | (cols[1:] != cols[:-1] + 1) | (month[1:] != month[:-1])
    first = np.flatnonzero(start)
    last = np.append(first[1:] - 1, count - 1)
    run_row, run_month = rows[first].astype(np.int64), month[first]
    begin, end = cols[first].astype(np.int64), cols[last].astype(np.int64)
    width = int(cols.max()) + 3  # A gap of two columns between the rows of the keys.
    corner = 1 if links == 8 else 0
    above = (run_row - 1) * width
    low = np.searchsorted(run_row * width + end, above + begin - corner, "left")
    high = np.searchsorted(run_row * width + begin, above + end + corner, "right")
    count_of = np.maximum(high - low, 0)
    below = np.repeat(np.arange(len(first)), count_of)
    offset = np.arange(count_of.sum()) - np.repeat(np.cumsum(count_of) - count_of, count_of)
    upper = np.repeat(low, count_of) + offset
    same = run_month[upper] == run_month[below]
    return components(len(first), upper[same], below[same])[np.cumsum(start) - 1]


def dated_fires(cell: np.ndarray, day: np.ndarray, width: int, margin: int) -> tuple:
    """Return the fire label of each pixel with a burn day (`UNDEFINED` for the others), and the
    first burn day of the cell of each pixel (0 for no day).

    `cell` is the number of the burn day cell of each pixel (row times `width` plus column)."""
    fire = np.full(len(cell), UNDEFINED, np.int64)
    first_of = np.zeros(len(cell), np.int64)
    dated = day > 0
    if not dated.any():
        return fire, first_of
    cells, index = np.unique(cell[dated], return_inverse=True)
    first = np.full(len(cells), NO_DAY, np.int64)
    np.minimum.at(first, index, day[dated])
    row, col = cells // width, cells % width
    left, right = [], []
    for step_row, step_col in ((0, 1), (1, -1), (1, 0), (1, 1)):
        other_col = col + step_col
        target = (row + step_row) * width + other_col
        place = np.minimum(np.searchsorted(cells, target), len(cells) - 1)
        near = (other_col >= 0) & (other_col < width) & (cells[place] == target)
        near &= np.abs(first[place] - first) <= margin
        left.append(np.flatnonzero(near))
        right.append(place[near])
    groups = components(len(cells), np.concatenate(left), np.concatenate(right))
    fire[dated] = groups[index]
    first_of[dated] = first[index]
    return fire, first_of


def fill(fire: np.ndarray, scar: np.ndarray, reading: str) -> tuple[np.ndarray, dict]:
    """Give each pixel with no burn day the fire of its scar (rules 3 and 4). Return the labels
    and the counts of the ties."""
    labels = np.array(fire, dtype=np.int64)
    known = fire != UNDEFINED
    top = int(fire.max(initial=0)) + 1
    pairs, sizes = np.unique(scar[known] * top + fire[known], return_counts=True)
    owner, chosen = pairs // top, pairs % top
    order = np.lexsort((chosen, sizes, owner))  # In each scar: the largest count, then fire.
    owner, chosen, sizes = owner[order], chosen[order], sizes[order]
    end = np.ones(len(owner), bool)  # The last pair of each scar; no pair if no pixel is dated.
    end[:-1] = owner[1:] != owner[:-1]
    tie = np.zeros(len(owner), bool)
    tie[1:] = end[1:] & (owner[:-1] == owner[1:]) & (sizes[:-1] == sizes[1:])
    undated = np.flatnonzero(~known)
    scars_of = scar[undated]
    alone = np.unique(scars_of[~np.isin(scars_of, owner)])
    fire_of = np.full(int(scar.max(initial=0)) + 1, UNDEFINED, np.int64)
    fire_of[owner[end]] = chosen[end]
    fire_of[alone] = np.arange(top, top + len(alone))
    tied = owner[tie]
    if reading == "written":
        fire_of[tied] = UNDEFINED
    labels[undated] = fire_of[scars_of]
    in_ties = np.isin(scars_of, tied)  # A tie has an effect only on the pixels with no burn day.
    counts = {"scars with a tie": len(np.unique(scars_of[in_ties]))}
    return labels, counts | {"pixels of a tie": int(np.count_nonzero(in_ties))}
