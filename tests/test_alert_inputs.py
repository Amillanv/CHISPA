"""Tests of the row of an alert at a moment, from a small store that a person can read."""

from dataclasses import replace
from datetime import date, timedelta

import numpy as np

from chispa import config
from chispa.fusion.fusion import fuse
from chispa.fusion.store import add_detections, open_store, read_detections, replace_fusion
from chispa.grid import Grid
from chispa.inputs import alert_assets, alert_detections, alert_inputs, alert_layers, alert_moments
from chispa.sources import weather
from tests.test_fusion import KM, T0, VIIRS

FIRST_ID = 2024 * 10_000_000
# A GOES pixel at the place of VIIRS, 10 minutes after it. CHISPA had it first: 40 minutes
# after T0. Its large footprint puts the later VIIRS pixel, 1.2 km to the north, in its event.
GOES = replace(
    VIIRS,
    sensor_family="abi",
    platform="G19",
    footprint_m=1250.0,
    frp_mw=None,
    observed_at=T0 + timedelta(minutes=10),
    available_at=T0 + timedelta(minutes=40),
)
NIGHT_PASS = replace(
    VIIRS,
    platform="NOAA20",
    lat=VIIRS.lat + 1.2 * KM,
    frp_mw=80.0,
    source_confidence="high",
    observed_at=T0 + timedelta(hours=12),
    available_at=T0 + timedelta(hours=15),
)
# A detection of 2 days before, 500 m to the north: a different alert, and fire activity near.
EARLIER = replace(
    VIIRS,
    lat=VIIRS.lat + 0.5 * KM,
    sensor_family="modis",
    platform="Terra",
    observed_at=T0 - timedelta(days=2),
    available_at=T0 - timedelta(days=2) + timedelta(hours=3),
)
# An alert that starts 200 m south of the region, which ends at latitude -20, and has a later
# pixel 100 m in it: the two are one event.
SOUTH = replace(VIIRS, lat=-20.002, lon=-56.0, platform="NOAA21")
SOUTH_LATER = replace(
    SOUTH,
    lat=-19.999,
    observed_at=T0 + timedelta(hours=2),
    available_at=T0 + timedelta(hours=5),
)
# The region: a box from lat -15 to -20 and from lon -60 to -55.
RINGS = [np.array([(-60.0, -15.0), (-55.0, -15.0), (-55.0, -20.0), (-60.0, -20.0), (-60.0, -15.0)])]
DAYS = (T0 - timedelta(days=30), T0 + timedelta(days=30))


def layers() -> alert_inputs.Layers:
    """Layers of 5 by 5 cells of one degree. The ground is pasture, 30 km from protected land,
    and each cell burned in 2 years."""
    grid = Grid(west=-60.0, north=-15.0, pixel_deg=1.0, width=5, height=5)
    cover = np.full((5, 5), 15, dtype=np.uint8)
    distance = {"indigenous": np.full((5, 5), 50.0), "protected": np.full((5, 5), 30.0)}
    nearest = {"indigenous": np.full((5, 5), 7), "protected": np.full((5, 5), 9)}
    places = alert_layers.Places(grid, cover, np.full((5, 5), 12.0), distance, nearest, {})
    road = np.zeros((5, 5), dtype=bool)
    road[0, 0] = True  # Each group of assets has one cell: the north-west corner of the grid.
    assets = alert_assets.groups_of(dict.fromkeys(config.REACH_GROUPS, road), grid)
    return alert_inputs.Layers(places, {"burned_times": np.full((5, 5), 2.0)}, assets)


def store_of(tmp_path, detections: list):
    """A store with the events of some detections. The ids start with the year 2024."""
    connection = open_store(tmp_path / "store.sqlite")
    add_detections(connection, detections)
    found = read_detections(connection, *DAYS)
    replace_fusion(connection, (FIRST_ID, FIRST_ID + 1000), fuse(found, first_id=FIRST_ID))
    return connection


def record_of(store, tmp_path) -> alert_inputs.Record:
    """A record of the days around T0, with dry weather in each cell and the layers of the test
    for the maps of those days."""
    grid = weather.weather_grid()
    days = {name: np.zeros((500, grid.height, grid.width)) for name in weather.MEASURES}
    dry = alert_layers.Weather(date(2024, 1, 1), days, {})
    span = alert_moments.read(store, RINGS, DAYS)
    return alert_inputs.Record(span, dry, tmp_path, {alert_layers.maps_on(T0.date()): layers()})


def rows_of(record: alert_inputs.Record, until: float | None = None) -> dict:
    """The row, or the reason for no row, of each unit of a record at each moment."""
    seconds = alert_moments.moment_seconds()
    asked = [
        (alert, moment)
        for alert, first in record.span.first.items()
        for moment in alert_moments.MOMENTS
        if until is None or first[0] + seconds[moment] <= until
    ]
    return {(alert, moment): row for alert, moment, row in alert_inputs.rows(record, asked)}


def test_row_of_an_alert_changes_with_the_detections_of_the_moment(tmp_path):
    store = store_of(tmp_path, [EARLIER, GOES, VIIRS, NIGHT_PASS])
    rows = rows_of(record_of(store, tmp_path))
    # Two alerts, each at 30 minutes and at 24 hours after CHISPA had its first detection.
    assert sorted(rows) == [(FIRST_ID, "0"), (FIRST_ID, "24"), (FIRST_ID + 1, "0")] + [
        (FIRST_ID + 1, "24")
    ]
    first, later = (rows[FIRST_ID + 1, moment] for moment in ("0", "24"))
    seconds = int(GOES.available_at.timestamp())
    assert (first["first_available"], first["first_observed"]) == (seconds, seconds - 1800)
    assert (first["first_lat"], first["first_lon"]) == (GOES.lat, GOES.lon)
    assert (first["at"], later["at"]) == (seconds + 1800.0, seconds + 86_400.0)
    # At 30 minutes the alert has one GOES pixel. The detection of 2 days before is near it.
    values = first["inputs"]
    assert (values["has_abi"], values["has_viirs"], values["has_high"]) == (1.0, 0.0, 0.0)
    assert (values["detections_log"], values["near_log"]) == (np.log1p(1), np.log1p(1))
    assert (values["no_power"], values["has_advance"], values["on_pasture"]) == (1.0, 0.0, 1.0)
    assert (first["detections"], first["only_inpe_goes"], first["level"]) == (1, False, 0)
    # At 24 hours it has the two VIIRS passes also: a fire power and a measured advance.
    values = later["inputs"]
    assert (values["has_viirs"], values["families"], values["has_high"]) == (1.0, 2.0, 1.0)
    assert (values["power_log"], values["has_advance"]) == (np.log1p(80.0), 1.0)
    assert (values["polar_passes_log"], values["abi_scans_log"]) == (np.log1p(2), np.log1p(1))
    assert (values["burned_times"], values["rain_30d_log_late"]) == (2.0, 0.0)
    assert (later["detections"], later["level"], later["weather_open_meteo_days"]) == (3, 2, 0)
    assert later["advance_m"] is not None and first["advance_m"] is None
    # Each group of assets has its facts and its two inputs. The cell of the group is the
    # north-west corner of the grid, 2 cells north and 2 cells west of the alert: it is in the
    # square of cells near the alert, and the alert is not in its zone.
    roads = first["assets"]["roads"]
    assert (roads["at_group"], roads["detections_in_zone"], roads["cells"]) == (False, 0, 1)
    assert roads["km"] > 0 and 270 < roads["direction_deg"] < 360
    assert first["inputs"]["roads_zone_km_log"] == np.log1p(roads["km"])
    assert first["inputs"]["roads_cells_near_log"] == np.log1p(1)


def test_only_an_alert_that_starts_in_the_region_is_a_unit(tmp_path):
    store = store_of(tmp_path, [EARLIER, GOES, VIIRS, NIGHT_PASS, SOUTH, SOUTH_LATER])
    record = record_of(store, tmp_path)
    # The alert of the south has a pixel in the region, but its first detection is not in it.
    assert (sorted(record.span.first), record.span.out) == ([FIRST_ID, FIRST_ID + 1], 1)
    assert len(record.span.detections["lat"]) == 5
    # A moment after a last time is not asked.
    until = GOES.available_at.timestamp() + 3600
    assert sorted(rows_of(record, until)) == [
        (FIRST_ID, "0"),
        (FIRST_ID, "24"),
        (FIRST_ID + 1, "0"),
    ]


def test_alert_that_is_a_part_of_an_older_event_at_the_moment_has_no_row(tmp_path):
    # Two alerts, 2.4 km apart. A GOES pixel between them, 6 hours later, merges them.
    north = replace(VIIRS, lat=VIIRS.lat + 2.4 * KM, platform="NOAA20")
    north = replace(north, available_at=VIIRS.available_at + timedelta(minutes=5))
    times = {"observed_at": T0 + timedelta(hours=6), "available_at": T0 + timedelta(hours=7)}
    between = replace(GOES, lat=VIIRS.lat + 1.2 * KM, **times)
    rows = rows_of(record_of(store_of(tmp_path, [VIIRS, north, between]), tmp_path))
    # At 30 minutes each alert has its own event. At 24 hours the second is a part of the first.
    assert (rows[FIRST_ID, "0"]["detections"], rows[FIRST_ID + 1, "0"]["detections"]) == (1, 1)
    assert rows[FIRST_ID, "24"]["detections"] == 3
    assert rows[FIRST_ID + 1, "24"] == f"a part of the event {FIRST_ID} at the moment"


def test_alert_near_a_detection_of_an_earlier_alert_has_the_mark(tmp_path, monkeypatch):
    monkeypatch.setattr("chispa.config.ALERT_NEAR_EARLIER_M", 1000.0)
    monkeypatch.setattr("chispa.config.ALERT_NEAR_EARLIER_DAYS", 14)
    # A second earlier alert, 4 days before and 800 m to the south, from a different sensor.
    other = replace(
        VIIRS,
        lat=-17.5 - 0.8 * KM,
        sensor_family="avhrr",
        platform="NOAA19",
        observed_at=T0 - timedelta(days=4),
        available_at=T0 - timedelta(days=4) + timedelta(hours=3),
    )
    record = record_of(store_of(tmp_path, [other, EARLIER, VIIRS]), tmp_path)
    rows = rows_of(record)
    # The first alert has no detection before it.
    assert (rows[FIRST_ID, "0"]["near_earlier"], rows[FIRST_ID, "0"]["earlier_alert"]) == (
        False,
        None,
    )
    # The nearest to the last alert is the alert of 2 days before. The answer has its detection
    # and its sensor, and it says that two earlier alerts are near.
    mark = rows[FIRST_ID + 2, "0"]["earlier_alert"]
    assert (mark["alert"], mark["hours_before"], mark["detections"]) == (FIRST_ID + 1, 48.0, 1)
    assert (mark["sensor_families"], mark["earlier_alerts"]) == (["modis"], 2)
    assert 495 <= mark["distance_m"] <= 505
    assert rows[FIRST_ID + 2, "0"]["near_earlier"]
    monkeypatch.setattr("chispa.config.ALERT_NEAR_EARLIER_DAYS", 1)
    assert rows_of(record)[FIRST_ID + 2, "0"]["earlier_alert"] is None
    monkeypatch.setattr("chispa.config.ALERT_NEAR_EARLIER_DAYS", 14)
    monkeypatch.setattr("chispa.config.ALERT_NEAR_EARLIER_M", 400.0)
    assert rows_of(record)[FIRST_ID + 2, "0"]["earlier_alert"] is None


def test_place_with_no_weather_has_no_row_and_the_fetch_step_knows_the_cells(tmp_path):
    record = record_of(store_of(tmp_path, [VIIRS]), tmp_path)
    asked = [(FIRST_ID, "0")]
    first, last, cells = alert_inputs.weather_needs(record.span, asked)
    cell = alert_layers.weather_cell(VIIRS.lat, VIIRS.lon)
    # The moment is on 15 August. The weather product is 6 days late, and the longest sum of
    # rain has 90 days: the rows read the days from 11 May to 8 August.
    assert (first, last, cells) == (date(2024, 5, 11), date(2024, 8, 8), {cell})
    record.weather.days["rain_mm"][:, cell[0], cell[1]] = np.nan
    assert rows_of(record)[FIRST_ID, "0"] == alert_inputs.NO_WEATHER


def facts_of(**changes):
    facts = {
        "detections": 1,
        "max_frp_mw": None,
        "extent_km": 0.0,
        "advance_m": None,
        "cover": "forest",
        "people_near": 0.0,
        "protected_km": 0.0,
        "indigenous_km": 0.0,
    }
    return facts | changes


def seen(**changes):
    return {
        "families": {"viirs"},
        "has_high": False,
        "day": 1,
        "local_hour": 12.0,
        "near": 0,
    } | changes


def test_inputs_come_from_the_facts_and_from_what_the_detections_say():
    values = alert_inputs.facts_values(facts_of(), seen())
    assert {"season_sin", "power_log", "extent_km_log", "has_advance"} <= set(values)
    assert (values["has_viirs"], values["has_abi"], values["families"]) == (1.0, 0.0, 1.0)
    assert (values["on_forest"], values["on_pasture"]) == (1.0, 0.0)
    assert (values["no_power"], values["power_log"], values["night"]) == (1.0, 0.0, 0.0)
    assert round(values["detections_log"], 4) == round(float(np.log(2)), 4)


def test_inputs_for_a_night_detection_with_fire_power_and_an_advance():
    values = alert_inputs.facts_values(
        facts_of(max_frp_mw=9.0, advance_m=1500.0, cover=None),
        seen(local_hour=22.0, has_high=True, near=9),
    )
    assert round(values["near_log"], 4) == round(float(np.log(10)), 4)
    assert (values["night"], values["has_high"], values["no_power"]) == (1.0, 1.0, 0.0)
    assert (values["has_advance"], values["on_forest"]) == (1.0, 0.0)
    assert round(values["power_log"], 4) == round(float(np.log(10)), 4)


def test_first_hours_count_the_scans_the_passes_and_the_time_that_the_sensors_saw(monkeypatch):
    monkeypatch.setattr("chispa.config.NIGHT_HOURS", (18, 6))
    hour = 3600.0
    # At longitude -60 the solar time is 4 hours before UTC. Four detections:
    # GOES at 20:00 and 20:05 local (one scan from two sources) and at 21:00, VIIRS at 14:00.
    detections = {
        "observed": np.array([24 * hour, 24 * hour + 300, 25 * hour, 18 * hour]),
        "lon": np.array([-60.0, -60.0, -60.0, -60.0]),
        "family": np.array(["abi", "abi", "abi", "viirs"]),
        "platform": np.array(["GOES16", "GOES16", "GOES16", "NOAA20"]),
    }
    found = alert_detections.first_hours_inputs(detections, np.arange(4))
    # The first detection is at 14:00 at the place: the angle of 14 of 24 hours.
    assert round(found["hour_sin"], 4) == round(float(np.sin(2 * np.pi * 14 / 24)), 4)
    assert round(found["abi_scans_log"], 4) == round(float(np.log(1 + 2)), 4)
    assert round(found["abi_night_scans_log"], 4) == round(float(np.log(1 + 2)), 4)
    assert round(found["polar_passes_log"], 4) == round(float(np.log(1 + 1)), 4)
    assert round(found["span_h_log"], 4) == round(float(np.log(1 + 7)), 4)
    only_goes = alert_detections.first_hours_inputs(detections, np.array([0]))
    assert (only_goes["polar_passes_log"], only_goes["span_h_log"]) == (0.0, 0.0)
    assert set(found) == set(alert_detections.FIRST_HOURS)
    # A second GOES platform in the period of 20:00 adds no scan: the count is of periods.
    detections["platform"][1] = "GOES19"
    again = alert_detections.first_hours_inputs(detections, np.arange(4))
    assert again["abi_scans_log"] == found["abi_scans_log"]
    # The night comes from the configuration: with a night from 21:00, one scan is at night.
    monkeypatch.setattr("chispa.config.NIGHT_HOURS", (21, 6))
    later = alert_detections.first_hours_inputs(detections, np.arange(4))
    assert round(later["abi_night_scans_log"], 4) == round(float(np.log(1 + 1)), 4)


def test_activity_counts_only_the_days_before_and_the_cells_around(monkeypatch):
    monkeypatch.setattr("chispa.config.PANTANAL_BOX", (0.0, 0.0, 1.0, 1.0))
    monkeypatch.setattr("chispa.config.ALERT_ACTIVITY_CELL_DEG", 0.1)
    monkeypatch.setattr("chispa.config.ALERT_ACTIVITY_DAYS", 2)
    day = 86_400.0
    detections = {
        # Day 0: far in time. Day 1 and day 2: near. Day 3: the same day. Day 2: far in space.
        "available": np.array([0.0, day, 2 * day, 3 * day, 2 * day]),
        "lat": np.array([0.55, 0.55, 0.65, 0.55, 0.95]),
        "lon": np.array([0.55, 0.55, 0.45, 0.55, 0.05]),
    }
    counts, place = alert_detections.activity(detections)
    assert alert_detections.near_count(counts, place, 3 * day + 100, 0.55, 0.55) == 2
    assert alert_detections.near_count(counts, place, 0.0, 0.55, 0.55) == 0
