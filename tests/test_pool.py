"""Tests of the pool of rows and of its rules, with cases small enough for paper."""

from dataclasses import replace
from datetime import date, timedelta

import numpy as np

from chispa import confidence
from chispa.evaluation import pool, pool_rows
from chispa.evaluation.inputs import load_detections
from chispa.evaluation.moments import load_merges
from chispa.inputs import alert_detections, alert_layers
from chispa.sources import weather
from chispa.store import add_detections, open_store
from tests.test_alert_inputs import EARLIER, FIRST_ID, GOES, NIGHT_PASS, layers, store_of
from tests.test_fusion import T0, VIIRS

# An alert that starts 200 m south of the region, which ends at latitude -20, and has a later
# pixel 100 m in it: the two are one event.
SOUTH = replace(VIIRS, lat=-20.002, lon=-56.0, platform="NOAA21")
SOUTH_LATER = replace(
    SOUTH,
    lat=-19.999,
    observed_at=T0 + timedelta(hours=2),
    available_at=T0 + timedelta(hours=5),
)


def sources(tmp_path, detections: dict, ground) -> pool_rows.Sources:
    """Sources with dry weather in each cell, the layers of the test and the activity of the
    detections of a year."""
    grid = weather.weather_grid()
    days = {name: np.zeros((500, grid.height, grid.width)) for name in weather.MEASURES}
    counts, place = alert_detections.activity(detections)
    start = date(2024, 1, 1)
    maps = alert_layers.maps_on(T0.date())
    return pool_rows.Sources(tmp_path, start, days, counts, place, {maps: ground})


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


def test_fire_activity_near_an_alert_of_january_has_the_detections_of_december(
    tmp_path, monkeypatch
):
    monkeypatch.setattr("chispa.config.CONFIDENCE_NEAR_DAYS", 7)
    new_year = T0.replace(year=2025, month=1, day=1)
    old = new_year - timedelta(days=2)
    before = replace(VIIRS, observed_at=old, available_at=old + timedelta(hours=3))
    first = replace(VIIRS, observed_at=new_year, available_at=new_year + timedelta(hours=3))
    store = open_store(tmp_path / "store.sqlite")
    add_detections(store, [before, first])
    times = ((new_year - timedelta(days=7)).timestamp(), (new_year + timedelta(days=2)).timestamp())
    everywhere = lambda lat, lon: np.ones(len(lat), dtype=bool)  # noqa: E731
    counts, place = alert_detections.activity_of(store, times, everywhere)
    at = first.available_at.timestamp()
    assert alert_detections.near_count(counts, place, at, first.lat, first.lon) == 1
    # A detection of 8 days before is not in the days that count.
    old = new_year - timedelta(days=9)
    add_detections(store, [replace(VIIRS, observed_at=old, available_at=old + timedelta(hours=3))])
    counts, place = alert_detections.activity_of(
        store, (times[0] - 5 * 86_400, times[1]), everywhere
    )
    assert alert_detections.near_count(counts, place, at, first.lat, first.lon) == 1


def test_only_an_alert_that_starts_in_the_region_is_a_unit(tmp_path, monkeypatch):
    ground = layers()
    monkeypatch.setattr(alert_layers, "region_rings", lambda raw_dir: ground.rings)
    store = store_of(tmp_path, [EARLIER, GOES, VIIRS, NIGHT_PASS, SOUTH, SOUTH_LATER])
    detections, first, out = pool_rows.units(load_detections(store, 2024), tmp_path)
    # The alert of the south has a pixel in the region, but its first detection is not in it.
    assert (sorted(first), out) == ([FIRST_ID, FIRST_ID + 1], 1)
    assert first[FIRST_ID + 1] == (GOES.available_at.timestamp(), GOES.lat, GOES.lon)
    assert len(detections["lat"]) == 5
    reads = (sources(tmp_path, detections, ground), None)
    rows = pool_rows.input_rows(detections, first, load_merges(store, 2024), reads)
    assert sorted((row["alert"], row["moment_h"]) for row in rows) == [
        (FIRST_ID, "0"),
        (FIRST_ID, "24"),
        (FIRST_ID + 1, "0"),
        (FIRST_ID + 1, "24"),
    ]
    later = next(row for row in rows if (row["alert"], row["moment_h"]) == (FIRST_ID + 1, "24"))
    assert later["at"] == GOES.available_at.timestamp() + confidence.moment_seconds()["24"]
    assert (later["detections"], later["inputs"]["has_viirs"], later["level"]) == (3, 1.0, 2)
    assert later["inputs"]["burned_times"] == 2.0 and later["inputs"]["rain_30d_log_late"] == 0.0
    # A moment after the last time of the pool gives no row.
    until = GOES.available_at.timestamp() + 3600
    early = pool_rows.input_rows(detections, first, load_merges(store, 2024), (reads[0], until))
    assert sorted((row["alert"], row["moment_h"]) for row in early) == [
        (FIRST_ID, "0"),
        (FIRST_ID, "24"),
        (FIRST_ID + 1, "0"),
    ]


def test_file_of_a_year_gives_its_rows_again(tmp_path):
    row = dict.fromkeys((*pool.HEAD, *pool.MARKS, *pool.OUTCOMES), 1)
    row |= {"moment_h": "24", "at": 1.5, "advance_m": None, "known": False, "matched": True}
    row |= {"size_ha": 123.456789012345, "front_24h": None, "near_log": 0.1 + 0.2}
    row |= {"only_inpe_goes": False, "near_earlier": True, "lat": -17.5, "lon": -57.5}
    row |= {"first_available": 1.0, "first_lat": -17.5, "first_lon": -57.5}
    pool.write([row, row | {"moment_h": "0", "front_24h": True}], tmp_path / "2024.csv")
    assert pool.read(tmp_path, 2024) == [row, row | {"moment_h": "0", "front_24h": True}]
