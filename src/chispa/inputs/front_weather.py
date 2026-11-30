"""The layers of a front with its weather: ERA5-Land, and IFS for the days that it does not have.

The trees of the growth forecast learn from the weather of ERA5-Land. That product is some days
late, thus a look of now gets its newest days from the IFS model: the saved answers of
Open-Meteo. One function gives the layers for the two. A recorded year has each of its days
from ERA5-Land. A look of now has IFS after the last day of ERA5-Land on disk. A test on the
fronts of 2025 and 2026 found no loss from that rule (`docs/method.md` section 11.46).
This module reads files only: a fetch step gets them before (`sources/weather_fetch.py`).
"""

from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from chispa.inputs import front_inputs
from chispa.sources import openmeteo, weather

Layers = front_inputs.Layers
Needs = tuple[date, date, set[tuple[int, int]]]  # A first day, a last day, cells of the grid.


def layers(raw_dir: Path, year: int, look: Needs | None = None) -> Layers:
    """Return the layers of the fronts of one year, with their weather.

    With no `look`, the weather is that of ERA5-Land: a recorded year has each of its days.
    `look` has what the looks of now read: the day of the last look and the weather cells of
    the fronts (`forecast_live.weather_needs`). Then the days after the last day of ERA5-Land
    on disk are those of the newest saved answer of Open-Meteo for those cells, and the burned
    map of the year before can be absent.
    """
    found = front_inputs.load_layers(raw_dir, year, live=look is not None)
    if look is None:
        return found
    _, last, cells = look
    first = found.first_day + timedelta(days=len(found.days["rain_mm"]))
    if first > last:
        return found
    answer = openmeteo.cover(raw_dir, weather.cell_places(cells), (first, last))
    if answer is None:
        raise RuntimeError("The weather to the day of the look is not on disk. Try again.")
    return newest_days(found, sorted(cells), answer)


def newest_days(found: Layers, cells: list, answer: tuple) -> Layers:
    """Return the layers with the days of an answer of Open-Meteo after their last day.

    `cells` has the row and the column of each position of the answer, and `answer` its days
    and its wind (`openmeteo.cover`). The other cells of the new days have no value.
    """
    days, wind = answer
    more = {
        name: np.full((days[name].shape[1], *layer.shape[1:]), np.nan, dtype=layer.dtype)
        for name, layer in found.days.items()
    }
    blocks = np.full((wind.shape[1], *found.wind.shape[1:]), np.nan, dtype=found.wind.dtype)
    for place, (row, col) in enumerate(cells):
        for name in more:
            more[name][:, row, col] = days[name][place]
        blocks[:, :, row, col] = wind[place]
    joined = {name: np.concatenate([found.days[name], more[name]]) for name in more}
    return replace(found, days=joined, wind=np.concatenate([found.wind, blocks]))
