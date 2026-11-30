"""Tests of the pool of rows and of its rules, with cases small enough for paper."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import numpy as np

from chispa import pool
from chispa.evaluation import pool_rows
from chispa.fusion.fusion import fuse
from chispa.fusion.store import add_detections, open_store, read_detections, replace_fusion
from chispa.grid import Grid
from chispa.inputs import alert_assets, alert_detections, alert_layers, alert_moments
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
    monkeypatch.setattr("chispa.config.ALERT_ACTIVITY_DAYS", 7)
    monkeypatch.setattr("chispa.config.ALERT_NEAR_EARLIER_DAYS", 14)
    monkeypatch.setattr("chispa.config.ALERT_NEAR_EARLIER_M", 1000.0)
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
    rows = pool_rows.input_rows(record, (-np.inf, np.inf))
    assert sorted((row["alert"], row["moment_h"]) for row in rows) == [
        (FIRST_ID, "0"),
        (FIRST_ID, "24"),
        (FIRST_ID + 1, "0"),
        (FIRST_ID + 1, "24"),
    ]
    # A moment after the last time of the pool gives no row.
    cut = GOES.available_at.timestamp() + 3600
    early = pool_rows.input_rows(record, (-np.inf, cut))
    assert sorted((row["alert"], row["moment_h"]) for row in early) == [
        (FIRST_ID, "0"),
        (FIRST_ID, "24"),
        (FIRST_ID + 1, "0"),
    ]
    # The moments after that time are the other rows: no moment is in the two groups.
    later = pool_rows.input_rows(record, (cut, np.inf))
    assert [(row["alert"], row["moment_h"]) for row in later] == [(FIRST_ID + 1, "24")]
    # A row of the file has the head, the marks, the outcomes and then each input.
    row = rows[0] | {"known": False, "matched": True, "size_ha": 0.0, "front_24h": None}
    row |= dict.fromkeys(pool.HOURS, np.inf)
    flat = pool_rows.flat(row, 2024)
    assert list(flat)[: len(pool.HEAD)] == list(pool.HEAD)
    assert flat["first_observed"] == int(EARLIER.observed_at.timestamp())
    # An alert at a group of assets has a mark, and each group has its two inputs.
    assert [flat[name] for name in pool.AT_GROUP] == [False] * len(pool.AT_GROUP)
    assert "buildings_zone_km_log" in flat and "buildings_cells_near_log" in flat


def test_hours_to_a_group_are_those_of_the_first_viirs_pixel_of_the_fire_in_its_zone(monkeypatch):
    monkeypatch.setattr("chispa.config.REACH_HOURS", (12, 24))
    monkeypatch.setattr("chispa.config.REACH_ZONE_CELLS", 1)
    # A grid of 4 by 4 cells of 0.01 degree. The one building cell is (1, 1): its zone has the
    # rows and the columns 0 to 2.
    grid = Grid(west=0.0, north=0.04, pixel_deg=0.01, width=4, height=4)
    cells = np.zeros((4, 4), dtype=bool)
    cells[1, 1] = True
    assets = alert_assets.groups_of({"buildings": cells}, grid)
    hour = 3600.0
    start = datetime(2024, 6, 1, tzinfo=UTC).timestamp()
    detections = {
        "family": np.array(["viirs", "viirs", "abi", "viirs"]),
        # Detections 0 to 2 are in cell (1, 1). Detection 3 is in cell (3, 3), out of the zone.
        "lat": np.array([0.025, 0.025, 0.025, 0.005]),
        "lon": np.array([0.015, 0.015, 0.015, 0.035]),
        "observed": start + np.array([11 * hour, 31 * hour, 2 * hour, hour]),
        "available": start + np.array([12 * hour, 32 * hour, 3 * hour, hour]),
        "issued": np.array([7, 7, 7, 7]),
    }
    # Each detection matches the fire 1, which is a counted fire. The alert 7 saw it first.
    matched = ((np.arange(4), np.ones(4, dtype=int)), {"counted": np.array([False, True])})
    rows = [{"alert": 7, "at": start + hour}, {"alert": 8, "at": start + hour}]
    rows.append({"alert": 7, "at": start + 24 * hour})
    late = datetime(2025, 1, 1, tzinfo=UTC).timestamp() - 23 * hour
    rows.append({"alert": 7, "at": late})
    found = pool_rows.with_arrivals(rows, detections, matched, (assets, 2024))
    # The GOES pixel at 2 hours is not VIIRS. The first VIIRS pixel in the zone is at 11 hours:
    # 10 hours after the first moment of the alert, and 13 hours before its second moment.
    assert [row["hours_buildings"] for row in found[:3]] == [10.0, np.inf, -13.0]
    # The longest hours of a question end after the year: the row has no outcome.
    assert found[3]["hours_buildings"] is None


def test_rows_after_the_test_time_have_a_file_only_if_the_map_has_their_outcomes(tmp_path):
    assert pool.read_after(tmp_path, 2026) == []
    row = dict.fromkeys((*pool.HEAD, *pool.MARKS, *pool.OUTCOMES), 1) | {"moment_h": "0"}
    made = {False: ([row, row], 3), True: ([row], 0)}
    lines = pool.write_years(lambda year, after=False: made[after], tmp_path)
    assert lines[-1] == "2026, after the time of the test: 1 rows with a known outcome."
    assert len(pool.read_after(tmp_path, 2026)) == 1
    # With no outcome after the time of the test, the file of an older run goes.
    made[True] = ([], 0)
    pool.write_years(lambda year, after=False: made[after], tmp_path)
    assert pool.read_after(tmp_path, 2026) == []


def test_file_of_a_year_gives_its_rows_again(tmp_path):
    row = dict.fromkeys((*pool.HEAD, *pool.MARKS, *pool.OUTCOMES), 1)
    row |= {"moment_h": "24", "at": 1.5, "advance_m": None, "known": False, "matched": True}
    row |= {"size_ha": 123.456789012345, "front_24h": None, "near_log": 0.1 + 0.2}
    row |= {"only_inpe_goes": False, "near_earlier": True, "lat": -17.5, "lon": -57.5}
    row |= {"first_available": 1.0, "first_lat": -17.5, "first_lon": -57.5}
    pool.write([row, row | {"moment_h": "0", "front_24h": True}], tmp_path / "2024.csv")
    assert pool.read(tmp_path, 2024) == [row, row | {"moment_h": "0", "front_24h": True}]


def test_alert_that_saw_a_fire_first_is_the_alert_of_its_first_detection():
    detections = {
        "issued": np.array([11, 12, 11, 13]),
        "available": np.array([100.0, 50.0, 50.0, 10.0]),
    }
    # Fire 5: detection 0 (time 100) and detection 1 (time 50). Fire 6: detections 1 and 2,
    # the two at time 50. Fire 7 is not a counted fire.
    pairs = (np.array([0, 1, 1, 2, 3]), np.array([5, 5, 6, 6, 7]))
    fires = {"counted": np.array([False] * 5 + [True, True, False])}
    assert pool_rows.seen_first(detections, pairs, fires) == {5: 12, 6: 11}


def test_alert_has_the_area_of_its_largest_new_fire_and_a_known_fire_has_a_mark():
    area_ha = np.array([0.0, 0.0, 0.0, 0.0, 0.0, 50.0, 2000.0, 300.0])
    first = {5: 1, 6: 1, 7: 2}
    rows = [
        {"alert": 1, "own_fires": frozenset({5})},  # It saw the fires 5 and 6 first.
        {"alert": 2, "own_fires": frozenset({7, 5})},  # On fire 5, which alert 1 saw first.
        {"alert": 3, "own_fires": frozenset()},  # No mapped fire.
        {"alert": 4, "own_fires": frozenset({6})},  # On fire 6: a known fire.
    ]
    found = pool_rows.sized(rows, first, area_ha)
    assert [row["known"] for row in found] == [False, True, False, True]
    # The size of an alert is the area of the largest fire that it saw first, or 0.
    assert [row["size_ha"] for row in found] == [2000.0, 300.0, 0.0, 0.0]


def test_event_gets_each_counted_fire_that_it_matches():
    detections = {"event": np.array([1, 1, 2, 3])}
    pairs = (np.array([0, 1, 1, 2, 3]), np.array([5, 5, 6, 5, 9]))
    fires = {"counted": np.array([False] * 5 + [True, True, False, False, False])}
    assert pool_rows.event_fires(detections, pairs, fires) == {
        1: frozenset({5, 6}),
        2: frozenset({5}),
    }


def test_each_detection_gets_its_counted_fires():
    detections = {"event": np.array([1, 1, 2])}
    pairs = (np.array([2, 0, 0, 1]), np.array([6, 5, 6, 9]))  # Detection 0: fires 5 and 6.
    fires = {"counted": np.array([False] * 5 + [True, True, False, False, False])}
    first, fire = pool_rows.detection_fires(detections, pairs, fires)
    assert [fire[first[d] : first[d + 1]].tolist() for d in range(3)] == [[5, 6], [], [6]]
