"""Tests of the inputs of an alert: the two paths give one alert the same inputs."""

from dataclasses import replace
from datetime import timedelta

import numpy as np

from chispa import confidence, risk, risk_live
from chispa.evaluation.confidence import moment_rows
from chispa.evaluation.inputs import load_detections
from chispa.evaluation.moments import load_merges
from chispa.fusion import fuse
from chispa.grid import Grid
from chispa.inputs import alert_inputs, alert_layers
from chispa.store import add_detections, open_store, read_detections, replace_fusion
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


def layers() -> alert_inputs.Layers:
    """Layers of 5 by 5 cells of one degree, with a biome from lat -15 to -20, lon -60 to -55.
    The ground is pasture, 30 km from protected land, and each cell burned in 2 years."""
    grid = Grid(west=-60.0, north=-15.0, pixel_deg=1.0, width=5, height=5)
    cover = np.full((5, 5), 15, dtype=np.uint8)
    distance = {"indigenous": np.full((5, 5), 50.0), "protected": np.full((5, 5), 30.0)}
    nearest = {"indigenous": np.full((5, 5), 7), "protected": np.full((5, 5), 9)}
    places = alert_layers.Places(grid, cover, np.full((5, 5), 12.0), distance, nearest, {})
    corners = [(-60.0, -15.0), (-55.0, -15.0), (-55.0, -20.0), (-60.0, -20.0), (-60.0, -15.0)]
    return alert_inputs.Layers(places, [np.array(corners)], {"burned_times": np.full((5, 5), 2.0)})


def store_of(tmp_path, detections: list):
    """A store with the events of some detections. The ids start with the year 2024."""
    connection = open_store(tmp_path / "store.sqlite")
    add_detections(connection, detections)
    found = read_detections(connection, T0 - timedelta(days=30), T0 + timedelta(days=30))
    replace_fusion(connection, (FIRST_ID, FIRST_ID + 1000), fuse(found, first_id=FIRST_ID))
    return connection


def year_path(store, ground: alert_inputs.Layers) -> dict:
    """The inputs of each alert at each moment from the arrays of the year: the validation."""
    detections = load_detections(store, 2024)
    no_fires = ({}, (np.zeros(len(detections["lat"]) + 1, dtype=int), np.array([], dtype=int)))
    rows = moment_rows(detections, load_merges(store, 2024), no_fires, ground.places)
    return {(row["alert"], moment): row for moment, found in rows.items() for row in found}


def store_path(store, ground: alert_inputs.Layers, rows: dict) -> dict:
    """The inputs of the same alerts at the same moments from the store: the live answer."""
    found = {}
    for (alert, moment), row in rows.items():
        start = int(row["at"] - confidence.moment_seconds()[moment])
        waiting = (alert, moment, (start, 0, 0, 0))
        found[alert, moment] = risk_live.read_alert(store, waiting, ground)
    return found


def test_alert_gets_the_same_inputs_from_the_arrays_of_a_year_and_from_the_store(tmp_path):
    store, ground = store_of(tmp_path, [EARLIER, GOES, VIIRS, NIGHT_PASS]), layers()
    of_year = year_path(store, ground)
    of_store = store_path(store, ground, of_year)
    # Two alerts, each at 30 minutes and at 24 hours after CHISPA had its first detection.
    assert sorted(of_year) == [(FIRST_ID, "0"), (FIRST_ID, "24"), (FIRST_ID + 1, "0")] + [
        (FIRST_ID + 1, "24")
    ]
    for key, row in of_year.items():
        live = of_store[key]["values"]
        different = {
            name: (value, live[name])
            for name, value in row["inputs"].items()
            if round(value, risk.DIGITS) != round(live[name], risk.DIGITS)
        }
        assert not different, (key, different)


def test_inputs_of_an_alert_change_with_the_detections_of_the_moment(tmp_path):
    store, ground = store_of(tmp_path, [EARLIER, GOES, VIIRS, NIGHT_PASS]), layers()
    of_store = store_path(store, ground, year_path(store, ground))
    first, later = (of_store[FIRST_ID + 1, moment]["values"] for moment in ("0", "24"))
    # At 30 minutes the alert has one GOES pixel. The detection of 2 days before is near it.
    assert (first["has_abi"], first["has_viirs"], first["has_high"]) == (1.0, 0.0, 0.0)
    assert (first["detections_log"], first["near_log"]) == (np.log1p(1), np.log1p(1))
    assert (first["no_power"], first["has_advance"], first["on_pasture"]) == (1.0, 0.0, 1.0)
    # At 24 hours it has the two VIIRS passes also: a fire power and a measured advance.
    assert (later["has_viirs"], later["families"], later["has_high"]) == (1.0, 2.0, 1.0)
    assert (later["power_log"], later["has_advance"]) == (np.log1p(80.0), 1.0)
    assert (later["polar_passes_log"], later["abi_scans_log"]) == (np.log1p(2), np.log1p(1))
    assert later["burned_times"] == 2.0
