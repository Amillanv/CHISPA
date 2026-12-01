"""Tests of the families of the raw files, the structure checks and the scan digests.

The files are small cases that the test makes. The helpers of this file make a small raw
folder and its manifest for the tests of the check (`test_raw_check.py`).
"""

import gzip
import hashlib
import io
import json
import pickle
from pathlib import Path

import numpy as np
import pytest

from chispa.sources import fetch, raw_files, weather

DAY = "2026-11-29"
T0, T1, T2 = (f"{DAY}T00:{minute}:00+00:00" for minute in ("00", "10", "20"))
ROWS, COLS = (part.stop - part.start for part in raw_files.goes.MASK_WINDOW)


def write(root: Path, name: str, data: bytes | str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode() if isinstance(data, str) else data)
    return path


def npz_bytes(**arrays) -> bytes:
    buffer = io.BytesIO()
    np.savez_compressed(buffer, **arrays)
    return buffer.getvalue()


def weather_arrays(days: int) -> dict:
    grid = weather.weather_grid()
    return {
        name: np.zeros((days, grid.height, grid.width), np.float32) for name in weather.MEASURES
    }


def wind_array(days: int) -> np.ndarray:
    grid = weather.weather_grid()
    return np.zeros((days * 4, 3, grid.height, grid.width), np.float32)


def mask_arrays(times: list[str]) -> dict:
    count = len(times)
    masks = np.zeros((count, ROWS, COLS), np.uint8)
    return {
        "times": np.array(times),
        "mask": masks,
        "seen": np.array(times),
        "published": np.array(times),
    }


def mask_rows(times: list[str]) -> str:
    return "".join(f"{time},0,0,10,0,0,0,0,0,{time},{time}\r\n" for time in times)


def make_raw(root: Path) -> Path:
    """Make a small raw folder with one file of each role."""
    write(root, "firms/VIIRS_SNPP_SP/2024-01-01_5d.csv", "latitude,longitude,frp\n-18.1,-57.2,3.1")
    write(
        root,
        f"live/polls/{DAY}.csv",
        f"{','.join(raw_files.POLLS_HEADER)}\r\n{T0},pass,end,ok,0\r\n",
    )
    write(
        root,
        f"live/goes_mask/{DAY}.csv",
        ",".join(raw_files.MASK_FIELDS) + "\r\n" + mask_rows([T0, T1]),
    )
    write(root, f"live/goes_mask/2026/{DAY}.npz", npz_bytes(**mask_arrays([T0, T1])))
    write(root, "weather/2026/10.npz", npz_bytes(**weather_arrays(31)))
    write(root, "wind/2026/10.npz", npz_bytes(wind=wind_array(31)))
    write(root, "weather/2026/11.npz.part", npz_bytes(**weather_arrays(3)))
    write(root, "wind/2026/11.npz.part", npz_bytes(wind=wind_array(3)))
    name = "focos_10min_20261129_0000.csv"
    write(
        root,
        f"live/inpe_files/{DAY}.csv",
        f"file,first_seen_at,published_at\r\n{name},{T0},{T0}\r\n",
    )
    write(
        root, f"live/inpe_files/{DAY}/{name}.gz", gzip.compress(b"lat,lon,satelite,data\n", mtime=0)
    )
    write(root, "openmeteo/2026-11-29T000000.json", "[]")
    write(root, "openmeteo/2026-11-29T000000.asked.json", '{"positions": [], "days": []}')
    write(root, ".DS_Store", b"\0\1")
    return root


def make_manifest(root: Path, folder: Path, **more) -> tuple[Path, str]:
    """Write a manifest of the files below the root, as the manifest tool does: no `.part` file.
    Return its path and its SHA-256."""
    files = []
    for path in sorted(root.rglob("*")):
        name = path.relative_to(root).as_posix()
        if path.is_file() and not path.is_symlink() and not name.endswith(".part"):
            data = path.read_bytes()
            files.append(
                {"path": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            )
    body = {"schema_version": 1, "created_at": "2026-11-30T00:00:00+00:00", "algorithm": "sha256"}
    body |= {"repository": "r", "commit": "c", "dataset_path": str(root), "files": files}
    body |= {"file_count": len(files), "total_bytes": sum(entry["bytes"] for entry in files)}
    body |= more
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"raw-{len(list(folder.glob('*.json')))}.json"
    path.write_text(json.dumps(body))
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


EXAMPLES = {
    "firms/VIIRS_NOAA20_SP/2023-01-01_5d.csv": "firms",
    "goes/2024-10-01.csv": "goes",
    "goes_mask/2024/2024-08-15.npz": "goes_mask",
    "inpe/focos_mensal_br_202401.csv": "inpe_csv",
    "inpe/focos_br_todos-sats_2019.zip": "inpe_zip",
    "scars/2023/r00000_c02048.npz": "scars",
    "monitor/2026-10/published.json": "monitor_times",
    "weather/2026/11.npz.part": "weather_part",
    "wind/2026/11.npz": "wind",
    "openmeteo/2026-11-29T232305.asked.json": "openmeteo_asked",
    "openmeteo_previous/2025/2025-01-03_53bf8957.json": "openmeteo_previous",
    "live/firms/MODIS_NRT/2026-11-29.csv": "live_firms",
    "live/goes_mask/2026/2026-11-29.npz": "live_mask",
    "live/inpe_files/2026-11-29/focos_10min_20261129_0000.csv.gz": "live_inpe_file",
    "live/goes_mask/2026/2026-11-29.part.npz": "temporary",
    "inpe/focos_mensal_br_202401.part": "temporary",
    "firms/MODIS_SP/2024-01-01_5d.csv.part": "temporary",
    "osm/roads.part": "temporary",
    "live/goes/.2026-11-30.csv.Ab12Cd": "temporary",
    "live/.DS_Store": "system",
}


def test_each_name_has_the_family_of_its_writer():
    for name, family in EXAMPLES.items():
        assert raw_files.family_of(name)[0].name == family, name
    for name in ("newsource/x.csv", "firms/x.txt", "weather/2026/11.npz.bak", "../firms/a.csv"):
        assert raw_files.family_of(name)[0] is None, name
    assert raw_files.family_of("live/goes/2026-11-29.csv")[1] == {"day": "2026-11-29"}


def test_each_folder_of_a_fetch_and_of_the_poller_has_a_family():
    folders = [*fetch.YEAR_SOURCES, *fetch.FIXED_SOURCES, "openmeteo", "wind"]
    folders += [f"live/{name}" for name in ("firms", "goes", "goes_mask", "inpe", "inpe_files")]
    folders += ["live/polls", "live/texts"]
    for folder in folders:
        assert any(family.pattern.startswith(folder + "/") for family in raw_files.FAMILIES), folder


def problems(family: str, data: bytes) -> list[str]:
    return raw_files.structure(raw_files.FAMILY[family], io.BytesIO(data))


def test_a_csv_file_must_have_its_header_full_rows_and_a_last_line_end():
    good = "polled_at,source,item,result,new_rows\r\nA,firms,B,ok,0\r\n"
    assert problems("live_polls", good.encode()) == []
    assert problems("live_polls", good.replace("new_rows", "rows").encode())
    assert problems("live_polls", (good + "A,firms,B\r\n").encode())
    assert problems("live_polls", good.encode()[:-2]) == [
        "the last line has no line end: a write stopped in the middle"
    ]
    texts = 'sent_at,kind,result,note,text\r\nA,report,ok,"a, b","x, y"\r\n'
    assert problems("live_texts", texts.encode()) == []


def test_a_firms_file_has_no_last_line_end_but_a_full_last_row():
    data = b"latitude,longitude,frp,daynight\n-18.1,-57.2,3.1,D"
    assert problems("firms", data) == []
    # A cut in the middle of a number gives a row with fewer fields.
    assert problems("firms", data[:-3]) == [
        "1 rows have a different number of fields, first at line 2"
    ]
    assert problems("firms", b"lat,lon\n1,2")


def test_an_npz_file_must_have_its_arrays_a_good_crc_and_no_object(monkeypatch):
    good = npz_bytes(**weather_arrays(3))
    assert problems("weather_part", good) == []
    assert problems("weather_part", npz_bytes(wind_kmh=np.zeros((3, 71, 51), np.float32)))
    short = weather_arrays(3) | {"rain_mm": np.zeros((2, 71, 51), np.float32)}
    assert problems("weather_part", npz_bytes(**short)) == [
        "the measures are not days on the weather grid"
    ]
    broken = bytearray(good)
    broken[len(broken) // 3] ^= 0xFF
    assert problems("weather_part", bytes(broken))
    assert problems("weather_part", good[: len(good) // 2])

    def refuse(*_):
        raise AssertionError("the check must not unpickle")

    monkeypatch.setattr(pickle, "load", refuse)
    monkeypatch.setattr(pickle, "loads", refuse)
    objects = npz_bytes(indigenous=np.array([None, 1], dtype=object), protected=np.zeros(2))
    assert problems("protected", objects) == ["the array indigenous holds objects"]


def test_a_gzip_file_that_is_cut_is_a_problem():
    data = gzip.compress(b"lat,lon,satelite,data\n1,2,N,T\n", mtime=0)
    assert problems("live_inpe_file", data) == []
    assert problems("live_inpe_file", data[:-4])


def test_the_scan_digests_keep_the_old_scans_of_a_growing_mask_file():
    def digests(arrays: dict) -> list[str]:
        return raw_files.scan_digests(io.BytesIO(npz_bytes(**arrays)))

    first = digests(mask_arrays([T0]))
    both = digests(mask_arrays([T0, T1]))
    assert both[:1] == first and len(both) == 2 and both[0] != both[1]
    changed = mask_arrays([T0])
    changed["mask"][0, 5, 5] = 30
    assert digests(changed) != first
    older = {"times": np.array([T0]), "mask": mask_arrays([T0])["mask"]}  # No poller times.
    assert digests(older) != first


def test_the_days_of_a_weather_part_and_a_wind_part():
    assert (
        raw_files.days_of(
            raw_files.FAMILY["weather_part"], io.BytesIO(npz_bytes(**weather_arrays(4)))
        )
        == 4
    )
    assert (
        raw_files.days_of(raw_files.FAMILY["wind_part"], io.BytesIO(npz_bytes(wind=wind_array(4))))
        == 4
    )


@pytest.mark.parametrize("header", [["latitude", "longitude"], ["latitude", "longitude", "frp"]])
def test_any_fields_can_be_at_the_place_of_the_mark(header):
    assert raw_files.header_agrees(raw_files.FIRMS_HEADER, header)
    assert not raw_files.header_agrees(raw_files.LIVE_FIRMS_HEADER, header)
