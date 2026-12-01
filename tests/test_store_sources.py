"""Tests of the check of the raw rows and of the fires against a store (`store-check --raw`).

Each test makes a small raw folder in its own folder, with real sample rows, and a store from it
with the code of CHISPA (`build.read_raw`, `fires.find_fires`). The check must agree with each
row and each fire, and it must find a change of the store. No test reads `data/`.
"""

import json
import shutil
import sqlite3
from pathlib import Path

import numpy as np
import pytest

from chispa import config
from chispa.fusion import build, fires
from chispa.fusion.store import add_detections, add_fires, open_store, save_log_size
from chispa.grid import pantanal_grid
from chispa.sources import border, burnday, scars
from chispa.trust import store_fires, store_sources
from chispa.trust.raw_manifest import FAIL
from chispa.trust.store_tables import connect
from tests.test_raw_files import npz_bytes, write

SAMPLES = Path(__file__).parent / "samples"
DAY = "2026-11-25"
LIVE_FIRMS = (
    "latitude,longitude,brightness,scan,track,acq_date,acq_time,satellite,instrument,confidence,"
    "version,bright_t31,frp,daynight,first_seen_at\r\n"
    f"-21.35466,-58.69373,320.08,1.38,1.16,{DAY},1229,Terra,MODIS,74,6.1NRT,278.39,20.8,D,"
    f"{DAY}T13:40:18+00:00\r\n"
)
LIVE_GOES = (
    "observed_at,lat,lon,mask,frp_mw,first_seen_at,published_at\r\n"
    f"{DAY}T14:30:00+00:00,-17.220748,-58.371267,10,40.2023,{DAY}T14:41:00+00:00,"
    f"{DAY}T14:40:19+00:00\r\n"
)
# The second row has the date only: INPE writes it for a file with each row at 00:00 UTC (8.10).
LIVE_INPE = (
    "lat,lon,satelite,data,first_seen_at,published_at\r\n"
    f" -17.257740, -58.360900,NOAA-21,{DAY} 16:56:00,{DAY}T20:48:58+00:00,{DAY}T20:20:02+00:00\r\n"
    f" -17.240100, -58.389500,GOES-19,{DAY},{DAY}T00:22:44+00:00,{DAY}T00:20:02+00:00\r\n"
)
POLLS = f"polled_at,source,item,result,new_rows\r\n{DAY}T13:40:05+00:00,firms,MODIS_NRT,ok,1\r\n"
POLLS += f"{DAY}T13:35:05+00:00,firms,MODIS_NRT,ok,0\r\n"


def make_raw(root: Path) -> Path:
    """Make a raw folder with archive files of FIRMS, INPE and the GOES gap fill, and live logs."""
    for name, product in (("VIIRS_SNPP_SP", "VIIRS_SNPP_SP"), ("MODIS_SP", "MODIS_SP")):
        write(
            root, f"firms/{product}/2023-02-01_5d.csv", (SAMPLES / f"firms_{name}.csv").read_text()
        )
    write(root, "firms/GOES_NRT/2023-02-01_2d.csv", (SAMPLES / "firms_GOES_NRT.csv").read_text())
    shutil.copy(SAMPLES / "inpe_202302.csv", write(root, "inpe/focos_mensal_br_202302.csv", ""))
    gap = "observed_at,lat,lon,mask,frp_mw\r\n2024-10-01T12:00:00+00:00,-18.5,-57.25,30,12.5\r\n"
    write(root, "goes/2024-10-01.csv", gap)
    write(root, f"live/firms/MODIS_NRT/{DAY}.csv", LIVE_FIRMS)
    write(root, f"live/goes/{DAY}.csv", LIVE_GOES)
    write(root, f"live/inpe/{DAY}.csv", LIVE_INPE)
    write(root, f"live/polls/{DAY}.csv", POLLS)
    return root


def make_store(raw: Path, path: Path) -> Path:
    """Make a store as a build and an update do: each raw file, then the size of each live log."""
    store = open_store(path)
    for _, detections, _ in build.read_raw(raw):
        add_detections(store, detections)
    for _, log in build.live_logs(raw):
        save_log_size(store, log.relative_to(raw).as_posix(), log.stat().st_size)
    store.close()
    return path


@pytest.fixture
def folder(tmp_path) -> tuple[Path, Path]:
    raw = make_raw(tmp_path / "raw")
    return raw, make_store(raw, tmp_path / "store" / "chispa.sqlite")


def checked(folder: tuple[Path, Path]) -> tuple[set, dict]:
    found, report = store_sources.check(folder[1], folder[0])
    return {(one.path, one.level, one.text) for one in found}, report


def test_a_store_built_from_a_raw_folder_agrees_with_each_raw_row(folder):
    found, report = checked(folder)
    assert found == set()
    counts = {name: family["counts"] for name, family in report["families"].items()}
    assert counts["FIRMS archive"] == {"agrees": 12, "not used": 2, "raw rows": 14}
    assert counts["INPE archive"] == {"agrees": 10, "outside the box": 1, "raw rows": 11}
    for name in ("NOAA gap fill", "FIRMS live", "NOAA live"):
        assert counts[name] == {"agrees": 1, "raw rows": 1}, name
    assert counts["INPE live"] == {"agrees": 2, "raw rows": 2}  # Also the row with the date only.
    assert report["live_logs"] == {"read in full": 3}
    assert {source: one["with no raw row"] for source, one in report["sources"].items()} == {
        "firms": 0,
        "noaa": 0,
        "inpe": 0,
    }


def test_each_difference_of_a_store_from_its_raw_rows_is_found(folder):
    with sqlite3.connect(folder[1]) as store:
        store.execute("UPDATE detections SET frp_mw = frp_mw + 1 WHERE platform = 'SNPP'")
        store.execute("UPDATE detections SET available_at = observed_at WHERE platform = 'GOES16'")
        store.execute("DELETE FROM detections WHERE source = 'firms' AND available_estimated = 0")
        store.execute(
            "INSERT INTO detections SELECT NULL, source, sensor_family, platform, observed_at,"
            " available_at, lat + 0.5, lon, footprint_m, frp_mw, source_confidence,"
            " available_estimated FROM detections WHERE id = (SELECT MIN(id) FROM detections"
            " WHERE source = 'inpe')"
        )
    found, report = checked(folder)
    assert found == {
        ("FIRMS archive", FAIL, "4 rows: differs: frp_mw"),
        ("FIRMS archive", FAIL, "4 rows: differs: available_at"),  # The GOES rows of FIRMS.
        ("NOAA gap fill", FAIL, "1 rows: differs: available_at"),
        ("INPE archive", FAIL, "2 rows: differs: frp_mw"),  # The SNPP rows of INPE.
        ("INPE archive", FAIL, "1 rows: differs: available_at"),  # A GOES-16 row of INPE.
        ("FIRMS live", FAIL, "1 rows: kept, and not in the store"),
        ("inpe", FAIL, "1 detections of the store have no raw row that the rules keep"),
    }
    [example] = report["families"]["NOAA gap fill"]["examples"]["differs: available_at"]
    assert example["raw"]["available_at"] == "2024-10-01T12:30:00+00:00"


def test_a_repeated_key_with_another_value_is_reported_and_the_store_keeps_the_first(tmp_path):
    # Owner decision of 2026-12-01 (docs/sources.md 8.7, rule 16): keep the first row of a key, and
    # keep the report of a later row with another value.
    raw = make_raw(tmp_path / "raw")
    path = raw / "firms/MODIS_SP/2023-02-01_5d.csv"
    header, first = path.read_text().splitlines()[:2]
    again = first.split(",")
    again[header.split(",").index("frp")] = "999.5"
    path.write_text(path.read_text().rstrip("\n") + "\n" + ",".join(again) + "\n")
    store = make_store(raw, tmp_path / "store" / "chispa.sqlite")
    found, report = checked((raw, store))
    assert report["families"]["FIRMS archive"]["counts"]["repeated key, differs: frp_mw"] == 1
    assert found == {("FIRMS archive", "review", "1 rows: repeated key, differs: frp_mw")}
    with sqlite3.connect(store) as connection:
        assert (
            connection.execute("SELECT COUNT(*) FROM detections WHERE frp_mw = 999.5").fetchone()[0]
            == 0
        )


def test_a_live_log_with_rows_after_the_read_is_a_review_and_a_cut_log_a_failure(folder):
    raw = folder[0]
    with (raw / f"live/goes/{DAY}.csv").open("a") as log:
        log.write(LIVE_GOES.splitlines()[1].replace("14:30", "14:40") + "\r\n")
    (raw / f"live/inpe/{DAY}.csv").write_text(LIVE_INPE[:60])
    found, report = checked(folder)
    levels = {path: level for path, level, _ in found if path.startswith("live/")}
    assert levels == {f"live/goes/{DAY}.csv": "review", f"live/inpe/{DAY}.csv": FAIL}
    assert report["live_logs"] == {"read in full": 1, "rows after the read": 1, "cut": 1}


SMALL_BOX = (-57.0, -18.008, -56.992, -18.0)  # About 30 by 30 pixels, and 2 by 2 burn day cells.


def make_fires(root: Path, monkeypatch) -> tuple[Path, Path, np.ndarray]:
    """Make the raw maps of one small year and a store with the fires that CHISPA finds in them.

    Two burned blocks are in the border: one with the month only, one with a burn day in July.
    A third burned block is east of the border: it is no fire."""
    monkeypatch.setattr(config, "PANTANAL_BOX", SMALL_BOX)
    grid = pantanal_grid()
    months = np.zeros((grid.height, grid.width), np.uint8)
    months[2:8, 2:8], months[20:28, 2:10], months[2:6, 20:] = 8, 7, 8
    days = np.zeros((12, 2, 2), np.uint16)
    days[6, 1, 0] = 200  # July, the burn day cell of the second block.
    west, north, east = grid.west - 0.001, grid.north + 0.001, grid.west + 16 * grid.pixel_deg
    south = north - 0.01
    ring = [[west, north], [east, north], [east, south], [west, south], [west, north]]
    geometry = {"type": "MultiPolygon", "coordinates": [[ring]]}
    write(root, "raw/border/pantanal.geojson", json.dumps({"features": [{"geometry": geometry}]}))
    write(root, "raw/scars/2024/r00000_c00000.npz", npz_bytes(month=months))
    for month in range(1, 13):
        day = days[month - 1]
        write(root, f"raw/burnday/2024/{month:02d}.npz", npz_bytes(day=day, uncertainty=day))
    inside = border.rasterize(border.read_rings(root / "raw/border/pantanal.geojson"), grid)
    found, numbers = fires.find_fires(
        months * inside, scars.find_scars(months * inside), grid, days, burnday.burnday_grid()
    )
    store = open_store(root / "store" / "chispa.sqlite")
    add_fires(store, 2024, found)
    store.close()
    write(root, "store/fires/2024.npz", npz_bytes(numbers=numbers))
    return root / "store" / "chispa.sqlite", root / "raw", numbers


def test_the_fires_of_the_store_agree_with_the_raw_maps_and_a_change_is_found(
    tmp_path, monkeypatch
):
    path, raw, numbers = make_fires(tmp_path, monkeypatch)
    grid = pantanal_grid()
    assert store_fires.grids()[0] == (
        grid.west,
        grid.north,
        grid.pixel_deg,
        grid.width,
        grid.height,
    )
    found, report = store_fires.check(connect(path), path.parent / "fires", raw)
    year = report[2024]
    assert found == [] and year["fires"] == 2 and year["areas_exactly_equal"] == 2
    with sqlite3.connect(path) as store:
        rows = store.execute("SELECT month, first_burn_day FROM fires ORDER BY number").fetchall()
    assert set(rows) == {(None, 200), (8, None)}
    assert year["border_sample"]["burned pixels with no fire"]["sampled"] > 0
    with sqlite3.connect(path) as store:
        store.execute("UPDATE fires SET area_ha = area_ha * 1.000001")
        store.execute("UPDATE fires SET first_burn_day = 199 WHERE first_burn_day = 200")
    numbers[0, 0] = 1  # A fire pixel that is not burned.
    write(path.parent, "fires/2024.npz", npz_bytes(numbers=numbers))
    found, _ = store_fires.check(connect(path), path.parent / "fires", raw)
    assert {one.text for one in found} == {
        "1: fire pixels that are not burned",
        "2: areas that differ by more than 1e-09 of the area",
        "1: first burn days that differ",
    }
