"""Tests of the contract of a part: each part of the list has the functions of a part, and a
new part goes through the answers, the scores and the event record with no change of them."""

import inspect
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import numpy as np

from chispa import config, parts
from chispa.answers import alert_answers, forecast_files
from chispa.evaluation import live_scores, scores
from chispa.fusion.fusion import fuse
from chispa.fusion.store import add_detections, open_store, read_detections, replace_fusion, to_text
from chispa.parts import fit as models
from chispa.service import tools
from tests.test_fusion import T0, VIIRS

# VIIRS was observed at T0, and CHISPA had it 3 hours later. GOES is the same detection of GOES.
GOES = replace(VIIRS, sensor_family="abi", platform="GOES16", footprint_m=1250.0)

# The names that each part has, and the names that a part can have (`parts/__init__.py`).
NECESSARY = ("NAME", "FIELD", "CONDITION", "OUTCOME", "CONFIG", "keys", "name_of", "label")
NECESSARY += ("question", "asked", "outcomes", "baselines", "fit", "values", "answer")
NECESSARY += ("saved_values", "record")
POSSIBLE = (
    "TREES",
    "past",
    "asked_live",
    "live_values",
    "LIVE_VALUE",
    "COLUMNS",
    "columns",
    "kind",
)


def test_each_part_of_the_list_has_the_functions_of_a_part():
    assert len({part.NAME for part in parts.PARTS}) == len(parts.PARTS) == 4
    for part in parts.PARTS:
        absent = [name for name in NECESSARY if not hasattr(part, name)]
        assert not absent, (part.NAME, absent)
        question = part.question()
        assert set(question) == {"part", "unit", "condition", "outcome", "inputs", "config"}
        assert (question["part"], question["condition"]) == (part.NAME, part.CONDITION)
        # Each value of `config.py` that the part names is in the question, thus in its mark.
        assert set(part.CONFIG) <= set(question["config"]) and set(part.CONFIG) <= set(dir(config))
        assert list(inspect.signature(part.answer).parameters) == ["fitted", "row", "older"]
        assert list(inspect.signature(part.record).parameters) == ["saved", "event"]
        for key in part.keys():
            assert isinstance(part.name_of(key), str) and isinstance(part.label(key), str)
            assert part.baselines(key)
        # A part with its own columns says how to fill them, and the other way.
        assert hasattr(part, "COLUMNS") == hasattr(part, "columns")
        assert hasattr(part, "LIVE_VALUE") == hasattr(part, "live_values")


def test_gate_of_an_alert_has_names_of_parts_only():
    assert set(config.ALERT_PARTS) <= set(parts.names())
    assert parts.names() == ("confidence", "size", "front_chance", "reach", "severity", "forecast")


def night_answer(fitted: dict, row: dict, older: None) -> dict:
    return {"chance": row["inputs"]["night"] * 0.5, "rank": row["inputs"]["night"]}


# A new part with the necessary names only: the chance of a fire for an alert of the night.
NIGHT = SimpleNamespace(
    NAME="night",
    FIELD="night",
    CONDITION="each alert",
    OUTCOME="a new fire",
    CONFIG=(),
    keys=lambda: ("0",),
    name_of=lambda key: "one",
    label=lambda key: "30 minutes",
    question=lambda: {"part": "night", "unit": "alert"},
    asked=lambda rows, key: [row for row in rows if row["moment_h"] == key],
    outcomes=lambda rows, key: np.array([row["fire"] for row in rows], dtype=float),
    baselines=lambda key: models.DETECTIONS,
    fit=lambda rows: {"models": {"one": {"base_rate": np.mean([row["fire"] for row in rows])}}},
    values=lambda fitted, rows, key: np.array([row["night"] * 0.5 for row in rows]),
    answer=night_answer,
    saved_values=lambda found, key: models.kinds(found["chance"], found["rank"]),
    record=lambda saved, event: models.each_moment(saved, "night"),
)


def pool_row(year: int, night: float, fire: int) -> dict:
    return {"year": year, "moment_h": "0", "night": night, "fire": fire, "detections_log": 0.0}


def test_new_part_is_in_the_scores_the_answer_file_and_the_record(monkeypatch):
    monkeypatch.setattr(parts, "PARTS", (NIGHT,))
    monkeypatch.setattr(parts, "RULES", ())
    monkeypatch.setattr("chispa.config.POOL_FIT_YEARS", (2019, 2020))
    # Each year: two alerts of the night with a fire, and two of the day with none.
    rows_of = {
        year: [pool_row(year, 1.0, 1), pool_row(year, 1.0, 1), pool_row(year, 0.0, 0)] * 2
        for year in (2019, 2020, 2021)
    }
    table = scores.tables(rows_of)[2020]["scores"]
    of = {(row["year"], row["value"]): row for row in table}
    # The table has the model and its baseline for each year, and the years of the fit together.
    assert (of[2020, "model"]["part"], of[2020, "model"]["auc"]) == ("night", 1.0)
    assert of[2020, "number of detections"]["auc"] == 0.5
    assert of["2019 to 2020", "model"]["rows"] == 12
    # The answer file has the answer of the part, with the mark of its saved file.
    row = {"detections": 1, "lat": -17.5, "lon": -57.5, "only_inpe_goes": False}
    row |= {"earlier_alert": None, "weather_open_meteo_days": 0, "inputs": {"night": 1.0}}
    first = (int(datetime(2026, 11, 1, tzinfo=UTC).timestamp()), 0, -17.5, -57.5)
    named = alert_answers.head(7, "0", first)
    answer = alert_answers.make(named, row, {"night": {"mark": "m1"}}, {})
    assert answer["parts"] == {"night": {"chance": 0.5, "rank": 1.0, "model": "m1"}}
    # The gate of an alert does not have a new part: the event record does not give its answer.
    saved = {"0": answer | {"made_at": "2026-11-01T00:31:00+00:00"}}
    as_of = datetime(2026, 11, 2, tzinfo=UTC)
    assert alert_answers.record_fields(saved, False, as_of) == ({"night": None}, [])
    # With its name in the gate, the record has the answer of the part in the field of the part.
    monkeypatch.setattr("chispa.config.ALERT_PARTS", ("night",))
    fields, notes = alert_answers.record_fields(saved, False, as_of)
    assert (fields["night"]["at_30_minutes"]["chance"], notes) == (0.5, [])
    # The scores of the saved answers read the same answer against the outcome of the pool.
    joined = [pool_row(2026, 1.0, 1) | {"answer": saved["0"]}]
    fitted = {"mark": "m1", "models": {"one": {"base_rate": 0.5}}}
    values = {row["value"] for row in live_scores.model_rows(NIGHT, "0", joined, fitted)}
    assert values == {"percentage", "rank", "number of detections"}


def store_with(tmp_path, monkeypatch, detection) -> None:
    """Make a store with one event, the event 100, and put each folder of the record in a
    test folder."""
    monkeypatch.setattr("chispa.config.STORE_PATH", tmp_path / "store.sqlite")
    monkeypatch.setattr("chispa.config.RAW_DIR", tmp_path)
    monkeypatch.setattr("chispa.config.FORECAST_LIVE_DIR", tmp_path / "forecasts")
    monkeypatch.setattr("chispa.config.ANSWERS_DIR", tmp_path / "answers")
    connection = open_store(tmp_path / "store.sqlite")
    add_detections(connection, [detection])
    found = read_detections(connection, T0, T0 + timedelta(days=1))
    replace_fusion(connection, (100, 200), fuse(found, first_id=100))


def test_event_record_has_the_chance_of_a_front_where_a_forecast_would_be(tmp_path, monkeypatch):
    # An event that only GOES started has no front, thus no forecast of its fronts.
    store_with(tmp_path, monkeypatch, GOES)
    available = T0 + timedelta(hours=3)
    first = (int(available.timestamp()), int(T0.timestamp()), GOES.lat, GOES.lon)
    front = {"chance": 0.3, "rank": 0.6, "model": "f"}
    front |= {"until": to_text(available + timedelta(hours=24))}
    answer = alert_answers.head(100, "0", first) | {"near_earlier": None}
    answer |= {"parts": {"front_chance": front}}
    alert_answers.save(answer, tmp_path / "answers", available + timedelta(minutes=31))
    # The answer of the part is in the field of the forecast, from its file to its end.
    forecast = tools.event_record(100, as_of=T0 + timedelta(hours=4))["forecast"]
    assert forecast["front_chance"]["chance"] == 0.3
    assert tools.event_record(100, as_of=T0 + timedelta(hours=28))["forecast"] is None


def test_event_record_gives_only_the_parts_of_the_gate(tmp_path, monkeypatch):
    store_with(tmp_path, monkeypatch, VIIRS)
    # A look at 3 hours with one front of the event. Its forecast is from 5 hours.
    look, made = (T0 + timedelta(hours=hours) for hours in (3, 5))
    window = {"from": (look + timedelta(hours=6)).isoformat(), "new_ground": 0.3}
    window |= {"to": (look + timedelta(hours=18)).isoformat(), "sectors": {"north": 0.1}}
    front = {"lat": -17.5, "lon": -57.5, "pixels": 4, "events": [100], "hours_12": window}
    found = {"look_at": look.isoformat(), "large_growth_pixels": 10, "fronts": [front]}
    forecast_files.save([found], tmp_path / "forecasts", made)
    as_of = T0 + timedelta(hours=6)
    assert tools.event_record(100, as_of=as_of)["forecast"] is not None
    # With the forecast out of the gate, the record does not give it, and a note says so.
    monkeypatch.setattr("chispa.config.ALERT_PARTS", ("confidence", "severity"))
    record = tools.event_record(100, as_of=as_of)
    assert record["forecast"] is None
    closed = "Not in an alert: size, front_chance, reach, forecast."
    assert sum(note.startswith(closed) for note in record["notes"]) == 1
