"""The test of the weather of the growth forecast: ERA5-Land against IFS.

The trees of the forecast learn from the weather of ERA5-Land, and a live look gets its newest
days from the IFS model, through Open-Meteo. This module gets the hours of IFS for the fronts
of the test years. Then it scores the trees of the development years on those fronts three
times: with each day from ERA5-Land, with each day from IFS, and with the days of a live look.
`chispa fetch openmeteo --year` gets the files, and `chispa forecast --weather` makes the table
`forecast_weather`. `docs/method.md` section 11.46 gives the rules and the hypothesis.
"""

import json
import sqlite3
import time
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
import requests

from chispa import config, fronts
from chispa.evaluation import forecast, forecast_run
from chispa.evaluation import fronts as steps
from chispa.grid import pantanal_grid
from chispa.inputs import front_inputs, front_weather
from chispa.parts import fit as models
from chispa.sources import border, openmeteo, weather

# The sets of the weather of a front: as the fit has it, each day from IFS, and as a live look.
SETS = ("era5_land", "ifs", "live_rule")
# The positions of one request, and the seconds between two requests: the free API has a
# limit of calls for each minute (`docs/sources.md` section 8.4).
REQUEST_CELLS, PAUSE_S = 40, 6
# A connection to the API can drop, or get no answer: a request goes out this number of times.
TRIES = 3
BLOCKS = 24 // weather.BLOCK_HOURS  # The wind blocks of one day.
Layers = front_inputs.Layers


def _biome(raw_dir: Path) -> np.ndarray:
    rings = border.read_rings(raw_dir / "border" / "pantanal.geojson")
    return border.rasterize(rings, pantanal_grid())


def _day(seconds: float) -> date:
    return datetime.fromtimestamp(float(seconds), UTC).date()


def needs(year: int, store_path: Path, raw_dir: Path) -> dict[date, set[tuple[int, int]]]:
    """Return, for each day, the weather cells that the fronts of one year read on it: the
    cells of the fronts that count, from the longest sum of rain before a look to its last day."""
    pixels = fronts.load_pixels(sqlite3.connect(store_path), year)
    masks, in_biome, grid = steps.open_masks(raw_dir, year), _biome(raw_dir), weather.weather_grid()
    found: dict[date, set] = {}
    for a, b, look in fronts.each_look(pixels):
        keep = steps.kept(steps.look_rows(pixels, (a, b), look, masks), in_biome)
        place = fronts.places(pixels, (a, b), look)
        rows, cols = grid.rows_cols(place["lat"][keep], place["lon"][keep])
        cells, last = (
            set(zip(rows.tolist(), cols.tolist(), strict=True)),
            _day(pixels["seconds"][b - 1]),
        )
        # A look with no front that counts reads no weather: its days are not asked for.
        for back in range(max(config.FRONT_RAIN_DAYS) + 1) if cells else ():
            found.setdefault(last - timedelta(days=back), set()).update(cells)
    return found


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


def fetch(year: int, store_path: Path, raw_dir: Path) -> list[Path]:
    """Get the hours of IFS that the test reads for the fronts of one year, and return the new
    files. A request that a saved answer has is not sent again: a run that stopped continues."""
    paths = []
    for days, cells in requests_of(needs(year, store_path, raw_dir)):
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


def ifs_layers(raw_dir: Path, layers: Layers) -> Layers:
    """Return the layers with the weather of the saved answers of Open-Meteo in the place of
    that of ERA5-Land. A cell and a day with no answer have no value, and a newer answer
    replaces an older one."""
    days = {
        name: np.full(found.shape, np.nan, dtype=found.dtype) for name, found in layers.days.items()
    }
    wind, grid = np.full(layers.wind.shape, np.nan, dtype=layers.wind.dtype), weather.weather_grid()
    for request in sorted((raw_dir / "openmeteo").glob(f"*{openmeteo.ASKED}")):
        asked = json.loads(request.read_text())
        first, last = (date.fromisoformat(day) for day in asked["days"])
        start = (first - layers.first_day).days
        a, b = max(start, 0), min(start + (last - first).days + 1, len(wind) // BLOCKS)
        if a >= b:
            continue
        of_day, blocks = openmeteo.read(
            request.with_name(request.name.removesuffix(openmeteo.ASKED) + ".json")
        )
        lat, lon = (np.array([float(place[at]) for place in asked["positions"]]) for at in (0, 1))
        rows, cols = grid.rows_cols(lat, lon)
        for name in days:
            days[name][a:b, rows, cols] = of_day[name][:, a - start : b - start].T
        part = blocks[:, (a - start) * BLOCKS : (b - start) * BLOCKS]
        wind[a * BLOCKS : b * BLOCKS, :, rows, cols] = part.transpose(1, 2, 0)
    return replace(layers, days=days, wind=wind)


def older_days(live: Layers, layers: Layers, start: float, done: int) -> int:
    """Put the weather of ERA5-Land into the layers of a live look for the days that such a
    look has from that product: the days before the delay of the product (`config.py`). Return
    the number of days that have it now. The looks come in the sequence of their time."""
    cut = (_day(start) - layers.first_day).days - config.ALERT_WEATHER_LATE_DAYS
    if cut <= done:
        return done
    for name in live.days:
        live.days[name][done:cut] = layers.days[name][done:cut]
    live.wind[done * BLOCKS : cut * BLOCKS] = layers.wind[done * BLOCKS : cut * BLOCKS]
    return cut


def year_rows(year: int, store_path: Path, raw_dir: Path, in_biome: np.ndarray) -> dict[str, dict]:
    """Return the answers and the inputs of the fronts of one year that count, for each set of
    the weather. Only the weather inputs are different between two sets."""
    pixels = fronts.load_pixels(sqlite3.connect(store_path), year)
    masks, layers = steps.open_masks(raw_dir, year), front_weather.layers(raw_dir, year)
    ifs = ifs_layers(raw_dir, layers)
    live = replace(
        ifs, days={name: found.copy() for name, found in ifs.days.items()}, wind=ifs.wind.copy()
    )
    parts, done = {name: {"answers": [], "inputs": []} for name in SETS}, 0
    for a, b, look in fronts.each_look(pixels):
        done = older_days(live, layers, pixels["seconds"][a], done)
        answers = steps.look_rows(pixels, (a, b), look, masks)
        keep = steps.kept(answers, in_biome)
        base = front_inputs.look_inputs(pixels, (a, b), look, layers)
        centre = front_inputs.shape_inputs(look, pixels["frp_mw"][a:b])[1]
        times = (pixels["seconds"][a], pixels["seconds"][b - 1])
        for name, other in zip(SETS, (None, ifs, live), strict=True):
            inputs = base | (front_inputs.weather_inputs(other, centre, *times) if other else {})
            parts[name]["answers"].append({key: found[keep] for key, found in answers.items()})
            parts[name]["inputs"].append({key: found[keep] for key, found in inputs.items()})
    return {
        name: {
            kind: {key: np.concatenate([one[key] for one in found]) for key in found[0]}
            for kind, found in of.items()
        }
        for name, of in parts.items()
    }


def same_fronts(rows: dict[str, dict]) -> dict[str, dict]:
    """Return the rows of each set with the weather only for the fronts that have each weather
    input in each set. Thus each set has the same fronts as rows."""
    names = [name for name in rows[SETS[0]]["inputs"] if name.startswith(("past_", "rain_"))]
    has = np.ones(len(rows[SETS[0]]["inputs"]["past_vpd"]), dtype=bool)
    for of in rows.values():
        for name in names:
            values = of["inputs"][name]
            has &= ~np.isnan(values.reshape(len(has), -1)).any(axis=1)
    found = {}
    for name, of in rows.items():
        inputs = of["inputs"] | {"past_vpd": np.where(has, of["inputs"]["past_vpd"], np.nan)}
        found[name] = of | {"inputs": inputs}
    return found


def fitted(store_path: Path, raw_dir: Path, in_biome: np.ndarray) -> dict[tuple, tuple]:
    """Return, for each question and window, the trees of the development years with the
    weather of ERA5-Land, and the share of their rows with the answer yes for each size."""
    years = config.FRONT_YEARS
    cases = forecast_run.year_cases(
        {year: forecast.year_rows(year, store_path, raw_dir, in_biome) for year in years}
    )
    found = {}
    for key in cases[years[0]]:
        train = forecast_run.training(cases, years, key)
        shares = {
            small: float(train["y"][train["small"] == small].mean()) for small in (False, True)
        }
        found[key] = (models.trees(train["x"], train["y"], train["years"]), shares)
    return found


def key_rows(key: tuple[str, int], rows: dict, alone: dict, fitted_of: tuple) -> list[dict]:
    """Return the rows of the table for one question and window: each size of front with each
    set of the weather. `alone` has the rows of ERA5-Land before the fronts with no IFS went."""
    (question, hours), (trees, shares) = key, fitted_of
    held = {name: forecast.case(rows[name], question, hours) for name in SETS}
    chance = {name: trees.predict_proba(held[name]["x"])[:, 1] for name in SETS}
    before = forecast.case(alone, question, hours)["small"]
    table = []
    for size, small in forecast_run.SIZES.items():
        part = held[SETS[0]]["small"] == small
        for name in SETS:
            found = forecast.scores(
                {"y": held[name]["y"][part]}, {"trees": chance[name][part]}, shares[small]
            )
            row = {"weather": name, "question": question, "hours": hours, "size": size}
            row |= {"rows": found["rows"], "rows_in_forecast": int((before == small).sum())}
            row |= {"positive": found["positive"], "auc": found["auc_trees"]}
            row |= {"expected": found["expected_trees"], "brier_skill": found["brier_skill_trees"]}
            moved = np.abs(chance[name][part] - chance[SETS[0]][part]) > 0.10
            row["changed_010"] = None if name == SETS[0] else int(moved.sum())
            row |= {"fronts_with_direction": None, "in_45": None}
            if question == "sector":
                way = forecast.direction_row(
                    rows[name], held[name], {"trees": chance[name]}, (hours, small)
                )
                row |= {"fronts_with_direction": way["fronts"], "in_45": way["trees_in_45"]}
            table.append(row)
    return table


def tables(store_path: Path, raw_dir: Path) -> dict[int, dict[str, list[dict]]]:
    """Return the table `forecast_weather` of each test year."""
    in_biome = _biome(raw_dir)
    fitted_of, found = fitted(store_path, raw_dir, in_biome), {}
    for year in config.FRONT_TEST_YEARS:
        alone = year_rows(year, store_path, raw_dir, in_biome)
        rows = same_fronts(alone)
        table = [
            row
            for key, one in fitted_of.items()
            for row in key_rows(key, rows, alone[SETS[0]], one)
        ]
        if not any(row["rows"] for row in table):
            raise SystemExit(f"Run `chispa fetch openmeteo --year {year}` first: no front has IFS.")
        found[year] = {"forecast_weather": table}
    return found
