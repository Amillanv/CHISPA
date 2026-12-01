"""Tests of the check of a store (`chispa store-check`): the inspection and the comparison.

Each test makes two small stores with the code of CHISPA in its own folder: the same detections,
fused with `engine.fuse_year`, and a fire grid beside each store. A test then changes one store
with SQL, as a defect would, and the check must find the change. No test reads `data/`.
"""

import json
import sqlite3
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from chispa import cli, engine
from chispa.fusion.store import add_detections, add_fires, open_store
from chispa.models import Detection, Fire
from chispa.trust import store_compare, store_inspect
from chispa.trust.raw_manifest import FAIL, ManifestError
from chispa.trust.raw_scope import EXACT, LOGICAL, UNEXPLAINED
from chispa.trust.store_tables import connect

T0 = datetime(2024, 8, 15, 5, 0, tzinfo=UTC)
KM = 1 / 110.574  # One kilometre north, in degrees.
VIIRS = Detection(
    source="firms",
    sensor_family="viirs",
    platform="NOAA20",
    observed_at=T0,
    available_at=T0 + timedelta(hours=3),
    lat=-17.5,
    lon=-57.5,
    footprint_m=200.0,
    frp_mw=5.0,
    source_confidence="nominal",
    available_estimated=True,
)


def later(detection: Detection, minutes: int, **change) -> Detection:
    step = timedelta(minutes=minutes)
    moved = {"observed_at": detection.observed_at + step}
    return replace(detection, **moved, available_at=detection.available_at + step, **change)


# Two events 2 km apart, then a detection between them that merges them, a GOES detection of
# the first event (two families: HIGH), and an event far away with a high confidence (MEDIUM).
DETECTIONS = [
    VIIRS,
    later(VIIRS, 1, lat=-17.5 - 2 * KM),
    later(VIIRS, 60, lat=-17.5 - KM, frp_mw=None),
    later(VIIRS, 70, source="noaa", sensor_family="abi", platform="GOES16", footprint_m=1250.0),
    later(VIIRS, 90, lat=-19.0, lon=-56.0, sensor_family="modis", platform="TERRA"),
    later(VIIRS, 95, lat=-19.0, lon=-56.0 + KM, sensor_family="modis", platform="AQUA"),
]
DETECTIONS[-1] = replace(DETECTIONS[-1], source_confidence="high")
FIRES = [Fire(1, 12.5, 8, None, None), Fire(2, 3.0, None, 210, 212)]
GRID = np.array([[0, 1, 1], [2, 2, 0]], np.int32)


def make_store(folder: Path, reverse: bool = False) -> Path:
    """Make a fused store and its fire grid. `reverse` saves the detections in the other
    sequence and makes the file with another page size: other ids, another file layout."""
    path = folder / "chispa.sqlite"
    store = open_store(path)
    if reverse:
        store.execute("PRAGMA page_size = 1024")
        store.execute("VACUUM")
    add_detections(store, list(reversed(DETECTIONS)) if reverse else DETECTIONS)
    engine.fuse_year(store, 2024)
    add_fires(store, 2024, FIRES)
    store.close()
    (folder / "fires").mkdir()
    np.savez_compressed(folder / "fires" / "2024.npz", numbers=GRID)
    return path


@pytest.fixture
def stores(tmp_path) -> tuple[Path, Path]:
    return make_store(tmp_path / "in_use"), make_store(tmp_path / "rebuilt", reverse=True)


def change(path: Path, *statements: str) -> None:
    with sqlite3.connect(path) as store:
        for statement in statements:
            store.execute(statement)


def compared(stores: tuple[Path, Path]) -> tuple[list, dict]:
    found, report = store_compare.compare(*stores)
    return [(one.path, one.level) for one in found], report["tables"]


def test_two_stores_with_the_same_content_agree_with_other_ids_and_another_layout(stores):
    assert stores[0].read_bytes() != stores[1].read_bytes()
    found, tables = compared(stores)
    assert found == []
    assert tables["detections"]["outcome"] == LOGICAL  # The ids are in the other sequence.
    assert tables["detections"]["counts"]["the same content with another id"] == len(DETECTIONS)
    assert {table: result["outcome"] for table, result in tables.items()} | {
        "detections": EXACT
    } == dict.fromkeys(tables, EXACT)
    with sqlite3.connect(stores[0]) as store:
        merges = store.execute("SELECT COUNT(*) FROM merges").fetchone()[0]
        levels = sorted(row[0] for row in store.execute("SELECT level FROM events"))
    assert merges == 1 and levels == ["HIGH", "MEDIUM"]  # The fixture has a merge and two levels.


def test_a_missing_an_unexpected_and_a_changed_detection_are_found(stores):
    change(
        stores[1],
        "DELETE FROM memberships WHERE detection_id IN"
        " (SELECT id FROM detections WHERE platform = 'AQUA')",
        "DELETE FROM detections WHERE platform = 'AQUA'",
        "INSERT INTO detections (source, sensor_family, platform, observed_at, available_at, lat,"
        " lon, footprint_m, frp_mw, source_confidence, available_estimated) VALUES ('inpe',"
        " 'viirs', 'NOAA21', '2024-08-20T00:00:00+00:00', '2024-08-20T03:00:00+00:00', -18.0,"
        " -57.0, 375.0, NULL, 'nominal', 1)",
        "UPDATE detections SET frp_mw = 5.000000000000001 WHERE platform = 'GOES16'",
    )
    found, tables = compared(stores)
    counts = tables["detections"]["counts"]
    assert counts["only in the store in use"] == 1 and counts["only in the rebuilt store"] == 1
    assert counts["changed: frp_mw"] == 1  # A difference in the last bit of a float is found.
    [example] = tables["detections"]["examples"]["changed: frp_mw"]
    assert example["in use"][3] == 5.0 and example["rebuilt"][3] == 5.000000000000001
    assert ("detections", FAIL) in found and tables["detections"]["outcome"] == UNEXPLAINED


def test_a_changed_time_and_a_wrong_membership_are_found(stores):
    change(
        stores[1],
        "UPDATE detections SET available_at = '2024-08-15T08:00:01+00:00' WHERE id = 6",
        "UPDATE memberships SET event_id = (SELECT MAX(id) FROM events) WHERE detection_id = 6",
    )
    _, tables = compared(stores)
    assert tables["detections"]["counts"]["changed: available_at"] == 1
    # The two events now have other members: each is only on one side, and each of their six
    # members names another event. The joined event of the moved detection did not change.
    assert tables["events"]["counts"]["only in the store in use"] == 2
    assert tables["memberships"]["counts"]["changed: event"] == 6


def test_a_repeated_alert_keeps_its_count_and_the_inspection_finds_it(stores):
    change(stores[1], "INSERT INTO alerts SELECT * FROM alerts LIMIT 1")
    _, tables = compared(stores)
    assert tables["alerts"]["counts"]["only in the rebuilt store"] == 1
    assert tables["alerts"]["rows"] == {"in use": 5, "rebuilt": 6}
    found, _ = store_inspect.inspect(connect(stores[1]))
    assert {one.text for one in found if one.path == "alerts"} == {
        "1 rows: an alert that does not rise above the alert before it",
        "1 values of (event_id, at, level, families, passes) are in 2 rows",
    }


def test_a_broken_link_is_found_by_the_inspection(stores):
    change(stores[1], "DELETE FROM events WHERE level = 'MEDIUM'")
    found, _ = store_inspect.inspect(connect(stores[1]))
    texts = {one.text for one in found if one.level == FAIL}
    assert "2 rows: a membership of an event that is absent" in texts
    assert "2 rows: an alert of an event that is absent" in texts
    assert compared(stores)[1]["events"]["counts"]["only in the store in use"] == 1


def test_a_table_with_no_comparison_or_an_absent_table_is_not_left_out(stores):
    change(stores[1], "CREATE TABLE notes (text TEXT)", "DROP TABLE stale_years")
    found, tables = compared(stores)
    assert ("notes", FAIL) in found and ("stale_years", FAIL) in found
    assert "stale_years" not in tables and ("schema", "review") in found


def test_a_fire_grid_with_another_number_and_a_changed_fire_are_found(stores):
    np.savez_compressed(stores[1].parent / "fires" / "2024.npz", numbers=GRID * (GRID != 2))
    change(stores[1], "UPDATE fires SET last_burn_day = 213 WHERE number = 2")
    found, report = store_compare.compare(*stores)
    assert report["fire_grids"]["2024"]["pixels_different"] == 2
    assert report["tables"]["fires"]["counts"]["changed: last_burn_day"] == 1
    assert {one.path for one in found} == {"fires", "fires/2024.npz"}


def test_the_inspection_of_a_sound_store_has_no_failure_and_finds_a_broken_rule(stores):
    found, inventory = store_inspect.inspect(connect(stores[0]))
    assert [one for one in found if one.level != "info"] == []
    assert inventory["physical"]["integrity_check"] == ["ok"]
    assert inventory["tables"]["detections"]["missing"] == {"frp_mw": 1}
    change(
        stores[0],
        "UPDATE detections SET frp_mw = -0.5, observed_at = '2024-08-15 05:00:00' WHERE id = 1",
        "UPDATE events SET level = 'HIGH' WHERE level = 'MEDIUM'",
    )
    texts = {one.text for one in store_inspect.inspect(connect(stores[0]))[0]}
    assert {
        "1 rows: a fire power below zero",
        "1 rows: a time that is not UTC text in seconds",
    } <= texts
    assert "1 rows: HIGH with one family, or not HIGH with two" in texts


def test_the_checks_change_no_file_and_make_no_store(stores, tmp_path):
    files = [*stores, *(path.parent / "fires" / "2024.npz" for path in stores)]
    before = [(path.read_bytes(), path.stat().st_mtime_ns) for path in files]
    store_inspect.inspect(connect(stores[0]))
    store_compare.compare(*stores)
    assert [(path.read_bytes(), path.stat().st_mtime_ns) for path in files] == before
    with pytest.raises(ManifestError):
        connect(tmp_path / "absent.sqlite")
    assert not (tmp_path / "absent.sqlite").exists()
    with pytest.raises(sqlite3.OperationalError):  # The connection is for a read only.
        connect(stores[0]).execute("DELETE FROM fires")


def test_the_command_gives_the_report_and_its_exit_code(stores, capsys):
    with pytest.raises(SystemExit) as stop:
        cli.main(["store-check", str(stores[0]), "--rebuilt", str(stores[1]), "--json"])
    report = json.loads(capsys.readouterr().out)
    assert stop.value.code == 0 and report["areas"]["comparison"] == "pass"
    assert report["areas"]["sources"] == "not done: add --raw"
    change(stores[1], "UPDATE detections SET lat = -17.6 WHERE id = 1")
    with pytest.raises(SystemExit) as stop:
        cli.main(["store-check", str(stores[0]), "--rebuilt", str(stores[1])])
    assert stop.value.code == 4 and "UNEXPLAINED DIFFERENCE" in capsys.readouterr().out
    with pytest.raises(SystemExit) as stop:
        cli.main(["store-check", str(stores[0].parent / "absent.sqlite")])
    assert "The check of the store cannot run" in str(stop.value.code)
