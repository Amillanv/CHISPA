"""Tests of the check T2 of `chispa model-check`: the inputs of pool rows again, with their time
rules (`docs/method.md` 11.47). Each second function must give the values of the function of the
code on synthetic arrays: a unit test only."""

import numpy as np
import pytest

from chispa import config
from chispa.fusion.issued import Replay
from chispa.grid import Grid
from chispa.inputs import alert_detections, alert_inputs, alert_layers
from chispa.trust.independent import inputs as second
from chispa.trust.model_check import model_inputs, model_inputs_data
from chispa.trust.model_check.model_inputs_data import _window
from chispa.trust.model_check.model_protocol import FAIL, PASS

EVENT = {"night_hours": list(config.NIGHT_HOURS), "scan_family": "abi", "scan_s": 600.0}
EVENT |= {"pass_gap_s": 1800.0, "families": list(alert_inputs.FAMILIES)}
NEAR = {"days": config.ALERT_ACTIVITY_DAYS, "cell_deg": config.ALERT_ACTIVITY_CELL_DEG}
NEAR |= {"south": config.PANTANAL_BOX[1], "west": config.PANTANAL_BOX[0]}
BURNED = {"cell_share": config.ALERT_BURNED_CELL_SHARE, "near_years": [1, 3], "near_cells": 33}
WEATHER = {"late_days": config.ALERT_WEATHER_LATE_DAYS, "rain_days": list(config.ALERT_RAIN_DAYS)}
WEATHER |= {"rain_day_mm": config.ALERT_RAIN_DAY_MM, "days": config.ALERT_WEATHER_DAYS}


def detections(seed: int, count: int) -> dict:
    """Return some detections of one event, in the sequence of the code."""
    random = np.random.default_rng(seed)
    family = random.choice(["abi", "viirs", "modis", "avhrr"], count)
    found = {"family": family, "source": random.choice(["firms", "inpe"], count)}
    found["platform"] = np.array([f"{one}-{random.integers(2)}" for one in family])
    found["observed"] = 1_690_000_000 + random.integers(0, 2 * 86_400, count).astype(float)
    found["available"] = found["observed"] + 1800
    found["lat"], found["lon"] = -18 - random.random(count) / 20, -57 + random.random(count) / 20
    found["frp_mw"] = np.where(random.random(count) < 0.3, np.nan, random.gamma(2, 20, count))
    found["high"] = random.random(count) < 0.2
    return second.in_sequence(found)


def places(seed: int) -> alert_layers.Places:
    """Return layers on a small grid over the detections, with random land cover classes."""
    grid = Grid(-57.01, -17.99, 0.003, 30, 30)
    classes = np.random.default_rng(seed).choice([0, 3, 4, 11, 12, 15, 9, 24, 31, 50], (30, 30))
    zeros = np.zeros((30, 30))
    distance = {"protected": zeros, "indigenous": zeros}
    return alert_layers.Places(grid, classes.astype(np.uint8), zeros, distance, distance, {})


@pytest.mark.parametrize("seed", range(20))
def test_the_event_and_cover_inputs_are_those_of_the_code(seed):
    found, layers = detections(seed, 1 + seed * 3), places(seed)
    facts = alert_inputs.facts(found["lat"], found["lon"], found["frp_mw"], None, layers)
    code = alert_inputs.values(found, facts, near=0)
    mine = second.event_inputs(found, EVENT)
    rows, cols = layers.grid.rows_cols(found["lat"], found["lon"])
    mine |= second.cover_inputs(layers.cover[rows, cols], config.COVER_GROUPS, alert_inputs.COVERS)
    assert mine == pytest.approx({name: code[name] for name in mine}, abs=1e-12)


@pytest.mark.parametrize("seed", range(5))
def test_near_burned_and_weather_are_those_of_the_code(seed):
    random = np.random.default_rng(seed)
    region = {"available": 1_690_000_000 + random.integers(0, 20 * 86_400, 3000).astype(float)}
    region |= {"lat": -18 + random.random(3000) * 0.6, "lon": -57 + random.random(3000) * 0.6}
    counts, place = alert_detections.activity(region)
    first = (1_690_000_000 + 12 * 86_400 + 500.0, -17.7, -56.7)
    assert second.near(region, first, NEAR) == float(
        np.log1p(alert_detections.near_count(counts, place, *first))
    )
    shares = [(random.integers(0, 101, (60, 60)).astype(np.float32) / 100) for _ in range(10)]
    layers = alert_layers.burned_layers(shares)
    for spot in ((2, 57), (30, 30)):
        mine = second.burned_inputs(
            np.stack([_window(s, ([spot[0]], [spot[1]]), 33) for s in shares]), BURNED
        )
        assert mine == pytest.approx({name: float(layers[name][spot]) for name in mine}, abs=1e-12)
    series = {
        name: random.gamma(1, 3, 200).astype(np.float32)
        for name in ("rain_mm", "wind_kmh", "vpd_kpa")
    }
    series["rain_mm"][120:150] = 0  # A run of days with no rain.
    assert second.weather_inputs(series, 150, WEATHER) == alert_layers.late_weather_inputs(
        series, 150
    )


def test_the_groups_of_the_merges_are_those_of_the_code():
    random = np.random.default_rng(4)
    merges = [(int(t), int(a), int(b)) for t, a, b in random.integers(0, 50, (60, 3))]
    replay, mine = Replay(merges), second.Groups(merges)
    for time in range(0, 50, 5):
        replay.advance(time)
        mine.advance(time)
        for issued in range(50):
            assert mine.root(issued) == replay.root(issued)
            assert sorted(mine.ids(issued)) == sorted(replay.ids(issued))


def test_a_paper_case_of_the_passes_and_the_near_cells():
    # Two platforms: 0, 1000 and 3000 s (a gap of 2000 s > 1800 s) give two passes, one more.
    platform = np.array(["a", "a", "a", "b"])
    assert second.passes(platform, np.array([0.0, 1000.0, 3000.0, 50.0]), 1800) == 3
    # The first detection is at -18.05, -57.05: the cells from -18.2 to -17.9 and the 7 days before.
    day = 20_000 * 86_400.0
    found = {"available": np.array([day - 1, day - 7 * 86_400, day - 7 * 86_400 - 1, day + 5])}
    found |= {"lat": np.array([-17.95, -18.15, -18.05, -18.05]), "lon": np.full(4, -57.05)}
    assert second.near(found, (day + 10, -18.05, -57.05), NEAR | {"south": -22.5}) == np.log1p(2)


def pool_of(count: int) -> dict:
    """Return the columns of a small pool of two years that the choice of rows reads."""
    random = np.random.default_rng(1)
    year = np.repeat([2023.0, 2024.0], count)
    at = np.array([1_672_531_200.0 + 3600 * at for at in range(2 * count)])
    pool = {
        "year": year,
        "alert": np.arange(2 * count, dtype=float),
        "moment_h": np.zeros(2 * count),
    }
    pool |= {"at": at, "no_power": (random.random(2 * count) < 0.1).astype(float)}
    pool |= {"has_advance": np.zeros(2 * count)}
    return pool | {f"on_{name}": np.ones(2 * count) for name in alert_inputs.COVERS}


def test_the_choice_of_rows_is_seeded_and_names_its_kind():
    spec = {
        "seed": 7,
        "rows": 50,
        "targeted": 5,
        "day_start_s": 7200,
        "cover": {"covers": alert_inputs.COVERS},
    }
    pool = pool_of(400)
    found = model_inputs.choose(pool, 2023, spec)
    assert found == model_inputs.choose(pool, 2023, spec)
    assert list(found.values()).count("sample") == 50
    assert all(pool["year"][at] == 2023 for at in found)
    assert 0 < list(found.values()).count("first hours of a UTC day") <= 5


def test_the_outcome_of_a_year():
    pool = {
        "alert": np.array([1.0, 2.0, 3.0]),
        "moment_h": np.zeros(3),
        "night": np.array([1.0, 0.0, 1.0]),
    }
    pool |= {"people_log": np.array([0.5, -1.0, 0.0]), "has_advance": np.array([0.0, 1.0, 1.0])}
    rows = [
        (0, ("values", {"night": 1.0})),
        (1, ("values", {"night": 1.0})),
        (2, ("skip", "no weather")),
    ]
    spec = {"tolerance": 1e-9, "static": ["people_log", "has_advance"]}
    found = model_inputs.year_outcome(pool, rows, {0: "sample", 1: "sample", 2: "an advance"}, spec)
    assert found["outcome"] == FAIL
    assert found["failures"] == [
        "night: 1 rows differ: sample row 2/0: pool 0.0, second 1.0",
        "people_log: 1 chosen rows have a value out of range",
    ]
    assert "not checked: row 3: no weather" in found["notes"]
    rows = [(0, ("values", {"night": 1.0}))]
    pool["people_log"][1] = 0.0
    assert model_inputs.year_outcome(pool, rows, {0: "sample"}, spec)["outcome"] == PASS


def test_the_weather_cell_is_that_of_the_code():
    # Places of the pool where a floor division gives the cell before (found by the first run).
    sources = model_inputs_data.Sources.__new__(model_inputs_data.Sources)
    west, south, _, north = config.PANTANAL_BOX
    step = config.WEATHER_PIXEL_DEG
    sources.weather_grid = (west - step / 2, north + step / 2, step)
    for place in ((-16.91, -58.05), (-16.92, -57.05), (-18.95, -57.34), (-17.2, -56.1)):
        assert sources.weather_cell(place) == alert_layers.weather_cell(*place)
