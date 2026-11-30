"""The fetch step of the weather of a live pass: get the days that are not on disk.

The rows of the alerts of now read the rain, the wind and the dryness of the air of the days
before each alert (`inputs/alert_layers.py`), and the forecast of a look reads the weather to
the day of the look (`front_inputs.py`). The inputs read files only. This module gets the
files before the inputs are made. ERA5-Land has the days, some days late: if a day is absent,
it gets the files of ERA5-Land again. For a day that ERA5-Land does not have yet, it gets the
IFS values of Open-Meteo for the weather cells that are asked for. Thus no person must get the
weather before an alert can have its answer.
IFS is a different model: its levels are not those of ERA5-Land (`docs/sources.md` section 8.4).
`for_days` gets the hours of IFS for many days and cells, for the test of the weather of the
forecast (`docs/method.md` section 11.46).
"""

import time
from datetime import date, timedelta
from pathlib import Path

import ee
import requests

from chispa.sources import openmeteo, weather

Needs = tuple[date, date, set[tuple[int, int]]]  # A first day, a last day, cells of the grid.
# The positions of one request, and the seconds between two requests: the free API has a
# limit of calls for each minute (`docs/sources.md` section 8.4).
REQUEST_CELLS, PAUSE_S = 40, 6
# A connection to the API can drop, or get no answer: a request goes out this number of times.
TRIES = 3


def last_day_on_disk(raw_dir: Path, first: date, last: date) -> date:
    """Return the last day of ERA5-Land on disk, from the month of a first day."""
    start = first.replace(day=1)
    days, _ = weather.read_newest(raw_dir, start, last)
    return start + timedelta(days=len(days["rain_mm"]) - 1)


def _pull(raw_dir: Path, have: date, need: date, project: str) -> None:
    """Get the files of ERA5-Land again if the product has a later day than the files.

    If Earth Engine gives no answer, the days come from Open-Meteo.
    """
    try:
        if weather.has_day(have + timedelta(days=1), project):
            for year in sorted({(have + timedelta(days=1)).year, need.year}):
                weather.download_year(year, project, raw_dir)
    except (ee.EEException, OSError):
        return


def for_rows(raw_dir: Path, needs: Needs, project: str | None) -> None:
    """Get the weather that some rows read and that is not on disk (`alert_inputs.weather_needs`).

    `project` is the project of Earth Engine, or None: then this gets no file of ERA5-Land.
    The days of an alert are some days old: a saved answer of Open-Meteo that has them stays.
    """
    first, last, cells = needs
    have = last_day_on_disk(raw_dir, first, last)
    if have < last and project:
        _pull(raw_dir, have, last, project)
        have = last_day_on_disk(raw_dir, first, last)
    if have < last:
        _get(raw_dir, cells, (have + timedelta(days=1), last), newest=False)


def for_looks(raw_dir: Path, needs: Needs) -> None:
    """Get the weather that the forecast of some looks reads and that ERA5-Land on disk does
    not have (`forecast_live.weather_needs`). The last day is the day of a look: its answer
    can change, thus each new look gets a new answer."""
    first, last, cells = needs
    have = last_day_on_disk(raw_dir, first, last)
    if have < last:
        _get(raw_dir, cells, (have + timedelta(days=1), last), newest=True)


def _get(raw_dir: Path, cells: set, days: tuple[date, date], newest: bool) -> None:
    """Get the answer of Open-Meteo for some cells and days. With no `newest`, an answer on
    disk that has them stays."""
    places = weather.cell_places(cells)
    if newest or openmeteo.cover(raw_dir, places, days) is None:
        openmeteo.download(*places, days, raw_dir)


def requests_of(needed: dict[date, set]) -> list[tuple[tuple[date, date], list]]:
    """Return the requests for some days and their cells: for each month, one span of days,
    and the cells that read a day of it in groups of the size of one request."""
    months: dict[tuple[int, int], dict] = {}
    for day, cells in needed.items():
        one = months.setdefault((day.year, day.month), {"days": [], "cells": set()})
        one["days"].append(day)
        one["cells"] |= cells
    found = []
    for _, one in sorted(months.items()):
        cells, days = sorted(one["cells"]), (min(one["days"]), max(one["days"]))
        found += [
            (days, cells[at : at + REQUEST_CELLS]) for at in range(0, len(cells), REQUEST_CELLS)
        ]
    return found


def for_days(raw_dir: Path, needed: dict[date, set]) -> list[Path]:
    """Get the hours of IFS for the cells that each day needs, and return the new files. A
    request that a saved answer has is not sent again: a run that stopped continues."""
    paths = []
    for days, cells in requests_of(needed):
        places = weather.cell_places(set(cells))
        if openmeteo.cover(raw_dir, places, days) is None:
            paths.append(_download(places, days, raw_dir))
            time.sleep(PAUSE_S)
    return paths


def _download(places: tuple, days: tuple[date, date], raw_dir: Path) -> Path:
    """Send one request, again after a pause if the connection drops or gives no answer. A
    refusal of the API is not sent again: the limit of calls is then full."""
    for left in reversed(range(TRIES)):
        try:
            return openmeteo.download(*places, days, raw_dir)
        except requests.RequestException:
            if not left:
                raise
            time.sleep(PAUSE_S)
    raise AssertionError("not reached")
