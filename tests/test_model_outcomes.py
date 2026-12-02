"""Tests of the check T1 of `chispa model-check`: the pool outcomes again (`docs/method.md`
11.47). Each second function must give the values of the function of the code on synthetic data:
a unit test only."""

import math
import sqlite3
from datetime import UTC, datetime

import numpy as np

from chispa.evaluation import front_alerts, pool_rows
from chispa.inputs import alert_assets
from chispa.trust.model_check import model_outcomes
from chispa.trust.model_check.model_protocol import FAIL, PASS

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
