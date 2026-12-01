"""Regression tests of the 10 findings of the review of pull request 60 (`chispa store-check`).

Each test failed with the code of commit 4207eba and passes with its correction. Each test makes
its stores and raw files in its own folder. No test reads `data/`.
"""

import sqlite3

import numpy as np
import pytest

from chispa import cli, config, engine
from chispa.fusion.store import open_store
from chispa.trust import store_compare, store_fires, store_inspect, store_sources
from chispa.trust.independent import fires, rows
from chispa.trust.raw_manifest import FAIL
from chispa.trust.store_tables import connect
from tests.test_raw_files import npz_bytes, write
from tests.test_store_check import make_store as make_fused
from tests.test_store_sources import DAY, LIVE_GOES, make_fires, make_raw
from tests.test_store_sources import make_store as make_built


def texts(found: list) -> set[str]:
    return {one.text for one in found}


def test_1_the_tolerances_of_the_check_are_in_config(tmp_path, monkeypatch):
    path, raw, _ = make_fires(tmp_path, monkeypatch)
    with sqlite3.connect(path) as store:
        store.execute("UPDATE fires SET area_ha = area_ha * (1 + 1e-6)")
    assert config.STORE_CHECK_AREA_RELATIVE == config.STORE_CHECK_MARGIN_DEG == 1e-9
    found, _ = store_fires.check(connect(path), path.parent / "fires", raw)
    assert "2: areas that differ by more than 1e-09 of the area" in texts(found)
    monkeypatch.setattr(config, "STORE_CHECK_AREA_RELATIVE", 1e-3)
    assert store_fires.check(connect(path), path.parent / "fires", raw)[0] == []


def test_2_the_raw_check_gives_its_text_report(tmp_path, capsys):
    raw = make_raw(tmp_path / "raw")
    store = make_built(raw, tmp_path / "store" / "chispa.sqlite")
    connection = open_store(store)  # The events of each year: a complete store.
    for year in (2023, 2024, 2026):
        engine.fuse_year(connection, year)
    connection.close()
    with pytest.raises(SystemExit) as stop:
        cli.main(["store-check", str(store), "--raw", str(raw)])
    out = capsys.readouterr().out
    assert stop.value.code == 0 and "FIRMS archive" in out and "Result: PASS" in out


def test_3_a_year_with_a_grid_and_no_row_in_the_table_is_found(tmp_path, monkeypatch):
    path, raw, _ = make_fires(tmp_path, monkeypatch)
    with sqlite3.connect(path) as store:
        store.execute("DELETE FROM fires")
    found, _ = store_fires.check(connect(path), path.parent / "fires", raw)
    assert "1: no fires in the table: the year has a fire grid and scar tiles" in texts(found)


def test_4_a_grid_that_is_absent_on_the_two_sides_is_found(tmp_path):
    stores = (make_fused(tmp_path / "in_use"), make_fused(tmp_path / "rebuilt", reverse=True))
    for path in stores:
        (path.parent / "fires" / "2024.npz").unlink()
    found, report = store_compare.compare(*stores)
    assert report["fire_grids"]["2024"]["text"] == "the grid is absent in the store in use, rebuilt"
    assert ("fires/2024.npz", FAIL) in {(one.path, one.level) for one in found}


def test_5_an_absent_table_gives_a_report_and_no_error(tmp_path):
    path = make_fused(tmp_path / "in_use")
    with sqlite3.connect(path) as store:
        store.execute("DROP TABLE merges")
        store.execute("ALTER TABLE alerts ADD COLUMN note TEXT")
    found, _ = store_inspect.inspect(connect(path))
    assert {
        "the table is absent",
        "NOT CHECKED: the links need the tables alerts, merges",
    } <= texts(found)


def test_6_a_joined_event_that_stopped_must_end_at_the_event_of_the_detection(tmp_path):
    path = make_fused(tmp_path / "in_use")
    with sqlite3.connect(path) as store:  # The joined event 20240000001 stopped in a merge.
        store.execute("UPDATE memberships SET event_id = 20240000002 WHERE issued_id = 20240000001")
    found, _ = store_inspect.inspect(connect(path))
    assert "1 rows: a joined event that stopped, and its merges end at another event" in texts(
        found
    )


def test_7_a_live_row_with_no_time_of_a_first_view_is_not_valid(tmp_path):
    raw = make_raw(tmp_path / "raw")
    line = LIVE_GOES.splitlines()[1].split(",")
    write(
        raw,
        f"live/goes/{DAY}.csv",
        LIVE_GOES.splitlines()[0] + "\r\n" + ",".join(line[:5]) + ",,\r\n",
    )
    store = make_built(raw, tmp_path / "store" / "chispa.sqlite")
    found, report = store_sources.check(store, raw)
    assert report["families"]["NOAA live"]["counts"] == {"not valid": 1, "raw rows": 1}
    assert "1 detections of the store have no raw row that the rules keep" in texts(found)


def test_8_the_schema_result_counts_the_objects(tmp_path):
    stores = (make_fused(tmp_path / "in_use"), make_fused(tmp_path / "rebuilt", reverse=True))
    _, report = store_compare.compare(*stores)
    assert report["schema"]["rows"] == {"in use": 15, "rebuilt": 15}


def test_9_a_tile_past_the_edge_of_the_grid_is_counted(tmp_path):
    write(tmp_path, "scars/2024/r00000_c00000.npz", npz_bytes(month=np.ones((4, 5), np.uint8)))
    months, problems = fires.scar_months(tmp_path / "scars" / "2024", (4, 4))
    assert problems == 16 + 20 and not months.any()  # No pixel covered, and a tile of 20 outside.


def test_10_a_cut_row_with_no_fire_power_is_not_valid():
    firms = {"latitude": "-18.1", "longitude": "-57.2", "scan": "0.4", "track": "0.4"}
    firms |= {"acq_date": "2024-08-01", "acq_time": "512", "satellite": "N", "instrument": "VIIRS"}
    firms |= {"confidence": "n", "frp": None}
    values = store_sources.rules()
    assert rows.firms_row(firms, "VIIRS_SNPP_SP", values)["outcome"] == rows.NOT_VALID
    goes = {"observed_at": "2024-10-01T12:00:00+00:00", "lat": "-18", "lon": "-57", "mask": "10"}
    assert rows.goes_row(goes | {"frp_mw": None}, "GOES16", values)["outcome"] == rows.NOT_VALID
    assert rows.goes_row(goes | {"frp_mw": ""}, "GOES16", values)["outcome"] == rows.KEPT
