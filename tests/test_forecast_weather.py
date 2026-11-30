"""Tests of the test of the weather of the growth forecast, with cases small enough for paper."""

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
import requests

from chispa.evaluation.forecast import forecast_weather
from chispa.inputs import front_inputs
from chispa.sources import openmeteo, weather, weather_fetch

SAMPLE = Path(__file__).parent / "samples" / "openmeteo" / "two_cells.json"


def layers(first: date, days: int, value: float) -> front_inputs.Layers:
    """Layers with one value for each measure of each day and for the wind of each block."""
    grid = weather.weather_grid()
    of_day = {
        name: np.full((days, grid.height, grid.width), value, dtype=np.float32)
        for name in weather.MEASURES
    }
    wind = np.full((days * 4, len(weather.WIND), grid.height, grid.width), value, dtype=np.float32)
    return front_inputs.Layers(None, (None, None), first, of_day, wind)


def test_month_gets_one_span_of_days_and_its_cells_in_groups(monkeypatch):
    monkeypatch.setattr(weather_fetch, "REQUEST_CELLS", 2)
    needed = {date(2025, 8, 30): {(1, 1)}, date(2025, 8, 31): {(1, 1), (1, 2), (2, 2)}}
    needed[date(2025, 9, 1)] = {(2, 2)}
    assert weather_fetch.requests_of(needed) == [
        ((date(2025, 8, 30), date(2025, 8, 31)), [(1, 1), (1, 2)]),
        ((date(2025, 8, 30), date(2025, 8, 31)), [(2, 2)]),
        ((date(2025, 9, 1), date(2025, 9, 1)), [(2, 2)]),
    ]


def test_saved_answers_give_the_weather_of_their_cells_and_days_only(tmp_path, monkeypatch):
    class Answer:
        status_code, text = 200, SAMPLE.read_text()

    monkeypatch.setattr(openmeteo.requests, "get", lambda *arguments, **more: Answer())
    # Two centres of cells of the weather grid: row 20 and column 20, row 27 and column 35.
    lats, lons = np.array([-17.5, -18.2]), np.array([-57.5, -56.0])
    path = openmeteo.download(lats, lons, (date(2026, 11, 19), date(2026, 11, 20)), tmp_path)
    full, full_wind = openmeteo.read(path)
    found = forecast_weather.ifs_layers(tmp_path, layers(date(2026, 11, 1), 25, 1.0))
    # 19 and 20 November are the days 18 and 19 of the layers. The layers have 4 bytes for a value.
    small = np.float32
    assert (
        found.days["rain_mm"][18:20, 20, 20].tolist() == full["rain_mm"][0].astype(small).tolist()
    )
    assert found.days["temp_c"][18:20, 27, 35].tolist() == full["temp_c"][1].astype(small).tolist()
    assert found.wind[72:80, :, 27, 35].tolist() == full_wind[1].astype(small).tolist()
    # No other cell and no other day has a value.
    assert int((~np.isnan(found.days["rain_mm"])).sum()) == 4
    assert int((~np.isnan(found.wind)).sum()) == 2 * 8 * len(weather.WIND)
    # Layers that end before the days of the answer get no value from it.
    older = forecast_weather.ifs_layers(tmp_path, layers(date(2026, 11, 1), 18, 1.0))
    assert np.isnan(older.days["rain_mm"]).all()


def test_live_look_has_the_older_days_from_era5_land_and_the_newest_from_ifs(monkeypatch):
    monkeypatch.setattr("chispa.config.ALERT_WEATHER_LATE_DAYS", 6)
    era5, live = layers(date(2025, 12, 1), 20, 1.0), layers(date(2025, 12, 1), 20, 2.0)
    # A look on 10 December is on day 9: the days before day 3 come from ERA5-Land.
    look = datetime(2025, 12, 10, 16, tzinfo=UTC).timestamp()
    assert forecast_weather.older_days(live, era5, look, 0) == 3
    assert live.days["rain_mm"][:, 0, 0].tolist() == [1.0] * 3 + [2.0] * 17
    assert live.wind[:, 0, 0, 0].tolist() == [1.0] * 12 + [2.0] * 68
    # A second look of that day changes nothing. A look two days later adds two days.
    assert forecast_weather.older_days(live, era5, look + 3600, 3) == 3
    assert forecast_weather.older_days(live, era5, look + 2 * 86400, 3) == 5
    assert live.days["vpd_kpa"][:, 5, 5].tolist() == [1.0] * 5 + [2.0] * 15


def rows_of(rain: list[float]) -> dict:
    inputs = {"past_vpd": np.array([1.0, 1.0, 1.0]), "rain_30": np.array(rain)}
    inputs["past_wind_toward_s"] = np.zeros((3, 8))
    return {"answers": {"pixels": np.array([3, 3, 3])}, "inputs": inputs}


def test_front_is_a_row_only_if_each_set_has_its_weather():
    rows = dict(zip(forecast_weather.SETS, map(rows_of, ([0.1, 0.2, 0.3],) * 3), strict=True))
    # The second front has no rain of 30 days from IFS, and the third has no wind in the live set.
    rows["ifs"] = rows_of([0.1, np.nan, 0.3])
    rows["live_rule"]["inputs"]["past_wind_toward_s"][2, 4] = np.nan
    found = forecast_weather.same_fronts(rows)
    for name in forecast_weather.SETS:
        assert np.isnan(found[name]["inputs"]["past_vpd"]).tolist() == [False, True, True]
    # The rows that came in do not change.
    assert not np.isnan(rows["era5_land"]["inputs"]["past_vpd"]).any()


def test_fetch_sends_no_request_that_a_saved_answer_has(tmp_path, monkeypatch):
    needed = {date(2026, 11, 19): {(20, 20)}, date(2026, 11, 20): {(20, 20), (27, 35)}}
    monkeypatch.setattr(forecast_weather, "needs", lambda *arguments: needed)
    monkeypatch.setattr(weather_fetch, "PAUSE_S", 0)

    class Clock:
        """A clock that goes on by one second at each look: the name of a file has its second."""

        seconds = 0

        @classmethod
        def now(cls, zone):
            cls.seconds += 1
            return datetime(2026, 11, 29, 12, tzinfo=zone) + timedelta(seconds=cls.seconds)

    monkeypatch.setattr(openmeteo, "datetime", Clock)

    class Answer:
        status_code, text = 200, SAMPLE.read_text()

    sent = []
    monkeypatch.setattr(openmeteo.requests, "get", lambda *a, **more: sent.append(more) or Answer())
    assert len(forecast_weather.fetch(2026, tmp_path / "store", tmp_path)) == 1
    assert sent[0]["params"]["start_date"] == "2026-11-19"
    assert sent[0]["params"]["latitude"] == "-17.50,-18.20"
    # The second run finds the answer on disk.
    assert forecast_weather.fetch(2026, tmp_path / "store", tmp_path) == []
    assert len(sent) == 1
    # A connection that drops one time: the request goes out again, and its answer comes.
    needed[date(2026, 11, 21)] = {(20, 20)}
    drops = iter([requests.ConnectionError("reset")])

    def get(*arguments, **more):
        sent.append(more)
        for error in drops:
            raise error
        return Answer()

    monkeypatch.setattr(openmeteo.requests, "get", get)
    assert len(forecast_weather.fetch(2026, tmp_path / "store", tmp_path)) == 1
    assert len(sent) == 3
    # A refusal of the API stops the fetch: no second try.
    with pytest.raises(RuntimeError, match="status 429"):
        Answer.status_code = 429
        needed[date(2026, 11, 22)] = {(20, 20)}
        forecast_weather.fetch(2026, tmp_path / "store", tmp_path)
    assert len(sent) == 4
