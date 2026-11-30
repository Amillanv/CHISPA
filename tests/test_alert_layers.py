"""Tests of the layers of the inputs of an alert: the weather and the ground that burned before,
and the fetch step of the weather, with cases small enough for paper."""

from datetime import date

import numpy as np
import pytest

from chispa.inputs import alert_layers
from chispa.sources import weather_fetch


def test_weather_inputs_use_the_days_before_the_day_of_the_moment(monkeypatch):
    monkeypatch.setattr("chispa.config.ALERT_RAIN_DAYS", (2, 4))
    monkeypatch.setattr("chispa.config.ALERT_RAIN_DAY_MM", 1.0)
    monkeypatch.setattr("chispa.config.ALERT_WEATHER_DAYS", 2)
    monkeypatch.setattr("chispa.config.ALERT_WEATHER_LATE_DAYS", 0)
    monkeypatch.setattr(alert_layers, "RAIN", ("rain_2d_log", "rain_4d_log"))
    # Six days. The day of the moment is day 4. The last day with rain before it is day 1.
    series = {
        "rain_mm": np.array([0.0, 5.0, 0.2, 0.0, 9.0, 1.0]),
        "wind_kmh": np.array([10.0, 12.0, 20.0, 30.0, 8.0, 40.0]),
        "vpd_kpa": np.array([1.0, 1.0, 2.0, 4.0, 0.5, 3.0]),
    }
    found = alert_layers.weather_before(series, 4)
    assert round(found["rain_2d_log"], 4) == round(float(np.log(1 + 0.2)), 4)
    assert round(found["rain_4d_log"], 4) == round(float(np.log(1 + 5.2)), 4)
    # Day 1 had rain, and the days 2 and 3 had less than 1 mm: 2 days with no rain.
    assert round(found["no_rain_days_log"], 4) == round(float(np.log(1 + 2)), 4)
    assert (found["wind_before_kmh"], found["vpd_before_kpa"]) == (25.0, 3.0)
    # With no delay of the product, the late inputs are equal to the inputs before.
    assert alert_layers.late_weather_inputs(series, 4)["rain_4d_log_late"] == found["rain_4d_log"]
    # A series that starts too late for the day of the moment is an error, not a wrong value.
    with pytest.raises(ValueError, match="starts too late"):
        alert_layers.late_weather_inputs(series, 3)
    # With no day of rain in the days before, the value is the longest time that we examine.
    series["rain_mm"] = np.zeros(6)
    dry = alert_layers.weather_before(series, 4)["no_rain_days_log"]
    assert round(dry, 4) == round(float(np.log(1 + 4)), 4)


def test_late_weather_inputs_stop_some_days_before_the_usual_end(monkeypatch):
    monkeypatch.setattr("chispa.config.ALERT_RAIN_DAYS", (2,))
    monkeypatch.setattr("chispa.config.ALERT_WEATHER_DAYS", 1)
    monkeypatch.setattr("chispa.config.ALERT_WEATHER_LATE_DAYS", 3)
    monkeypatch.setattr(alert_layers, "RAIN", ("rain_2d_log",))
    # Ten days. The day of the moment is day 8: the late inputs are those of day 5.
    series = {
        "rain_mm": np.array([0.0, 0.0, 0.0, 4.0, 2.0, 0.0, 0.0, 1.0, 0.0, 0.0]),
        "wind_kmh": np.arange(10.0),
        "vpd_kpa": np.ones(10),
    }
    found = alert_layers.weather_before(series, 8) | alert_layers.late_weather_inputs(series, 8)
    assert round(found["rain_2d_log"], 4) == round(float(np.log(1 + 1.0)), 4)
    assert round(found["rain_2d_log_late"], 4) == round(float(np.log(1 + 6.0)), 4)
    assert (found["wind_before_kmh"], found["wind_before_kmh_late"]) == (7.0, 4.0)


def test_ground_that_burned_before_gives_the_years_the_times_and_the_share_near(monkeypatch):
    monkeypatch.setattr("chispa.config.ALERT_BURNED_CELL_SHARE", 0.5)
    monkeypatch.setattr("chispa.config.ALERT_BURNED_NEAR_CELLS", 3)
    monkeypatch.setattr("chispa.config.ALERT_BURNED_NEAR_YEARS", (1, 2))
    monkeypatch.setattr(alert_layers, "BURNED_NEAR", ("burned_near_1y", "burned_near_2y"))
    # Three years of a grid of 3 rows and 3 columns, the oldest year first.
    oldest = np.array([[1.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]])
    middle = np.array([[0.6, 0.4, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]])
    newest = np.array([[0.0, 0.0, 0.0], [0.0, 0.9, 0.0], [0.0, 0.0, 0.0]])
    found = alert_layers.burned_layers([oldest, middle, newest])
    # The corner cell burned in the two oldest years: its last burn is 2 years before.
    # The centre cell burned the year before. A cell with no burn gets 3 + 1 years.
    years = found["burned_years_log"]
    assert round(float(years[0, 0]), 4) == round(float(np.log(2)), 4)
    assert (float(years[1, 1]), round(float(years[2, 2]), 4)) == (0.0, round(float(np.log(4)), 4))
    # A share of 0.4 is less than half of the cell: no burn.
    assert round(float(years[0, 1]), 4) == round(float(np.log(4)), 4)
    assert found["burned_times"].tolist() == [[2.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 0.0]]
    # The square of the centre cell is the 9 cells: 0.9 of 9 burned in the year before.
    assert round(float(found["burned_near_1y"][1, 1]), 4) == 0.1
    # For 2 years a cell counts with its largest share: 0.6 + 0.4 + 0.9 of 9 cells.
    assert round(float(found["burned_near_2y"][1, 1]), 4) == round(1.9 / 9, 4)
    # A cell at the edge has a part of its square out of the grid: that part counts as no burn.
    assert round(float(found["burned_near_1y"][0, 0]), 4) == 0.1
    assert set(found) == {"burned_years_log", "burned_times", "burned_near_1y", "burned_near_2y"}


def weather_days(count: int, later: dict | None = None) -> alert_layers.Weather:
    """ERA5-Land days from 2024-05-01 for a grid of one cell: 1 mm of rain on each day."""
    names = ("wind_kmh", "vpd_kpa", "temp_c", "rain_mm")
    era5 = {name: np.ones((count, 1, 1)) for name in names}
    return alert_layers.Weather(date(2024, 5, 1), era5, later or {})


def test_fetch_step_gets_the_days_that_era5_land_does_not_have(tmp_path, monkeypatch):
    names = ("wind_kmh", "vpd_kpa", "temp_c", "rain_mm")
    on_disk = {name: np.ones((10, 3, 3)) for name in names}
    monkeypatch.setattr("chispa.sources.weather.read_newest", lambda *_: (on_disk, None))
    asked = []

    def cover(raw_dir, places, days):
        """The saved answers: those of the requests of this test, with 7 mm of rain each day."""
        if not any(first <= days[0] and days[1] <= last for _, _, (first, last) in asked):
            return None
        count = (days[1] - days[0]).days + 1
        return {name: np.full((len(places[0]), count), 7.0) for name in names}, None

    monkeypatch.setattr("chispa.sources.openmeteo.download", lambda *one: asked.append(one[:3]))
    monkeypatch.setattr("chispa.sources.openmeteo.cover", cover)
    # The files have the 10 days from 1 to 10 May. An alert needs the days to 10 May: no request.
    needs = (date(2024, 5, 3), date(2024, 5, 10), {(1, 2)})
    weather_fetch.for_rows(tmp_path, needs, None)
    days = alert_layers.read_weather(tmp_path, needs)
    assert (days.start, days.later, asked) == (date(2024, 5, 1), {}, [])
    assert len(days.days["rain_mm"]) == 10
    # An alert needs the days to 12 May. The read gets no file: with no saved answer, the two
    # last days are absent. The fetch step gets them from Open-Meteo, for the cell of the alert.
    needs = (date(2024, 5, 3), date(2024, 5, 12), {(1, 2)})
    assert alert_layers.read_weather(tmp_path, needs).later == {}
    weather_fetch.for_rows(tmp_path, needs, None)
    assert asked[0][2] == (date(2024, 5, 11), date(2024, 5, 12))
    days = alert_layers.read_weather(tmp_path, needs)
    assert (len(days.days["rain_mm"]), days.later[1, 2]["rain_mm"].tolist()) == (10, [7.0, 7.0])
    # A second fetch for the same days makes no request: a saved answer has them.
    weather_fetch.for_rows(tmp_path, needs, None)
    assert len(asked) == 1
    # An alert of 8 May needs the days to 1 May only: the files have more days than that.
    days = alert_layers.read_weather(tmp_path, (date(2024, 5, 1), date(2024, 5, 1), {(1, 2)}))
    assert len(days.days["rain_mm"]) == 1


def test_weather_inputs_of_an_alert_stop_some_days_before_its_day(monkeypatch):
    monkeypatch.setattr("chispa.config.ALERT_RAIN_DAYS", (2, 4))
    monkeypatch.setattr(alert_layers, "RAIN", ("rain_2d_log", "rain_4d_log"))
    monkeypatch.setattr("chispa.config.ALERT_WEATHER_DAYS", 2)
    monkeypatch.setattr("chispa.config.ALERT_WEATHER_LATE_DAYS", 6)
    # An alert of 11 May: the inputs are those of the days before 5 May, which is the day 4.
    day = date(2024, 5, 11)
    late, from_open_meteo = alert_layers.late_weather_of(weather_days(4), (0, 0), day)
    assert late["rain_2d_log_late"] == pytest.approx(np.log1p(2.0))
    assert late["rain_4d_log_late"] == pytest.approx(np.log1p(4.0))
    assert from_open_meteo == 0
    # With 3 days on disk and 1 day of Open-Meteo, the alert has 1 day that is not ERA5-Land.
    more = {name: np.array([np.nan]) for name in ("wind_kmh", "vpd_kpa", "temp_c", "rain_mm")}
    found = alert_layers.late_weather_of(weather_days(3, {(0, 0): more}), (0, 0), day)
    assert found == (None, 1)
    with pytest.raises(RuntimeError, match="does not have each day"):
        alert_layers.late_weather_of(weather_days(3), (0, 0), day)
