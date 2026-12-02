"""Tests of the second match rule (method 11.4) and of the check of the result tables of findings 1
to 3: cases on paper, and one small year where the code of `chispa evaluate` and the second
implementation read the same store and must give the same cells."""

import csv
import io
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import numpy as np

from chispa import config
from chispa.evaluation.report import write_tables
from chispa.evaluation.run import evaluate
from chispa.fusion.fusion import fuse
from chispa.fusion.store import add_detections, open_store, read_detections, replace_fusion
from chispa.grid import pantanal_grid
from chispa.trust.independent import match
from chispa.trust.model_check import model_results
from chispa.trust.model_check.model_protocol import FAIL, PASS
from tests.test_fusion import T0, VIIRS

RULES = {"margin_m": 250, "day_margin": 7, "months_before": 1, "min_fire_ha": 10}
RULES |= {"size_classes_ha": [10, 100, 1000, 10000], "decimals": {"share": 4, "percentile": 2}}
FIRES = {"year": 2024, "first_day": np.array([0, 100, 0]), "last_day": np.array([0, 102, 0])}
FIRES["month"] = np.array([0, 4, 4])


def test_the_calendar_of_a_time_on_paper():
    seconds = datetime(2024, 3, 1, 23, 0, tzinfo=UTC).timestamp()  # 2024 is a leap year.
    year, month, day = match.calendar(np.array([seconds]))
    assert (int(year[0]), int(month[0]), int(day[0])) == (2024, 3, 61)


def test_the_match_rule_on_paper():
    # A grid of 0.001 degree at the equator: a footprint of 375 m and the margin of 250 m reach
    # 6 pixels (625 m / 110.6 m, rounded up) on each side of the pixel of a detection.
    grid, numbers = (0.0, 0.0, 0.001, 30, 30), np.zeros((30, 30), dtype=int)
    numbers[10, 16], numbers[10, 4] = 1, 2  # Fire 1: 6 columns east. Fire 2: 6 columns west.
    numbers[10, 17] = 1  # One more pixel of fire 1, 7 columns east: no change.
    base = datetime(2024, 4, 9, tzinfo=UTC).timestamp()  # Day 100 of 2024.
    days = np.array([109, 110, 100]) - 100
    detections = {"lat": np.full(3, -0.0105), "lon": np.full(3, 0.0105)}
    detections |= {"footprint_m": np.full(3, 375.0), "observed": base + days * 86_400.0}
    pairs = match.matches(detections, grid, numbers, FIRES, RULES)
    # Day 109 is the last burn day 102 plus 7: a match. Day 110 is not. Fire 2 has no burn day:
    # each detection of April is in its map month.
    assert sorted(zip(*(one.tolist() for one in pairs), strict=True)) == [
        (0, 1),
        (0, 2),
        (1, 2),
        (2, 1),
        (2, 2),
    ]
    # A detection of a different year matches no fire of this map.
    detections["observed"] = detections["observed"] + 366 * 86_400.0
    assert len(match.matches(detections, grid, numbers, FIRES, RULES)[0]) == 0


def test_a_fire_with_a_detection_of_a_different_fire_is_not_isolated():
    pairs = (np.array([0, 0, 1]), np.array([1, 2, 3]))
    counted = np.array([False, True, True, True])
    assert list(match.isolated(pairs, counted)) == [False, False, False, True]


def tiny_year(tmp_path, monkeypatch) -> tuple:
    """Make a store of 2024 with four detections, four fires in their grid and a border."""
    monkeypatch.setattr(config, "PANTANAL_BOX", (-57.52, -17.52, -57.48, -17.48))
    store_path = tmp_path / "data" / "chispa.sqlite"
    connection = open_store(store_path)
    goes = replace(VIIRS, source="noaa", sensor_family="abi", platform="GOES16", footprint_m=2000.0)

    def at(one: object, delay: timedelta, **more: object) -> object:
        seen = T0 + delay
        return replace(one, observed_at=seen, available_at=seen + timedelta(hours=3), **more)

    found = [
        at(VIIRS, timedelta(0)),
        at(goes, timedelta(hours=1), lat=-17.49, lon=-57.49),
        at(VIIRS, timedelta(days=20), lat=-17.51, lon=-57.51),
        at(VIIRS, timedelta(days=2), lat=-17.485, lon=-57.515),
    ]
    add_detections(connection, found)
    start, end = datetime(2024, 1, 1, tzinfo=UTC), datetime(2025, 1, 1, tzinfo=UTC)
    replace_fusion(
        connection,
        (2024 * 10**7, 2025 * 10**7),
        fuse(read_detections(connection, start, end), first_id=2024 * 10**7),
    )
    grid = pantanal_grid()
    numbers = np.zeros((grid.height, grid.width), dtype=np.int32)
    for number, (lat, lon) in enumerate(
        ((-17.4995, -57.5), (-17.4905, -57.4895), (-17.5105, -57.51), (-17.5, -57.49)), 1
    ):
        row, col = (int(one[0]) for one in grid.rows_cols(np.array([lat]), np.array([lon])))
        numbers[row : row + 3, col : col + 3] = number
    fires = [
        (1, 50.0, 8, 226, 229),
        (2, 20.0, 8, 227, 228),
        (3, 15.0, 9, None, None),
        (4, 5.0, 8, 227, 227),
    ]
    connection.executemany("INSERT INTO fires VALUES (2024, ?, ?, ?, ?, ?)", fires)
    connection.commit()
    (tmp_path / "data" / "fires").mkdir()
    np.savez(tmp_path / "data" / "fires" / "2024.npz", numbers=numbers)
    border = tmp_path / "data" / "raw" / "border"
    border.mkdir(parents=True)
    ring = [
        [-57.53, -17.53],
        [-57.47, -17.53],
        [-57.47, -17.47],
        [-57.53, -17.47],
        [-57.53, -17.53],
    ]
    body = {
        "type": "FeatureCollection",
        "features": [{"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [ring]}}],
    }
    (border / "pantanal.geojson").write_text(json.dumps(body))
    return store_path, tmp_path / "results"


def test_the_second_tables_agree_with_the_code_on_a_small_year(tmp_path, monkeypatch):
    store_path, results = tiny_year(tmp_path, monkeypatch)
    write_tables(evaluate(2024, store_path, store_path.parent / "raw"), 2024, results)
    spec = {"tables": {}}
    spec["tables"]["configurations"] = {
        "key": ["configuration"],
        "columns": [
            "detections",
            "unmatched_detections",
            "fires_found",
            "fire_recall",
            "area_recall",
            "delay_fires",
            "delay_available_h_median",
        ],
    }
    spec["tables"]["events"] = {
        "key": ["final_level"],
        "columns": ["events", "events_matched", "matched_share"],
    }
    spec["tables"]["fire_events"] = {
        "key": ["size_class_ha"],
        "columns": ["fires", "fires_found", "fires_in_one_event"],
    }
    spec["tables"]["merge_gain"] = {
        "key": ["sensor_family", "size_class_ha"],
        "columns": ["fires_found_merged", "fires_found_family", "fires_gained", "fires_later"],
    }
    second = model_results.year_tables(store_path, 2024, RULES)
    found = model_results.compare(second, results / "2024", spec)
    assert found["outcome"] == PASS, found["failures"]
    merged = next(
        row
        for row in second["configurations"]
        if row["configuration"] == "merged, level LOW or higher"
    )
    assert (merged["detections"], merged["unmatched_detections"], merged["fires_found"]) == (
        4,
        1,
        3,
    )
    # A published cell that is changed is a failure.
    path = results / "2024" / "events.csv"
    rows = list(csv.DictReader(io.StringIO(path.read_text())))
    rows[0]["events_matched"] = str(int(rows[0]["events_matched"]) + 1)
    text = io.StringIO()
    writer = csv.DictWriter(text, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    path.write_text(text.getvalue())
    assert model_results.compare(second, results / "2024", spec)["outcome"] == FAIL
