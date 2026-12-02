"""Tests of the check T1 of `chispa model-check`: the pool outcomes again (`docs/method.md`
11.47). Each second function must give the values of the function of the code on synthetic data:
a unit test only."""

import json
import math
import sqlite3
from datetime import UTC, datetime

import numpy as np
import pytest

from chispa import config
from chispa.evaluation import front_alerts, pool_rows
from chispa.inputs import alert_assets
from chispa.trust.model_check import model_outcomes
from chispa.trust.model_check.model_protocol import (
    FAIL,
    NOT_CHECKED,
    NUMERICAL,
    PASS,
    ProtocolError,
    read_protocol,
)
from tests import model_cases as cases

SPEC = {"viirs": "viirs", "front_source": "firms", "front_hours": 24, "tolerance": 1e-9}


def test_the_alert_that_saw_a_fire_first_is_that_of_the_code():
    random = np.random.default_rng(2)
    detections = {"available": random.integers(0, 50, 300).astype(float)}
    detections["issued"] = random.integers(100, 140, 300).astype(float)
    pairs = (random.integers(0, 300, 500), random.integers(1, 30, 500))
    fires = {"counted": np.ones(30, bool)}
    code = pool_rows.seen_first(detections, pairs, fires)
    assert model_outcomes.seen_first(pairs[0], pairs[1], detections) == code


def test_the_zones_are_those_of_the_code(tmp_path):
    random = np.random.default_rng(3)
    count = random.integers(0, 3, (40, 30)).astype(np.int32) * (random.random((40, 30)) < 0.05)
    areas = {"protected": (random.random((40, 30)) < 0.02).astype(np.int32)}
    areas["indigenous"] = (random.random((40, 30)) < 0.02).astype(np.int32) * 7
    np.savez(tmp_path / "b.npz", buildings=count)
    np.savez(tmp_path / "a.npz", **areas)
    groups = {"buildings": [["b.npz", "buildings", 1]]}
    groups["protected"] = [["a.npz", "protected", 1], ["a.npz", "indigenous", 1]]
    found = model_outcomes.group_zones(tmp_path, {"groups": groups, "zone_cells": 1})
    assert np.array_equal(found["buildings"], alert_assets.zone_of(count >= 1))
    either = (areas["protected"] > 0) | (areas["indigenous"] > 0)
    assert np.array_equal(found["protected"], alert_assets.zone_of(either))


def test_front_24h_is_that_of_the_code(tmp_path):
    random, year = np.random.default_rng(5), 2024
    start = datetime(year, 1, 1, tzinfo=UTC).timestamp()
    db = sqlite3.connect(tmp_path / "s.sqlite")
    db.execute(
        "CREATE TABLE detections (id INTEGER, sensor_family TEXT, source TEXT, observed_at TEXT,"
        " available_at TEXT)"
    )
    db.execute("CREATE TABLE memberships (detection_id INTEGER, issued_id INTEGER)")
    pixels = []
    for number in range(200):
        issued, observed = (
            int(random.integers(1, 40)),
            start + float(random.integers(0, 40 * 86_400)),
        )
        available = observed + float(random.integers(600, 30_000))
        source = "firms" if random.random() < 0.8 else "inpe"
        text = [
            datetime.fromtimestamp(one, UTC).isoformat(timespec="seconds")
            for one in (observed, available)
        ]
        db.execute("INSERT INTO detections VALUES (?, 'viirs', ?, ?, ?)", (number, source, *text))
        db.execute("INSERT INTO memberships VALUES (?, ?)", (number, issued))
        if source == "firms":
            pixels.append((issued, observed, available, -18.0, -57.0))
    merges = [
        (int(start + random.integers(0, 40 * 86_400)), int(a), int(b))
        for a, b in random.integers(1, 40, (25, 2))
    ]
    alerts = sorted(
        {(int(a), float(start + random.integers(0, 40 * 86_400))) for a in range(1, 40)}
    )
    pool = {
        "alert": np.array([a for a, _ in alerts], float),
        "first_available": np.array([t for _, t in alerts]),
    }
    found = model_outcomes.front_outcomes(db, year, (pool, np.arange(len(alerts))), merges, SPEC)
    table = np.array(sorted(pixels), float).reshape(-1, 5)
    sizes = front_alerts.front_sizes(alerts, table, merges)[:, 4]  # The column of 24 hours.
    assert [found[at]["front_24h"] for at in range(len(alerts))] == [
        float(size > 0) for size in sizes
    ]


def test_a_paper_case_of_the_own_outcomes():
    # Alert 1 has detections 0 and 1; alert 2 has detection 2 and joins alert 1 at time 50.
    detections = {"issued": np.array([1, 1, 2]), "available": np.array([10.0, 40.0, 30.0])}
    detections["event"] = np.array([7, 7, 7])
    # Detection 0 matches fire 3 (50 ha) first; detection 2 matches fire 4 (90 ha) first, before
    # detection 1 of alert 1.
    position, fire = np.array([0, 2, 1]), np.array([3, 4, 4])
    first = model_outcomes.seen_first(position, fire, detections)
    assert first == {3: 1, 4: 2}
    pool = {"alert": np.array([1.0, 1.0]), "at": np.array([25.0, 60.0])}
    fires = {"area_ha": np.array([0, 0, 0, 50.0, 90.0])}
    matched = (detections, position, fire, first)
    found = model_outcomes.own_outcomes(pool, np.array([0, 1]), matched, ([(50, 2, 1)], fires))
    # At 25 the alert has detection 0 only (fire 3). At 60, after the merge at 50, it also has
    # fire 4, which alert 2 saw first: the alert is on a known fire.
    assert found[0] == {"matched": 1.0, "size_ha": 50.0, "known": 0.0}
    assert found[1] == {"matched": 1.0, "size_ha": 50.0, "known": 1.0}


def test_two_values_with_no_number_agree():
    pool = {"alert": np.array([1.0, 2.0]), "moment_h": np.zeros(2)}
    pool |= {"front_24h": np.array([math.nan, 1.0]), "hours_buildings": np.array([math.inf, 2.0])}
    second = {0: {"front_24h": math.nan, "hours_buildings": math.inf}}
    second[1] = {"front_24h": 1.0, "hours_buildings": 2.5}
    found = model_outcomes.compare(pool, np.array([0, 1]), second, SPEC)
    assert found["outcome"] == FAIL
    assert found["failures"] == ["hours_buildings: 1 rows differ: row 2/0: pool 2.0, second 2.5"]
    second[1]["hours_buildings"] = 2.0
    assert model_outcomes.compare(pool, np.array([0, 1]), second, SPEC)["outcome"] == PASS


def test_a_year_with_no_pool_row_is_not_checked():
    found = model_outcomes.compare({}, np.array([], int), {}, SPEC)
    assert found["outcome"] == NOT_CHECKED
    assert found["notes"] == ["not checked: 0 pool rows of the year, no value compared"]


def test_the_largest_difference_is_that_of_a_value_that_agrees():
    pool = {"alert": np.array([1.0, 2.0]), "moment_h": np.zeros(2)}
    pool["size_ha"] = np.array([2.0, 5.0])
    second = {0: {"size_ha": 2.0 + 4e-10}, 1: {"size_ha": 5.5}}
    found = model_outcomes.compare(pool, np.array([0, 1]), second, SPEC)
    assert found["outcome"] == FAIL
    agrees = abs(2.0 - second[0]["size_ha"])
    assert found["notes"][1] == f"the largest difference of a value that agrees: {agrees}"
    second[1]["size_ha"] = 5.0
    found = model_outcomes.compare(pool, np.array([0, 1]), second, SPEC)
    assert (found["outcome"], found["agreement"]) == (PASS, NUMERICAL)


def test_an_outcome_yes_or_no_must_be_equal():
    pool = {"alert": np.array([1.0]), "moment_h": np.zeros(1)}
    pool |= {"matched": np.array([1.0]), "size_ha": np.array([2.0])}
    second = {0: {"matched": 0.0, "size_ha": 2.5}}
    found = model_outcomes.compare(pool, np.array([0]), second, SPEC | {"tolerance": 1})
    assert found["failures"] == ["matched: 1 rows differ: row 1/0: pool 1.0, second 0.0"]


OUTCOMES = {"years": [2024], "viirs": "viirs", "front_source": "firms", "front_hours": 24}
OUTCOMES |= {"longest_hours": 168, "zone_cells": 1, "groups": {}, "tolerance": 1e-9}


RULES = {"margin_m": 250, "day_margin": 7, "months_before": 1, "min_fire_ha": 10}
RESULTS = {"years": [2024], "rules": RULES | {"size_classes_ha": [10]}, "tables": {}}


def test_the_tolerance_of_the_outcomes_is_finite_and_not_negative(tmp_path):
    path, body = tmp_path / "protocol.json", cases.protocol() | {"results": RESULTS}
    body["outcomes"] = OUTCOMES | {"not_checked": {}}
    assert read_protocol(path, cases.write_json(path, body))["outcomes"]["tolerance"] == 1e-9
    for tolerance in (-1, math.inf):
        body["outcomes"]["tolerance"] = tolerance
        with pytest.raises(ProtocolError, match="a finite tolerance"):
            read_protocol(path, cases.write_json(path, body))


def test_the_outcomes_need_front_hours_and_the_match_rules(tmp_path):
    path, body = tmp_path / "protocol.json", cases.protocol()
    body["outcomes"] = OUTCOMES | {"not_checked": {}}
    with pytest.raises(ProtocolError, match="give the section results"):
        read_protocol(path, cases.write_json(path, body))
    body["results"], body["outcomes"]["front_hours"] = RESULTS, 0
    with pytest.raises(ProtocolError, match="front hours above 0"):
        read_protocol(path, cases.write_json(path, body))
    body["outcomes"]["front_hours"] = 24
    for name, value, message in (("zone_cells", -1, "zone cells"), ("longest_hours", 0, "longest")):
        body["outcomes"] = OUTCOMES | {"not_checked": {}, name: value}
        with pytest.raises(ProtocolError, match=message):
            read_protocol(path, cases.write_json(path, body))
    # The pool column of the front comes from the protocol, not from the configuration of the code.
    assert model_outcomes.front_column({"front_hours": 24}) == "front_24h"
    assert model_outcomes.front_column({"front_hours": 12.0}) == "front_12h"


def test_a_protocol_that_leaves_out_no_outcome_gives_no_entry_all():
    pool = {"hours_buildings": np.zeros(1), "hours_roads": np.zeros(1)}
    spec = {"not_checked": {"hours_roads": "lines"}, "groups": {"buildings": []}}
    assert model_outcomes.excluded(spec | {"not_checked": {}}, {}) == {}
    found = model_outcomes.excluded(spec, pool)
    assert found["all"]["outcome"] == NOT_CHECKED
    assert found["all"]["notes"] == ["not checked: hours_roads: lines"]
    # A column of the pool with no group and no reason is never omitted in silence.
    found = model_outcomes.excluded(spec | {"not_checked": {}}, pool)
    assert found["all"]["notes"] == [
        "not checked: hours_roads: the protocol gives no group and no reason"
    ]


def test_a_year_with_no_detection_in_the_region_gives_empty_columns(tmp_path):
    # The border is a square of one degree. 2023 has no event; the event of 2024 has a detection
    # outside the border; the event of 2025 has a detection in it.
    ring = [[-57.0, -18.0], [-56.0, -18.0], [-56.0, -17.0], [-57.0, -17.0], [-57.0, -18.0]]
    shape = {"type": "Polygon", "coordinates": [ring]}
    (tmp_path / "raw" / "border").mkdir(parents=True)
    text = json.dumps({"features": [{"geometry": shape}]})
    (tmp_path / "raw" / "border" / "pantanal.geojson").write_text(text)
    db = sqlite3.connect(tmp_path / "s.sqlite")
    db.execute(
        "CREATE TABLE detections (id INTEGER, sensor_family TEXT, source TEXT, observed_at TEXT,"
        " available_at TEXT, lat REAL, lon REAL, footprint_m REAL)"
    )
    db.execute(
        "CREATE TABLE memberships (detection_id INTEGER, event_id INTEGER, issued_id INTEGER)"
    )
    for number, (year, lat, lon) in enumerate([(2024, -19.5, -57.5), (2025, -17.5, -56.5)]):
        times = (f"{year}-08-01T12:00:00+00:00", f"{year}-08-01T15:00:00+00:00")
        db.execute(
            "INSERT INTO detections VALUES (?, 'viirs', 'firms', ?, ?, ?, ?, 375)",
            (number, *times, lat, lon),
        )
        event = year * config.EVENT_IDS_OF_A_YEAR + 1
        db.execute("INSERT INTO memberships VALUES (?, ?, ?)", (number, event, event))
    store = tmp_path / "s.sqlite"
    assert len(model_outcomes.year_detections(db, store, 2025)["issued"]) == 1
    for year in (2023, 2024):
        found = model_outcomes.year_detections(db, store, year)
        assert set(found) == set(model_outcomes.FIELDS)
        assert all(len(values) == 0 for values in found.values())
        assert model_outcomes._by_issued(found["issued"]) == {}


def test_a_paper_case_of_the_hours_to_a_group():
    # Alert 10 saw fire 1 first, alert 20 saw fire 2 first. The zone of the buildings is one layer
    # cell; the zone of the protected areas is empty: no fire reaches it.
    west, north, pixel, width, height = model_outcomes._layer()
    zones = {name: np.zeros((height, width), bool) for name in ("buildings", "protected")}
    zones["buildings"][2, 3] = True
    start = datetime(2024, 6, 1, tzinfo=UTC).timestamp()
    # Each detection: its family, its layer cell and its hours after the start.
    seen = [("viirs", 2, 3, 2), ("viirs", 5, 5, 1), ("modis", 2, 3, 0.5), ("viirs", 2, 3, 3)]
    detections = {"family": np.array([family for family, *_ in seen])}
    detections["lat"] = np.array([north - (row + 0.5) * pixel for _, row, _, _ in seen])
    detections["lon"] = np.array([west + (col + 0.5) * pixel for _, _, col, _ in seen])
    detections["observed"] = np.array([start + hours * 3600 for *_, hours in seen])
    # Detections 0 to 2 match fire 1, detection 3 matches fire 2.
    matched = (detections, np.arange(4), np.array([1, 1, 1, 2]), {1: 10, 2: 20})
    last = datetime(2025, 1, 1, tzinfo=UTC).timestamp() - 168 * 3600
    pool = {"alert": np.array([10.0, 20.0, 30.0, 10.0])}
    pool["at"] = np.array([start, start + 3600, start, last + 1])
    reads = (zones, 2024, {"viirs": "viirs", "longest_hours": 168})
    found = model_outcomes.arrivals(pool, np.arange(4), matched, reads)
    # Alert 10: the VIIRS pixel in the zone at 2 hours. The VIIRS pixel at 1 hour is out of the
    # zone, and the pixel at 0.5 hours is not VIIRS.
    assert found[0] == {"hours_buildings": 2.0, "hours_protected": math.inf}
    assert found[1] == {"hours_buildings": 2.0, "hours_protected": math.inf}  # 3 hours less 1.
    assert found[2] == {"hours_buildings": math.inf, "hours_protected": math.inf}  # No fire.
    # The longest hours (168) of the last row end after the year.
    assert sorted(found[3]) == ["hours_buildings", "hours_protected"]
    assert all(math.isnan(value) for value in found[3].values())
