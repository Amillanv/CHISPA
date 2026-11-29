"""The rows of the chance that a fire comes to an asset: each alert, its inputs and its answers.

The growth risk says how large the fire of an alert can become. This part asks to which assets
the fire comes, and when. A row is an alert at the first moment, as for the growth risk. It has
the inputs of the growth risk, and for each group of assets: the distance to the group, the cells
of the group near the alert, and the hours to the first VIIRS pixel of its fire at the group.
`docs/method.md` section 11.37 gives the rules.
"""

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np

from chispa import config
from chispa.evaluation.confidence import year_rows
from chispa.evaluation.risk import new_or_none, seen_first, sized_rows
from chispa.evaluation.risk_inputs import add_model_inputs
from chispa.evaluation.risk_test import monitor_matched, month_of_test, weather_margin
from chispa.reach import asset_inputs, group_cells, on_grid, place_facts, zone_of

FIRST = "0"  # The first moment of an alert: 30 minutes after its first detection.
# The bands of the hours of the table `reach_arrivals`: the upper limit of each band.
BANDS_H = (0, *config.REACH_HOURS)


def reach_rows(year: int, store_path: Path, raw_dir: Path) -> list[dict]:
    """Return the rows of one year with a map: each alert at the first moment that is not on a
    known fire, with its inputs, its distance to each group, whether it is at each group, and the
    hours to each group."""
    rows, (detections, pairs, fires), last_day = matched_rows(year, store_path, raw_dir)
    add_model_inputs(rows[FIRST], detections, raw_dir, year, last_day)
    first = seen_first(detections, pairs, fires)
    kept = new_or_none(sized_rows(rows[FIRST], first, fires["area_ha"]))
    cells = group_cells(raw_dir, year)
    zones = {group: zone_of(found) for group, found in cells.items()}
    hours = arrival_hours(kept, (detections, pairs), first, zones)
    positions = [row.pop("positions") for row in kept]
    places = tuple(
        np.array([detections[name][at].mean() for at in positions]) for name in ("lat", "lon")
    )
    own = [(detections["lat"][at], detections["lon"][at]) for at in positions]
    facts = place_facts(cells, places, own)
    for group in cells:
        inputs = asset_inputs(facts, group)
        for index, row in enumerate(kept):
            row["inputs"] |= {name: float(value[index]) for name, value in inputs.items()}
            row.setdefault("km", {})[group] = float(facts[group]["km"][index])
            row.setdefault("at_group", {})[group] = bool(facts[group]["at_group"][index])
            row.setdefault("hours", {})[group] = float(hours[group][index])
    for row in kept:
        row["year"] = year
    return kept


def matched_rows(year: int, store_path: Path, raw_dir: Path) -> tuple:
    """Return the rows of each moment, the detections with their matches and fires, and the last
    day of the weather that the rows need.

    A year with no annual map has the fires of the Monitor map and the alerts to the time of the
    test of the growth risk, as in section 11.25: the map has their outcomes. A year with an
    annual map has the detections of that year only: an alert needs each hour of its questions
    in the year.
    """
    if year in config.YEAR_ROLES:
        rows, matched = year_rows(year, store_path, raw_dir)
        last = datetime(year + 1, 1, 1, tzinfo=UTC) - timedelta(hours=max(config.REACH_HOURS))
        rows[FIRST] = [row for row in rows[FIRST] if row["at"] <= last.timestamp()]
        return rows, matched, date(year + 1, 1, 10)
    detections, pairs, fires, _ = monitor_matched(year, store_path, raw_dir, month_of_test())
    rows, matched = year_rows(year, store_path, raw_dir, (detections, pairs, fires))
    until = config.RISK_TEST_UNTIL
    rows[FIRST] = [row for row in rows[FIRST] if row["at"] <= until.timestamp()]
    return rows, matched, (until + weather_margin()).date()


def arrival_hours(rows: list[dict], matched: tuple, first: dict, zones: dict) -> dict:
    """Return, for each group, the hours from the moment of each row to the first VIIRS pixel of
    its fire in the zone of the group. A row with no such pixel has infinity.

    `matched` has the detections and the matches. The fire of a row is each fire that its alert
    saw first (`first`). A pixel before the moment gives a number less than zero.
    """
    detections, (position, fire) = matched
    row_of = row_of_match(rows, fire, first)
    viirs = (detections["family"][position] == "viirs") & (row_of >= 0)
    position, row_of = position[viirs], row_of[viirs]
    spot = on_grid(detections["lat"][position], detections["lon"][position])
    observed = detections["observed"][position].astype(float)
    at = np.array([row["at"] for row in rows], dtype=float)
    hours = {}
    for group, zone in zones.items():
        inside = zone[spot]
        seen = np.full(len(rows), np.inf)
        np.minimum.at(seen, row_of[inside], observed[inside])
        hours[group] = (seen - at) / 3600
    return hours


def row_of_match(rows: list[dict], fire: np.ndarray, first: dict) -> np.ndarray:
    """Return, for each match, the row of the alert that saw its fire first, or -1."""
    if not rows or not first:
        return np.full(len(fire), -1, dtype=np.int64)
    lookup = np.full(int(max(fire.max(initial=0), max(first))) + 1, -1, dtype=np.int64)
    lookup[list(first)] = list(first.values())
    alerts = lookup[fire]
    ids = np.array([row["alert"] for row in rows], dtype=np.int64)
    order = np.argsort(ids)
    spot = np.clip(np.searchsorted(ids[order], alerts), 0, len(ids) - 1)
    found = (ids[order][spot] == alerts) & (alerts >= 0)
    return np.where(found, order[spot], -1)


def arrival_table(rows: list[dict]) -> list[dict]:
    """Return, for each group, the rows that are not at the group and the hours of their answers.

    It is a description with no model: when the fires of the alerts of a year came to each group.
    """
    table = []
    for group in config.REACH_GROUPS:
        hours = np.array([row["hours"][group] for row in rows if not row["at_group"][group]])
        entry = {"group": group, "rows": len(hours), "came": int(np.isfinite(hours).sum())}
        entry["before_moment"] = int((hours < 0).sum())
        for low, high in zip(BANDS_H[:-1], BANDS_H[1:], strict=True):
            # A band has its upper limit and not its lower limit. The first band starts at 0.
            above = hours >= low if low == 0 else hours > low
            entry[f"from_{low}_to_{high}_h"] = int((above & (hours <= high)).sum())
        entry[f"after_{BANDS_H[-1]}_h"] = int((np.isfinite(hours) & (hours > BANDS_H[-1])).sum())
        table.append(entry)
    return table
