"""The weather of the days before a live alert, at its place.

The inputs of an alert read the rain, the wind and the dryness of the air of the days before
it (`inputs/alert_layers.py`). ERA5-Land has them, some days late. This module reads the days
on disk. If a day is absent, it gets the files of ERA5-Land again. For a day that ERA5-Land
does not have yet, it gets the IFS values of Open-Meteo for the weather cell of each alert.
Thus no person must get the weather before an alert can have its answer.
IFS is a different model: its levels are not those of ERA5-Land (`docs/sources.md` section 8.4).
"""

from datetime import date, timedelta
from pathlib import Path

import ee
import numpy as np

from chispa.inputs.alert_layers import Weather
from chispa.sources import openmeteo, weather


def _on_disk(raw_dir: Path, start: date, need: date) -> tuple[dict[str, np.ndarray], date]:
    """Return the ERA5-Land days on disk from a first day of a month, and the last of them."""
    days, _ = weather.read_newest(raw_dir, start, need)
    return days, start + timedelta(days=len(days["rain_mm"]) - 1)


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


def load(raw_dir: Path, needs: tuple, project: str | None) -> Weather:
    """Return the weather that some rows read: from the month of a first day to a last day,
    for some cells of the weather grid (`alert_inputs.weather_needs`).

    `project` is the project of Earth Engine, or None: then this gets no file of ERA5-Land.
    """
    first, need, cells = needs
    start = first.replace(day=1)
    era5, have = _on_disk(raw_dir, start, need)
    if have < need and project:
        _pull(raw_dir, have, need, project)
        era5, have = _on_disk(raw_dir, start, need)
    later = {}
    if have < need:
        grid, order = weather.weather_grid(), sorted(cells)
        lats = grid.lats()[[row for row, _ in order]]
        lons = grid.lons()[[col for _, col in order]]
        span = (have + timedelta(days=1), need)
        found, _ = openmeteo.read(openmeteo.download(lats, lons, span, raw_dir))
        later = {
            cell: {name: values[place] for name, values in found.items()}
            for place, cell in enumerate(order)
        }
    cut = (need - start).days + 1
    return Weather(start, {name: layer[:cut] for name, layer in era5.items()}, later)
