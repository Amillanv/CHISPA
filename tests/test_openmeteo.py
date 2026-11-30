"""Tests of the Open-Meteo source against a small real answer: two cells, two days of 2026."""

import json
from datetime import date
from pathlib import Path

import numpy as np
import pytest

from chispa.sources import openmeteo, weather

SAMPLE = Path(__file__).parent / "samples" / "openmeteo" / "two_cells.json"


def test_an_answer_gives_the_measures_of_each_day_and_the_wind_of_each_block():
    days, wind = openmeteo.read(SAMPLE)
    assert set(days) == set(weather.MEASURES)
    assert days["rain_mm"].shape == (2, 2)
    assert wind.shape == (2, 8, len(weather.WIND))
    # The first cell on the two days, as the product gave it.
    assert [round(float(value), 1) for value in days["wind_kmh"][0]] == [20.0, 18.4]
    assert [round(float(value), 1) for value in days["rain_mm"][0]] == [7.5, 1.3]
    assert [round(float(value), 1) for value in days["temp_c"][0]] == [31.8, 34.7]


def test_a_wind_from_the_north_gives_air_that_goes_to_the_south():
    # The first six hours of the first cell: 17.9, 11.1, 10.7, 13.4, 8.6 and 11.4 km/h, from
    # 338, 12, 33, 15, 359 and 355 degrees. The mean speed is 73.1 / 6.
    _, wind = openmeteo.read(SAMPLE)
    east, north, speed = wind[0, 0]
    assert round(float(speed), 3) == 12.183
    assert north < 0 and abs(east) < abs(north)


def test_a_wrong_unit_stops_the_read(tmp_path):
    found = json.loads(SAMPLE.read_text())
    found[0]["hourly_units"]["wind_speed_10m"] = "mp/h"
    (tmp_path / "answer.json").write_text(json.dumps(found))
    with pytest.raises(ValueError, match="wind_speed_10m has the unit mp/h"):
        openmeteo.read(tmp_path / "answer.json")


def test_an_hour_with_no_value_stops_the_read(tmp_path):
    found = json.loads(SAMPLE.read_text())
    found[1]["hourly"]["precipitation"][5] = None
    (tmp_path / "answer.json").write_text(json.dumps(found))
    with pytest.raises(ValueError, match="precipitation has an hour with no value"):
        openmeteo.read(tmp_path / "answer.json")


def test_a_saved_answer_is_found_by_its_positions_and_its_days(tmp_path, monkeypatch):
    class Answer:
        status_code, text = 200, SAMPLE.read_text()

    monkeypatch.setattr(openmeteo.requests, "get", lambda *arguments, **more: Answer())
    lats, lons = np.array([-17.5, -18.25]), np.array([-57.5, -56.0])
    days = (date(2026, 11, 19), date(2026, 11, 20))
    path = openmeteo.download(lats, lons, days, tmp_path)
    # A file beside the answer has the positions and the days of the request.
    asked = json.loads(path.with_name(path.stem + openmeteo.ASKED).read_text())
    assert asked["positions"] == [["-17.50", "-57.50"], ["-18.25", "-56.00"]]
    assert asked["days"] == ["2026-11-19", "2026-11-20"]
    # The second position on the second day: one day, and the four blocks of that day.
    found, wind = openmeteo.cover(tmp_path, (lats[1:], lons[1:]), (days[1], days[1]))
    full, full_wind = openmeteo.read(path)
    assert found["rain_mm"].tolist() == full["rain_mm"][1:, 1:].tolist()
    assert wind.tolist() == full_wind[1:, 4:].tolist()
    # A position or a day that no saved answer has: no answer.
    assert openmeteo.cover(tmp_path, (np.array([-19.0]), lons[:1]), days) is None
    assert openmeteo.cover(tmp_path, (lats, lons), (days[0], date(2026, 11, 21))) is None
    # An answer with no file of its request is not read.
    path.with_name(path.stem + openmeteo.ASKED).unlink()
    assert openmeteo.cover(tmp_path, (lats, lons), days) is None
