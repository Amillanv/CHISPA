"""Tests of one pass of the engine, with cases small enough for paper."""

import csv
from datetime import UTC, datetime, timedelta

import pytest

from chispa import engine
from chispa.fusion.store import add_detections, open_store
from tests.test_fusion import T0, VIIRS

NOW = datetime(2026, 11, 29, 12, tzinfo=UTC)


@pytest.fixture(autouse=True)
def settings(monkeypatch, tmp_path):
    monkeypatch.setattr("chispa.config.ENGINE_LOG_DIR", tmp_path / "engine")
    monkeypatch.setattr("chispa.config.OUTCOMES_CHECK_HOURS", 24)
    monkeypatch.setattr("chispa.config.RAW_DIR", tmp_path)
    monkeypatch.setattr("chispa.config.POOL_DIR", tmp_path / "pool")
    monkeypatch.setattr("chispa.config.STORE_PATH", tmp_path / "store.sqlite")


def log_rows(tmp_path) -> list[dict]:
    """The rows of the log of the engine: it has one file for each day."""
    rows = []
    for path in sorted((tmp_path / "engine").glob("*.csv")):
        with path.open(newline="") as file:
            rows += list(csv.DictReader(file))
    return rows


def test_pass_does_each_step_in_sequence_and_writes_a_row_for_each(monkeypatch, tmp_path):
    done = []

    def step(name: str):
        def run(now, project):
            done.append((name, project))
            return f"{name}: done."

        return run

    monkeypatch.setattr(engine, "STEPS", {name: step(name) for name in ("store", "answers")})
    assert engine.run(NOW, "project") == ["store: done.", "answers: done."]
    assert done == [("store", "project"), ("answers", "project")]
    rows = log_rows(tmp_path)
    assert [(row["pass_at"], row["step"], row["result"]) for row in rows] == [
        ("2026-11-29T12:00:00+00:00", "store", "store: done."),
        ("2026-11-29T12:00:00+00:00", "answers", "answers: done."),
    ]
    # A second pass adds its rows to the log.
    engine.run(NOW + timedelta(minutes=5), None)
    assert len(log_rows(tmp_path)) == 4


def test_step_that_fails_stops_only_the_steps_that_need_it(monkeypatch, tmp_path):
    def fails(now, project):
        raise RuntimeError("The file is absent.")

    def works(now, project):
        return "answers: 1 new files."

    # The forecast fails: the answers do not need it, and the pass continues.
    monkeypatch.setattr(engine, "STEPS", {"forecast": fails, "answers": works})
    assert engine.run(NOW, None) == [
        "forecast: failed. The file is absent.",
        "answers: 1 new files.",
    ]
    # The store fails: each later step reads the store, thus the pass stops. The log has the row.
    monkeypatch.setattr(engine, "STEPS", {"store": fails, "answers": works})
    assert engine.run(NOW, None) == ["store: failed. The file is absent."]
    assert log_rows(tmp_path)[-1]["result"] == "store: failed. The file is absent."


def test_events_are_made_again_only_for_a_year_with_new_detections(tmp_path):
    store = open_store(tmp_path / "store.sqlite")
    assert engine.events_step(NOW, None) == "events: no new detection, no change."
    add_detections(store, [VIIRS])
    store.execute("INSERT INTO stale_years VALUES (?)", (T0.year,))
    store.commit()
    line = engine.events_step(NOW, None)
    assert line.startswith("events: 2024: 1 detections, 1 alerts, 1 events")
    # The mark of the year is gone: the next pass makes no event again.
    assert engine.events_step(NOW, None) == "events: no new detection, no change."


def test_look_for_a_new_month_of_the_map_is_one_time_in_some_hours(monkeypatch, tmp_path):
    months, pulls, made = [10], [], []
    monkeypatch.setattr(engine.monitor, "months_on_disk", lambda year, raw_dir: months[0])
    monkeypatch.setattr(engine.monitor_fires, "pull_maps", lambda *one: pulls.append(one[0]))
    rows = [{"alert": 1}, {"alert": 2}]
    monkeypatch.setattr(engine.pool_rows, "year_rows", lambda *one, after: (rows, 0))
    monkeypatch.setattr(engine.pool, "write_after", lambda *one: made.append(one[2]))
    monkeypatch.setattr(engine, "STEPS", {"outcomes": engine.outcomes_step})
    # With no project of Earth Engine the step can get no map.
    assert engine.run(NOW, None)[0].startswith("outcomes: no look.")
    # The first look: the map has no new month, and the rows stay as they are.
    assert engine.run(NOW, "project") == [
        "outcomes: the map of 2026 has the months to 10, no new month."
    ]
    # One hour later the step is not due. One day later it looks again.
    assert engine.run(NOW + timedelta(hours=1), "project") == ["outcomes: not due."]
    monkeypatch.setattr(engine.monitor_fires, "pull_maps", lambda *one: months.__setitem__(0, 11))
    line = engine.run(NOW + timedelta(hours=25), "project")[0]
    assert line == (
        "outcomes: the map of 2026 has the month 11 now, "
        "and 2 rows after the time of the test have an outcome."
    )
    assert (pulls, made) == ([NOW], [2026])


def test_poller_that_is_late_is_in_the_lines_of_a_pass(monkeypatch):
    status = {"late_at": None, "complete_pass_at": None}
    monkeypatch.setattr(engine.polls, "status", lambda raw_dir, now: status)
    assert engine.poller_step(NOW, None).startswith("poller: LATE. The newest pass with no failure")
    status = {"late_at": (NOW + timedelta(minutes=10)).isoformat(), "complete_pass_at": "12:00"}
    monkeypatch.setattr(engine.polls, "status", lambda raw_dir, now: status)
    assert engine.poller_step(NOW, None) == "poller: the newest pass with no failure: 12:00."
