"""The pool: one file of rows for each year, which each model of an alert reads.

A row is one alert at one moment, with its inputs, its marks and its outcomes. Each model
learns from the same rows, and each is compared on the same rows (`docs/method.md` section
7.4): a model reads the pool, and it makes no row of its own. `pool_rows.py` makes the rows.
The file of a year is a CSV file: a person can open it.
"""

import csv
from collections.abc import Callable
from pathlib import Path

from chispa import config
from chispa.inputs import alert_moments

# What a row has before its inputs: the alert, its moment, its place, its marks and its outcomes.
HEAD = ("year", "alert", "moment_h", "at", "first_available", "first_observed", "first_lat")
HEAD += ("first_lon", "lat", "lon", "detections")
# An alert at a group of assets has a mark: the question of the reach is not for it.
AT_GROUP = tuple(f"at_{group}" for group in config.REACH_GROUPS)
MARKS = ("level", "advance_m", "only_inpe_goes", "near_earlier", "known", *AT_GROUP)
OUTCOMES = ("matched", "size_ha", "front_24h")
YES_OR_NO = ("only_inpe_goes", "near_earlier", "known", "matched", "front_24h", *AT_GROUP)
WHOLE = ("year", "alert", "first_available", "first_observed", "detections", "level")


def write(rows: list[dict], path: Path) -> None:
    """Write the rows of one year as a CSV file: a person can open it, and each model reads it.

    A number has each of its decimals. Yes is 1, no is 0, and a value that is absent is empty.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            writer.writerow({name: _text(name, value) for name, value in row.items()})


def _text(name: str, value: object) -> str:
    if value is None:
        return ""
    if name in YES_OR_NO or name in WHOLE:
        return str(int(value))
    return value if name == "moment_h" else repr(float(value))


def read(folder: Path, year: int) -> list[dict]:
    """Return the rows of one year from its file, with the values as `year_rows` gave them."""
    path = folder / f"{year}.csv"
    if not path.exists():
        raise RuntimeError(f"The pool has no file for {year}. Run `chispa pool` first.")
    with path.open(newline="") as file:
        return [
            {name: _value(name, text) for name, text in row.items()} for row in csv.DictReader(file)
        ]


def _value(name: str, text: str) -> object:
    if text == "":
        return None
    if name in YES_OR_NO:
        return text == "1"
    if name in WHOLE:
        return int(text)
    return text if name == "moment_h" else float(text)


def write_years(year_rows: Callable, folder: Path) -> list[str]:
    """Make the file of each year with fires, and return one line for each year.

    `year_rows` gives the rows of a year and its number of alerts that are not units
    (`pool_rows.year_rows`, with the store and the raw files).
    """
    lines = []
    for year in (*config.YEAR_ROLES, config.RISK_TEST_YEAR):
        rows, out = year_rows(year)
        write(rows, folder / f"{year}.csv")
        counts = [
            sum(row["moment_h"] == moment for row in rows) for moment in alert_moments.MOMENTS
        ]
        line = f"{year}: {counts[0]} alerts at 30 minutes and {counts[1]} at 24 hours. "
        lines.append(
            line + f"{out} alerts are not units: their first detection is not in the region."
        )
    return lines
