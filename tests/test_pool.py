"""Tests of the pool of rows and of its rules, with cases small enough for paper."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import numpy as np

from chispa.evaluation import pool, pool_rows
from chispa.fusion import fuse
from chispa.inputs import alert_detections, alert_layers, alert_moments
from chispa.store import add_detections, open_store, read_detections, replace_fusion
from tests.test_alert_inputs import EARLIER, FIRST_ID, GOES, NIGHT_PASS, RINGS, record_of, store_of
from tests.test_fusion import VIIRS


def test_first_detection_and_the_sequence_do_not_read_the_sequence_of_the_store():
    detections = {
        "issued": np.array([7, 7, 7, 5]),
        "available": np.array([100.0, 100.0, 90.0, 100.0]),
        "observed": np.array([50.0, 40.0, 80.0, 10.0]),
        "lat": np.array([-17.0, -17.0, -17.0, -18.0]),
        "lon": np.array([-57.0, -57.0, -57.0, -57.0]),
        "source": np.array(["firms"] * 4),
        "platform": np.array(["B", "A", "A", "A"]),
    }
    # Alert 7: the detection that CHISPA had first, also if its observation is the last.
    assert alert_detections.first_of_each(detections) == {5: 3, 7: 2}
    found = alert_detections.in_sequence(detections)
    assert found["available"].tolist() == [90.0, 100.0, 100.0, 100.0]
    assert found["observed"].tolist() == [80.0, 10.0, 40.0, 50.0]
    # The rows in a different sequence give the same answer.
    turned = {name: values[::-1] for name, values in detections.items()}
    assert alert_detections.in_sequence(turned)["observed"].tolist() == [80.0, 10.0, 40.0, 50.0]


def test_an_alert_reads_the_maps_that_existed_on_its_day(monkeypatch):
    monkeypatch.setattr("chispa.config.FRONT_COVER_YEARS_BEFORE", 2)
    monkeypatch.setattr("chispa.config.FRONT_LAST_YEAR_FROM_MONTH", 7)
    monkeypatch.setattr("chispa.config.LANDCOVER_LAST_YEAR", 2024)
    # Before July the newest burned map is that of two years before. From July: the year before.
    assert alert_layers.maps_on(date(2019, 6, 30)) == (2017, 2017)
    assert alert_layers.maps_on(date(2019, 7, 1)) == (2017, 2018)
    # The land cover has no map after its last year.
    assert alert_layers.maps_on(date(2027, 8, 1)) == (2024, 2026)


def test_alert_of_january_reads_the_detections_of_december(tmp_path, monkeypatch):
    monkeypatch.setattr("chispa.config.CONFIDENCE_NEAR_DAYS", 7)
    monkeypatch.setattr("chispa.config.RISK_NEAR_EARLIER_DAYS", 14)
    monkeypatch.setattr("chispa.config.RISK_NEAR_EARLIER_M", 1000.0)
    new_year = datetime(2025, 1, 1, 5, tzinfo=UTC)
    times = [new_year - timedelta(days=9), new_year - timedelta(days=2), new_year]
    found = [replace(VIIRS, observed_at=at, available_at=at + timedelta(hours=3)) for at in times]
    store = open_store(tmp_path / "store.sqlite")
    add_detections(store, found)
    # The fusion makes the events of each year from the detections of that year.
    for year in (2024, 2025):
        span, ids = alert_moments.year_times(year), (year * 10_000_000, year * 10_000_000 + 1000)
        replace_fusion(store, ids, fuse(read_detections(store, *span), first_id=ids[0]))
    span = alert_moments.read(store, RINGS, alert_moments.year_times(2025))
    # The alert of 1 January is the one unit. The two alerts of December are not of the span.
    alert = 2025 * 10_000_000
    assert list(span.first) == [alert]
    # Its fire activity near: the detection of 2 days before, and not that of 9 days before.
    first = span.first[alert]
    assert alert_detections.near_count(span.counts, span.place, first[0], *first[2:]) == 1
    # The earlier alerts near it are the two alerts of December, and the nearest in time counts.
    positions = np.flatnonzero(span.detections["issued"] == alert)
    mark = alert_detections.near_earlier(span.detections, positions, alert)
    assert (mark["earlier_alerts"], mark["distance_m"]) == (2, 0)
    assert mark["alert"] // 10_000_000 == 2024


def test_rows_of_the_pool_are_the_rows_of_the_units_to_a_last_time(tmp_path):
    store = store_of(tmp_path, [EARLIER, GOES, VIIRS, NIGHT_PASS])
    record = record_of(store, tmp_path)
    rows = pool_rows.input_rows(record, None)
    assert sorted((row["alert"], row["moment_h"]) for row in rows) == [
        (FIRST_ID, "0"),
        (FIRST_ID, "24"),
        (FIRST_ID + 1, "0"),
        (FIRST_ID + 1, "24"),
    ]
    # A moment after the last time of the pool gives no row.
    early = pool_rows.input_rows(record, GOES.available_at.timestamp() + 3600)
    assert sorted((row["alert"], row["moment_h"]) for row in early) == [
        (FIRST_ID, "0"),
        (FIRST_ID, "24"),
        (FIRST_ID + 1, "0"),
    ]
    # A row of the file has the head, the marks, the outcomes and then each input.
    row = rows[0] | {"known": False, "matched": True, "size_ha": 0.0, "front_24h": None}
    flat = pool_rows.flat(row, 2024)
    assert list(flat)[: len(pool.HEAD)] == list(pool.HEAD)
    assert flat["first_observed"] == int(EARLIER.observed_at.timestamp())
    # An alert at a group of assets has a mark, and each group has its two inputs.
    assert [flat[name] for name in pool.AT_GROUP] == [False] * len(pool.AT_GROUP)
    assert "buildings_zone_km_log" in flat and "buildings_cells_near_log" in flat


def test_file_of_a_year_gives_its_rows_again(tmp_path):
    row = dict.fromkeys((*pool.HEAD, *pool.MARKS, *pool.OUTCOMES), 1)
    row |= {"moment_h": "24", "at": 1.5, "advance_m": None, "known": False, "matched": True}
    row |= {"size_ha": 123.456789012345, "front_24h": None, "near_log": 0.1 + 0.2}
    row |= {"only_inpe_goes": False, "near_earlier": True, "lat": -17.5, "lon": -57.5}
    row |= {"first_available": 1.0, "first_lat": -17.5, "first_lon": -57.5}
    pool.write([row, row | {"moment_h": "0", "front_24h": True}], tmp_path / "2024.csv")
    assert pool.read(tmp_path, 2024) == [row, row | {"moment_h": "0", "front_24h": True}]
