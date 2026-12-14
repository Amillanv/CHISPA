"""Tests of the answer file of an alert at a moment, with cases small enough for paper."""

import json
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from chispa import parts
from chispa.answers import alert_answers
from chispa.fusion.fusion import fuse
from chispa.fusion.store import add_detections, open_store, read_detections, replace_fusion, to_text
from chispa.grid import Grid
from chispa.inputs import alert_assets, alert_inputs, alert_layers
from chispa.sources import weather_fetch
from tests.test_alert_inputs import FIRST_ID, RINGS, store_of
from tests.test_fusion import KM, T0, VIIRS

AVAILABLE = T0 + timedelta(hours=3)  # VIIRS was observed at T0, and CHISPA had it 3 hours later.
FAR = replace(VIIRS, lat=-19.5, platform="NOAA20")
# A detection of 2 days before, 500 m to the north: a different alert, more than the fusion window.
EARLIER = replace(
    VIIRS,
    lat=-17.5 + 0.5 * KM,
    sensor_family="modis",
    platform="Terra",
    observed_at=T0 - timedelta(days=2),
    available_at=T0 - timedelta(days=2) + timedelta(hours=3),
)


@pytest.fixture(autouse=True)
def settings(monkeypatch, tmp_path):
    monkeypatch.setattr("chispa.config.ANSWERS_LIVE_DAYS", 30)
    monkeypatch.setattr("chispa.config.ANSWERS_DIR", tmp_path / "answers")
    monkeypatch.setattr(alert_layers, "region_rings", lambda raw_dir: RINGS)


def part(name: str, found: dict | None) -> SimpleNamespace:
    """A part that gives one answer to each row."""
    return SimpleNamespace(NAME=name, answer=lambda saved, row, *older: found)


def named(moment: str = "0", lat: float = -17.5) -> dict:
    first = (int(AVAILABLE.timestamp()), int(T0.timestamp()), lat, -57.5)
    return alert_answers.head(FIRST_ID, moment, first)


def test_answer_of_an_alert_is_one_file_that_does_not_change(tmp_path):
    made = AVAILABLE + timedelta(minutes=31)
    path = alert_answers.save(named() | {"no_answer": "why"}, tmp_path, made)
    name = "20240815T080000_20240815T050000_-17.50000_-57.50000_0.json"
    assert path == tmp_path / "2024" / name
    saved = json.loads(path.read_text())
    assert (saved["made_at"], saved["moment_at"]) == (to_text(made), "2024-08-15T08:30:00+00:00")
    with pytest.raises(FileExistsError, match="does not change"):
        alert_answers.save(named(), tmp_path, made + timedelta(hours=1))
    # The answer is that of the first save, and no part of a file stays in the folder.
    assert json.loads(path.read_text())["made_at"] == to_text(made)
    assert [one.name for one in path.parent.iterdir()] == [name]
    # Two alerts of one poll at different places have different files.
    assert alert_answers.save(named(lat=-19.5), tmp_path, made) != path


def test_moment_is_due_when_it_came_and_it_has_no_file(tmp_path):
    store, folder = store_of(tmp_path, [VIIRS, FAR]), tmp_path / "answers"

    def due_at(now: datetime) -> list:
        return alert_answers.due(alert_answers.read_span(store, tmp_path, now), now, folder)

    # The two alerts were available 3 hours after T0. The first moment is 30 minutes later.
    assert due_at(AVAILABLE + timedelta(minutes=29)) == []
    assert due_at(AVAILABLE + timedelta(minutes=30)) == [(FIRST_ID, "0"), (FIRST_ID + 1, "0")]
    alert_answers.save(named(), folder, AVAILABLE + timedelta(minutes=31))
    later = due_at(AVAILABLE + timedelta(hours=24))
    assert later == [(FIRST_ID, "24"), (FIRST_ID + 1, "0"), (FIRST_ID + 1, "24")]
    # A moment of more than 30 days before now gets no answer.
    assert due_at(AVAILABLE + timedelta(days=31, hours=1)) == []


def test_file_has_the_answer_of_each_part_and_says_which_part_has_no_file(monkeypatch):
    monkeypatch.setattr(parts, "PARTS", (part("confidence", {"rank": 0.5}), part("size", None)))
    row = {"detections": 2, "lat": -17.123456, "lon": -57.5, "only_inpe_goes": False}
    row |= {"earlier_alert": None, "weather_open_meteo_days": 0, "inputs": {"x": 0.123456789}}
    monkeypatch.setattr(parts.severity, "answer", lambda row: {"value": 12.0})
    fitted = {"confidence": {"mark": "abc"}, "size": {"mark": "def"}}
    found = alert_answers.make(named(), row, fitted, {})
    # A part gives its answer with the mark of its saved file. No answer: not its question.
    saved = {"confidence": {"rank": 0.5, "model": "abc"}, "size": None}
    # The severity is a heuristic with fixed rules: it has no saved file and no mark.
    assert found["parts"] == saved | {"severity": {"value": 12.0}}
    assert (found["detections"], found["lat"], found["inputs"]) == (2, -17.12346, {"x": 0.123457})
    # A part with no saved file of the question of now says so, and the other part answers.
    found = alert_answers.make(named(), row, fitted | {"confidence": None}, {})
    assert found["parts"]["confidence"] == {"no_answer": alert_answers.OLD_PART}
    # A moment with no row has the reason, and no part.
    found = alert_answers.make(named(), "a part of the event 7 at the moment", fitted, {})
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
    monkeypatch.setattr(parts, "PARTS", (part("size", {"rank": 0.5}),))
    monkeypatch.setattr(parts.severity, "answer", lambda row: {"value": 12.0})
    monkeypatch.setattr(
        alert_answers, "load_parts", lambda: {"size": {"mark": "m"}, "confidence": None}
    )
    now = AVAILABLE + timedelta(hours=1)
    # The alert of 2 days before has its two moments with no file, and the new alert its first.
    line = alert_answers.update(tmp_path / "store.sqlite", tmp_path, now, None)
    assert line == "answers: 3 new files. No saved part of now: confidence. Run `chispa fit`."
    assert alert_answers.update(tmp_path / "store.sqlite", tmp_path, now, None).startswith(
        "answers: 0 new files."
    )
    first = (int(AVAILABLE.timestamp()), int(T0.timestamp()), VIIRS.lat, VIIRS.lon)
    saved = json.loads(alert_answers.path_of(tmp_path / "answers", "0", first).read_text())
    assert saved["parts"] == {"size": {"rank": 0.5, "model": "m"}, "severity": {"value": 12.0}}
    assert (saved["near_earlier"]["alert"], saved["inputs"]) == (FIRST_ID, {"x": 1.0, "rain": 0.0})
    assert datetime.fromisoformat(saved["made_at"]) <= datetime.now(UTC)
    assert Path(tmp_path / "answers" / "2024").is_dir()


def test_update_says_why_it_made_no_answer(tmp_path, monkeypatch):
    store_of(tmp_path, [VIIRS])
    monkeypatch.setattr(alert_answers, "load_parts", lambda: dict.fromkeys(("confidence", "size")))
    # The weather of the days before the alert is not on disk: the line says what to do.
    line = alert_answers.update(
        tmp_path / "store.sqlite", tmp_path, AVAILABLE + timedelta(hours=1), None
    )
    assert line == "answers: no answer. Run `chispa fetch weather --year 2024` first."


def saved_parts(moment: str, made: datetime, until: datetime | None = None) -> dict:
    """An answer of the parts for the alert of `named`, complete at a time."""
    parts = {"confidence": {"rank": 0.5, "chance": 0.1, "model": "c"}}
    parts |= {"size": {"limits": [], "model": "s"}}
    parts |= {"reach": {"groups": [], "model": "r"} if moment == "0" else None}
    front = {"chance": 0.3, "rank": 0.6, "model": "f", "until": to_text(until)} if until else None
    facts = {"near_earlier": None, "parts": parts | {"front_chance": front}, "inputs": {"x": 1.0}}
    return named(moment) | facts | {"made_at": to_text(made)}


def event_of_the_alert() -> dict:
    """The detections of the event that the alert of `named` started: two of that alert."""
    seconds = int(AVAILABLE.timestamp())
    found = {"available": np.array([seconds, seconds + 60]), "issued": np.array([FIRST_ID] * 2)}
    found |= {"observed": np.array([seconds - 10_800] * 2)}
    return found | {"lat": np.array([-17.5, -17.6]), "lon": np.array([-57.5, -57.5])}


def test_record_has_the_answers_that_were_complete_at_the_as_of_time(tmp_path):
    until = AVAILABLE + timedelta(hours=24)
    for moment, hours in (("0", 1), ("24", 25)):
        made = AVAILABLE + timedelta(hours=hours)
        alert_answers.save(
            saved_parts(moment, made, until if moment == "0" else None), tmp_path, made
        )
    found = event_of_the_alert()
    assert (
        alert_answers.of_event(tmp_path, found, FIRST_ID, AVAILABLE + timedelta(minutes=40)) == {}
    )
    early = alert_answers.of_event(tmp_path, found, FIRST_ID, AVAILABLE + timedelta(hours=2))
    # The file has the inputs of the answer. The record does not.
    assert list(early) == ["0"] and "inputs" not in early["0"]
    late = alert_answers.of_event(tmp_path, found, FIRST_ID, AVAILABLE + timedelta(hours=26))
    assert list(late) == ["0", "24"]
    # After new older rows in the store, the id can be the id of a different alert of the same
    # poll, at a different place: the files are then not files of that alert.
    other = found | {"lat": found["lat"] - 2.0}
    assert alert_answers.of_event(tmp_path, other, FIRST_ID, AVAILABLE + timedelta(hours=26)) == {}
    # An event with no detection of the alert has no answer.
    assert (
        alert_answers.of_event(tmp_path, found, FIRST_ID + 5, AVAILABLE + timedelta(hours=26)) == {}
    )


def test_record_with_no_answer_gives_the_one_cause(tmp_path, monkeypatch):
    found, minute = event_of_the_alert(), timedelta(minutes=1)

    def why(as_of: datetime) -> str:
        return alert_answers.why_no_file(found, FIRST_ID, as_of, tmp_path)

    # The first file is due 30 minutes after CHISPA had the first detection.
    assert f"due from {to_text(AVAILABLE + 30 * minute)}, 30 minutes" in why(
        AVAILABLE + 29 * minute
    )
    # From that time, the cause is a pass that did not make the file.
    assert why(AVAILABLE + 30 * minute).endswith(
        "The folder of the answers has no file that was complete by this time."
    )
    before, made = why(AVAILABLE + timedelta(hours=2)), AVAILABLE + timedelta(hours=5)
    alert_answers.save(saved_parts("0", made), tmp_path, made)
    assert why(AVAILABLE + timedelta(hours=2)) == before  # A later file changes no earlier note.
    # The region ends at lat -18 here, and this alert started at lat -19.5: it gets no file.
    north = np.array(
        [(-60.0, -15.0), (-55.0, -15.0), (-55.0, -18.0), (-60.0, -18.0), (-60.0, -15.0)]
    )
    monkeypatch.setattr(alert_layers, "region_rings", lambda raw_dir: [north])
    found |= {"lat": found["lat"] - 2.0}
    assert "is not in the Pantanal biome" in why(AVAILABLE + 29 * minute)
    assert "has no detection of that alert" in alert_answers.why_no_file(
        found, FIRST_ID + 5, made, tmp_path
    )


def test_fields_of_the_record_come_from_the_newest_answer_of_each_part():
    until = AVAILABLE + timedelta(hours=24)
    first = saved_parts("0", AVAILABLE + timedelta(hours=1), until)
    later = saved_parts("24", AVAILABLE + timedelta(hours=25))
    del first["inputs"], later["inputs"]
    fields, notes = alert_answers.record_fields({"0": first}, False, AVAILABLE + timedelta(hours=2))
    assert (fields["confidence"]["rank"], fields["confidence"]["model_moment_h"]) == (0.5, "0")
    assert fields["confidence"]["moment_at"] == "2024-08-15T08:30:00+00:00"
    assert list(fields["size_if_fire"]) == ["at_30_minutes"]
    assert list(fields["reach"]) == ["at_30_minutes"]
    # The chance of a front is in the record from the time of its file to its end. It is in
    # the field of the forecast: an event with no front has no forecast.
    assert (fields["forecast"]["front_chance"]["chance"], notes) == (0.3, [])
    # With the second file, the confidence is that of 24 hours. The reach is of 30 minutes only.
    both = {"0": first, "24": later}
    fields, _ = alert_answers.record_fields(both, False, AVAILABLE + timedelta(hours=26))
    assert fields["confidence"]["model_moment_h"] == "24"
    assert list(fields["size_if_fire"]) == ["at_30_minutes", "at_24_hours"]
    assert list(fields["reach"]) == ["at_30_minutes"]
    # After its end the chance of a front is not in the record: the store has the answer.
    assert fields["forecast"] is None
    # An event with a VIIRS pixel of FIRMS has a front: the question has its answer.
    fields, _ = alert_answers.record_fields({"0": first}, True, AVAILABLE + timedelta(hours=2))
    assert fields["forecast"] is None
    # A moment with no row gives a note with the reason, and a part with no saved file is absent.
    no_row = named("24") | {"no_answer": "a part of the event 7 at the moment", "made_at": "x"}
    first["parts"]["size"] = {"no_answer": alert_answers.OLD_PART}
    fields, notes = alert_answers.record_fields({"0": first, "24": no_row}, True, AVAILABLE)
    assert notes == ["No answer of the parts at 24 hours: a part of the event 7 at the moment."]
    assert (fields["size_if_fire"], fields["confidence"]["model_moment_h"]) == (None, "0")


def test_alert_keeps_its_answer_when_its_id_goes_to_an_alert_of_the_same_poll(tmp_path):
    store_of(tmp_path, [VIIRS, FAR])
    folder, now = tmp_path / "answers", AVAILABLE + timedelta(hours=1)
    alert_answers.save(named() | {"no_answer": "why"}, folder, AVAILABLE + timedelta(minutes=31))
    # The store is made again, and the two alerts of the poll have each the id of the other.
    (tmp_path / "again").mkdir()
    store = store_of(tmp_path / "again", [FAR, VIIRS])
    span = alert_answers.read_span(store, tmp_path, now)
    assert (span.first[FIRST_ID][2], span.first[FIRST_ID + 1][2]) == (FAR.lat, VIIRS.lat)
    # The alert with the old id of the saved answer is due for its own answer. The alert of the
    # saved answer has it with its new id.
    assert alert_answers.due(span, now, folder) == [(FIRST_ID, "0")]
    found = {
        "issued": np.array([FIRST_ID + 1]),
        "available": np.array([span.first[FIRST_ID + 1][0]]),
    }
    found |= {"observed": np.array([span.first[FIRST_ID + 1][1]])}
    found |= {"lat": np.array([VIIRS.lat]), "lon": np.array([VIIRS.lon])}
    assert list(alert_answers.of_event(folder, found, FIRST_ID + 1, now)) == ["0"]


def test_alert_of_december_has_its_last_moment_in_a_window_that_starts_in_january(tmp_path):
    late = datetime(2024, 12, 31, 12, tzinfo=UTC)
    old = replace(VIIRS, observed_at=late - timedelta(hours=3), available_at=late)
    connection = open_store(tmp_path / "store.sqlite")
    add_detections(connection, [old])
    found = read_detections(connection, late - timedelta(days=1), late + timedelta(days=1))
    replace_fusion(connection, (FIRST_ID, FIRST_ID + 1000), fuse(found, first_id=FIRST_ID))
    # The window of 30 days starts on 1 January at 06:00. The alert is of 2024, and its moment
    # of 24 hours is on 1 January at 12:00.
    now = datetime(2025, 1, 31, 6, tzinfo=UTC)
    span = alert_answers.read_span(connection, tmp_path, now)
    assert alert_answers.due(span, now, tmp_path / "answers") == [(FIRST_ID, "24")]


def test_alert_that_did_not_start_in_the_region_is_not_due(tmp_path, monkeypatch):
    store = store_of(tmp_path, [VIIRS, FAR])
    # The region ends at lat -18 here: the alert at lat -19.5 is not a unit, and it gets no file.
    north = [
        np.array([(-60.0, -15.0), (-55.0, -15.0), (-55.0, -18.0), (-60.0, -18.0), (-60.0, -15.0)])
    ]
    monkeypatch.setattr(alert_layers, "region_rings", lambda raw_dir: north)
    now = AVAILABLE + timedelta(minutes=30)
    span = alert_answers.read_span(store, tmp_path, now)
    assert alert_answers.due(span, now, tmp_path / "answers") == [(FIRST_ID, "0")]
