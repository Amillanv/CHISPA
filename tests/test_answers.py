"""Tests of the answer file of an alert at a moment, with cases small enough for paper."""

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from chispa import answers, weather_fetch
from chispa.grid import Grid
from chispa.inputs import alert_assets, alert_inputs, alert_layers
from chispa.store import to_text
from tests.test_alert_inputs import FIRST_ID, RINGS, store_of
from tests.test_fusion import T0, VIIRS
from tests.test_risk_live import EARLIER, FAR

AVAILABLE = T0 + timedelta(hours=3)  # VIIRS was observed at T0, and CHISPA had it 3 hours later.


@pytest.fixture(autouse=True)
def settings(monkeypatch, tmp_path):
    monkeypatch.setattr("chispa.config.RISK_LIVE_DAYS", 30)
    monkeypatch.setattr("chispa.config.ANSWERS_DIR", tmp_path / "answers")
    monkeypatch.setattr(alert_layers, "region_rings", lambda raw_dir: RINGS)


def part(name: str, found: dict | None) -> SimpleNamespace:
    """A part that gives one answer to each row."""
    return SimpleNamespace(NAME=name, answer=lambda saved, row, *older: found)


def named(moment: str = "0", lat: float = -17.5) -> dict:
    first = (int(AVAILABLE.timestamp()), int(T0.timestamp()), lat, -57.5)
    return answers.head(FIRST_ID, moment, first)


def test_answer_of_an_alert_is_one_file_that_does_not_change(tmp_path):
    made = AVAILABLE + timedelta(minutes=31)
    path = answers.save(named() | {"no_answer": "why"}, tmp_path, made)
    name = "20240815T080000_20240815T050000_-17.50000_-57.50000_0.json"
    assert path == tmp_path / "2024" / name
    saved = json.loads(path.read_text())
    assert (saved["made_at"], saved["moment_at"]) == (to_text(made), "2024-08-15T08:30:00+00:00")
    with pytest.raises(FileExistsError, match="does not change"):
        answers.save(named(), tmp_path, made + timedelta(hours=1))
    # The answer is that of the first save, and no part of a file stays in the folder.
    assert json.loads(path.read_text())["made_at"] == to_text(made)
    assert [one.name for one in path.parent.iterdir()] == [name]
    # Two alerts of one poll at different places have different files.
    assert answers.save(named(lat=-19.5), tmp_path, made) != path


def test_moment_is_due_when_it_came_and_it_has_no_file(tmp_path):
    store, folder = store_of(tmp_path, [VIIRS, FAR]), tmp_path / "answers"

    def due_at(now: datetime) -> list:
        return answers.due(answers.read_span(store, tmp_path, now), now, folder)

    # The two alerts were available 3 hours after T0. The first moment is 30 minutes later.
    assert due_at(AVAILABLE + timedelta(minutes=29)) == []
    assert due_at(AVAILABLE + timedelta(minutes=30)) == [(FIRST_ID, "0"), (FIRST_ID + 1, "0")]
    answers.save(named(), folder, AVAILABLE + timedelta(minutes=31))
    later = due_at(AVAILABLE + timedelta(hours=24))
    assert later == [(FIRST_ID, "24"), (FIRST_ID + 1, "0"), (FIRST_ID + 1, "24")]
    # A moment of more than 30 days before now gets no answer.
    assert due_at(AVAILABLE + timedelta(days=31, hours=1)) == []


def test_file_has_the_answer_of_each_part_and_says_which_part_has_no_file(monkeypatch):
    monkeypatch.setattr(answers, "PARTS", (part("confidence", {"rank": 0.5}), part("size", None)))
    row = {"detections": 2, "lat": -17.123456, "lon": -57.5, "only_inpe_goes": False}
    row |= {"earlier_alert": None, "weather_open_meteo_days": 0, "inputs": {"x": 0.123456789}}
    fitted = {"confidence": {"mark": "abc"}, "size": {"mark": "def"}}
    found = answers.make(named(), row, fitted, None)
    # A part gives its answer with the mark of its saved file. No answer: not its question.
    assert found["parts"] == {"confidence": {"rank": 0.5, "model": "abc"}, "size": None}
    assert (found["detections"], found["lat"], found["inputs"]) == (2, -17.12346, {"x": 0.123457})
    # A part with no saved file of the question of now says so, and the other part answers.
    found = answers.make(named(), row, fitted | {"confidence": None}, None)
    assert found["parts"]["confidence"] == {"no_answer": answers.OLD_PART}
    # A moment with no row has the reason, and no part.
    found = answers.make(named(), "a part of the event 7 at the moment", fitted, None)
    assert (found["no_answer"], "parts" in found) == ("a part of the event 7 at the moment", False)


def test_update_gives_each_new_moment_its_file_and_the_next_update_makes_no_file(
    tmp_path, monkeypatch
):
    store_of(tmp_path, [EARLIER, VIIRS])
    grid = Grid(west=-60.0, north=-15.0, pixel_deg=1.0, width=5, height=5)
    places = alert_layers.Places(grid, None, None, {}, {}, {})
    layers = alert_inputs.Layers(places, {}, alert_assets.Assets(grid, {}))
    monkeypatch.setattr(alert_inputs, "layers_on", lambda *_: layers)
    monkeypatch.setattr(alert_inputs, "alert_facts", lambda *_: {"advance_m": None})
    monkeypatch.setattr(alert_inputs, "values", lambda *_: {"x": 1.0})
    monkeypatch.setattr(alert_layers, "weather_cell", lambda lat, lon: (0, 0))
    monkeypatch.setattr(weather_fetch, "for_rows", lambda *_: None)
    dry = {name: np.ones((400, 1, 1)) for name in ("wind_kmh", "vpd_kpa", "temp_c", "rain_mm")}
    weather = alert_layers.Weather(date(2024, 5, 1), dry, {})
    monkeypatch.setattr(alert_layers, "read_weather", lambda *_: weather)
    monkeypatch.setattr(alert_layers, "late_weather_inputs", lambda series, today: {"rain": 0.0})
    monkeypatch.setattr(answers, "PARTS", (part("size", {"rank": 0.5}),))
    monkeypatch.setattr(answers, "load_parts", lambda: {"size": {"mark": "m"}, "confidence": None})
    now = AVAILABLE + timedelta(hours=1)
    # The alert of 2 days before has its two moments with no file, and the new alert its first.
    line = answers.update(tmp_path / "store.sqlite", tmp_path, now, None)
    assert line == "answers: 3 new files. No saved part of now: confidence. Run `chispa fit`."
    assert answers.update(tmp_path / "store.sqlite", tmp_path, now, None).startswith(
        "answers: 0 new files."
    )
    first = (int(AVAILABLE.timestamp()), int(T0.timestamp()), VIIRS.lat, VIIRS.lon)
    saved = json.loads(answers.path_of(tmp_path / "answers", "0", first).read_text())
    assert saved["parts"] == {"size": {"rank": 0.5, "model": "m"}}
    assert (saved["near_earlier"]["alert"], saved["inputs"]) == (FIRST_ID, {"x": 1.0, "rain": 0.0})
    assert datetime.fromisoformat(saved["made_at"]) <= datetime.now(UTC)
    assert Path(tmp_path / "answers" / "2024").is_dir()


def test_update_says_why_it_made_no_answer(tmp_path, monkeypatch):
    store_of(tmp_path, [VIIRS])
    monkeypatch.setattr(answers, "load_parts", lambda: dict.fromkeys(("confidence", "size")))
    # The weather of the days before the alert is not on disk: the line says what to do.
    line = answers.update(tmp_path / "store.sqlite", tmp_path, AVAILABLE + timedelta(hours=1), None)
    assert line == "answers: no answer. Run `chispa fetch weather --year 2024` first."
