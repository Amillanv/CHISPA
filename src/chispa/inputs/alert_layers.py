"""The layers that the inputs of an alert read: the place, the burned ground and the weather.

`alert_inputs.py` makes the inputs of an alert. This module reads what does not come from the
detections: the land cover, the people and the protected land of a place, the ground that
burned in the years before, and the weather of the days before. It imports no model: a model
reads the inputs, and not the other way. `docs/method.md` sections 11.14 and 11.22 give the
rules of the layers.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import numpy as np
from scipy import ndimage

from chispa import config
from chispa.grid import Grid, layer_grid, pantanal_grid
from chispa.sources import (
    border,
    burned,
    landcover,
    monitor,
    openmeteo,
    protected,
    settlements,
    weather,
)

RAIN = tuple(f"rain_{days}d_log" for days in config.RISK_RAIN_DAYS)
WEATHER_BEFORE = (*RAIN, "no_rain_days_log", "wind_before_kmh", "vpd_before_kpa")
WEATHER_LATE = tuple(f"{name}_late" for name in WEATHER_BEFORE)
BURNED_NEAR = tuple(f"burned_near_{years}y" for years in config.RISK_BURNED_NEAR_YEARS)
BURNED = ("burned_years_log", "burned_times", *BURNED_NEAR)


@dataclass(frozen=True)
class Places:
    """The ground layers on the layer grid: one value for each cell."""

    grid: Grid
    cover: np.ndarray  # The land cover class.
    people_near: np.ndarray  # The people in the square around the cell.
    distance_km: dict[str, np.ndarray]  # For each kind of land: the distance to the nearest area.
    nearest: dict[str, np.ndarray]  # For each kind of land: the identifier of that area.
    names: dict[int, str]


def load_places(raw_dir: Path, cover_year: int) -> Places:
    """Read the layers and make the values that the facts need."""
    grid = layer_grid()
    side = config.SEVERITY_PEOPLE_CELLS
    people = settlements.read(raw_dir).astype(float)
    # The filter gives a very small negative number where there are no people.
    people_near = np.clip(
        ndimage.uniform_filter(people, size=side, mode="constant") * side**2, 0, None
    )
    cell_km = (
        grid.pixel_deg * 110.574,
        grid.pixel_deg * 111.32 * np.cos(np.deg2rad(grid.lats().mean())),
    )
    areas, names = protected.read(raw_dir)
    distance_km, nearest = {}, {}
    for kind, ids in areas.items():
        distance, (rows, cols) = ndimage.distance_transform_edt(
            ids == 0, sampling=cell_km, return_indices=True
        )
        distance_km[kind] = distance if ids.any() else np.full(ids.shape, np.inf)
        nearest[kind] = ids[rows, cols]
    cover = landcover.read_year(cover_year, raw_dir)
    return Places(grid, cover, people_near, distance_km, nearest, names)


def cover_year(event_year: int) -> int:
    """Return the land cover year for an event: the year before it, if the map has that year."""
    return min(event_year - 1, config.LANDCOVER_LAST_YEAR)


def cover_groups(classes: np.ndarray) -> np.ndarray:
    """Return the group name of each land cover class in an array."""
    names = np.full(256, "other", dtype="U9")
    for name, members in config.COVER_GROUPS.items():
        names[list(members)] = name
    return names[classes]


def weather_before(series: dict[str, np.ndarray], today: int) -> dict[str, float]:
    """Return the weather inputs from the days before one day.

    `series` has each measure of each day at the place of the alert, and `today` is the
    position of that day. The day itself and the later days are not read.
    """
    rain, longest = series["rain_mm"], max(config.RISK_RAIN_DAYS)
    wet = np.flatnonzero(rain[today - longest : today] >= config.RISK_RAIN_DAY_MM)
    before = slice(today - config.RISK_WEATHER_DAYS, today)
    found = {
        name: float(np.log1p(rain[today - days : today].sum()))
        for name, days in zip(RAIN, config.RISK_RAIN_DAYS, strict=True)
    }
    return found | {
        # The days from the last day with rain: 0 if the day before the moment had rain.
        "no_rain_days_log": float(np.log1p(longest - 1 - wet[-1] if len(wet) else longest)),
        "wind_before_kmh": float(series["wind_kmh"][before].mean()),
        "vpd_before_kpa": float(series["vpd_kpa"][before].mean()),
    }


def late_weather_inputs(series: dict[str, np.ndarray], today: int) -> dict[str, float]:
    """Return the weather inputs that an alert can have at its time.

    The weather product is some days late (`config.py`). Thus these inputs are those of
    `weather_before` for the day that is that number of days before the day of the moment.
    """
    late_day = today - config.RISK_WEATHER_LATE_DAYS
    if late_day < max(config.RISK_RAIN_DAYS):
        raise ValueError("The weather series starts too late for this alert. Read more days.")
    return {f"{name}_late": value for name, value in weather_before(series, late_day).items()}


Cell = tuple[int, int]  # The row and the column of a cell of the weather grid.


@dataclass(frozen=True)
class Weather:
    """The weather of each day from a first day: ERA5-Land on its grid, then, for some cells,
    the days that ERA5-Land does not have yet, from Open-Meteo."""

    start: date
    days: dict[str, np.ndarray]  # Each measure of ERA5-Land: days, rows, columns.
    later: dict[Cell, dict[str, np.ndarray]]  # Each measure of the days after ERA5-Land.


def read_weather(raw_dir: Path, needs: tuple[date, date, set[Cell]]) -> Weather:
    """Return the weather on disk that some rows read: from the month of a first day to a last
    day, for some cells of the weather grid (`alert_inputs.weather_needs`).

    The days are those of ERA5-Land. For a later day, the cells have the newest saved answer
    of Open-Meteo that has each of them. This gets no file: the fetch step gets them before
    (`weather_fetch.py`). With a day that no file has, a row of that day has no answer.
    """
    first, last, cells = needs
    start = first.replace(day=1)
    days, _ = weather.read_newest(raw_dir, start, last)
    have = start + timedelta(days=len(days["rain_mm"]) - 1)
    cut, later = (last - start).days + 1, {}
    if have < last and cells:
        days_after = (have + timedelta(days=1), last)
        found = openmeteo.cover(raw_dir, weather.cell_places(cells), days_after)
        for place, cell in enumerate(sorted(cells) if found else []):
            later[cell] = {name: values[place] for name, values in found[0].items()}
    return Weather(start, {name: layer[:cut] for name, layer in days.items()}, later)


def weather_cell(lat: float, lon: float) -> Cell:
    """Return the cell of the weather grid of a place."""
    row, col = weather.weather_grid().rows_cols(lat, lon)
    return int(row), int(col)


def late_weather_of(found: Weather, cell: Cell, day: date) -> tuple[dict | None, int]:
    """Return the weather inputs of a row with its moment on a day, and how many of their days
    are from Open-Meteo. None: the weather has no value in the cell, for example on water."""
    series = {name: layer[:, cell[0], cell[1]] for name, layer in found.days.items()}
    era5, more = len(series["rain_mm"]), found.later.get(cell)
    if more is not None:
        series = {name: np.concatenate([values, more[name]]) for name, values in series.items()}
    today = (day - found.start).days
    late_day = today - config.RISK_WEATHER_LATE_DAYS
    if len(series["rain_mm"]) < late_day:
        raise RuntimeError("The weather does not have each day before this alert. Try again.")
    late = late_weather_inputs(series, today)
    # Only the days that the inputs read: the longest input is the rain of some days.
    from_open_meteo = min(max(late_day - era5, 0), max(config.RISK_RAIN_DAYS))
    return (None if np.isnan(list(late.values())).any() else late), from_open_meteo


def burned_layers(shares: list[np.ndarray]) -> dict[str, np.ndarray]:
    """Return the inputs of the ground that burned before, for each cell of the layer grid.

    `shares` has the burned share of each cell for each of the years before the year of the
    alerts: the oldest year first, and the year before the alerts last. A cell burned in a year
    if the share is the minimum of `config.py` or more. A cell with no burn in those years gets
    one year more than their number. The share near a cell, for more than one year, uses the
    largest share of one year for each cell: the shares of the years do not give their union.
    """
    burned = np.stack(shares) >= config.RISK_BURNED_CELL_SHARE
    # From the newest year to the oldest, the first year with a burn: 1 is the year before.
    years = np.where(burned.any(axis=0), burned[::-1].argmax(axis=0) + 1, len(shares) + 1)
    layers = {"burned_years_log": np.log(years), "burned_times": burned.sum(axis=0).astype(float)}
    side = config.RISK_BURNED_NEAR_CELLS
    for name, count in zip(BURNED_NEAR, config.RISK_BURNED_NEAR_YEARS, strict=True):
        largest = np.max(shares[-count:], axis=0).astype(float)
        # The filter can give a very small negative number where no ground burned.
        layers[name] = np.clip(ndimage.uniform_filter(largest, size=side, mode="constant"), 0, 1)
    return layers


def burned_share(raw_dir: Path, year: int, monitor_map: bool) -> np.ndarray:
    """Return the burned share of each cell of the layer grid for one year, from 0 to 1.

    The share is that of the annual map. `monitor_map`: if the annual map of the year is not
    on disk, the share comes from the Monitor map of that year, with the months that it has.
    As in the file of the annual map, a share is a whole number of percent.
    """
    if (raw_dir / "burned" / f"{year}.npz").exists() or not monitor_map:
        return burned.read_year(year, raw_dir)
    months, _ = monitor.read_year(year, raw_dir, pantanal_grid())
    grid, cells = layer_grid(), config.LAYER_CELLS
    # The last row and the last column of the layer grid go past the scar grid: no burn there.
    pixels = np.zeros((grid.height * cells, grid.width * cells), dtype=bool)
    pixels[: months.shape[0], : months.shape[1]] = months > 0
    share = pixels.reshape(grid.height, cells, grid.width, cells).mean(axis=(1, 3))
    return (np.round(share * 100) / 100).astype(np.float32)


def ground_before(raw_dir: Path, year: int) -> dict[str, np.ndarray]:
    """Return the inputs of the ground that burned before, for the alerts of one year.

    They read the maps of the years before that year. The annual map of a year comes in the
    next year. Thus, for a year after the test year, the map of the year before can be the
    Monitor map: `docs/method.md` section 11.35 has the check of that.
    """
    before = range(year - config.RISK_BURNED_YEARS, year)
    newest = year > config.RISK_TEST_YEAR
    shares = [burned_share(raw_dir, one, newest and one == year - 1) for one in before]
    return burned_layers(shares)


def region_rings(raw_dir: Path) -> list[np.ndarray]:
    """Return the border of the region of the project: now the Pantanal biome of Brazil.

    An alert is a unit only if its first detection is in this border, and its inputs read only
    the detections in it (`docs/method.md` section 7.4, rule 8). This function is the one
    place that names the file of the border. A different file refines the region, and the
    ring of the full box removes the limit.
    """
    return border.read_rings(raw_dir / "border" / "pantanal.geojson")


def in_region(rings: list[np.ndarray], lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """Return True for each position in the region, by the rule of the evaluation: the pixel
    of the scar grid that holds the position has its centre in the border."""
    return border.contains(rings, pantanal_grid(), lat, lon)


def maps_on(day: date) -> tuple[int, int]:
    """Return the year of the land cover and the year of the newest burned map of a day: the
    maps as they existed then (`docs/method.md` section 7.4, rule 3).

    The land cover is the map of some years before. The annual map of the burned ground of a
    year comes in the middle of the next year: before that month, the newest map is that of
    two years before. `config.py` has the two values.
    """
    cover = min(day.year - config.FRONT_COVER_YEARS_BEFORE, config.LANDCOVER_LAST_YEAR)
    late = day.month >= config.FRONT_LAST_YEAR_FROM_MONTH
    return cover, day.year - (1 if late else 2)


def ground_to(raw_dir: Path, newest: int) -> dict[str, np.ndarray]:
    """Return the inputs of the ground that burned before, from the annual maps to one year:
    the newest map that existed (`maps_on`). They read no map of a different source."""
    years = range(newest - config.RISK_BURNED_YEARS + 1, newest + 1)
    return burned_layers([burned.read_year(year, raw_dir) for year in years])
