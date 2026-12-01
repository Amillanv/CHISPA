"""Tests of the rules that compare two records of one fact.

The consistency rules compare a log with its files. The bucket rule compares each bucket object
with its local file. Each test makes a small raw folder and its manifest in its own folder, and a
listing of the bucket replaces the network. No test reads `data/raw`.
"""

import base64
import hashlib

import numpy as np
import pytest
import requests

from chispa.sources import raw_check, raw_integrity
from tests.test_raw_check import FIRMS, MASK, at, check
from tests.test_raw_files import DAY, T0, T1, T2, make_manifest, make_raw, write
from tests.test_raw_files import mask_arrays as masks
from tests.test_raw_files import mask_rows as rows
from tests.test_raw_files import npz_bytes as npz
from tests.test_raw_files import wind_array as wind

LOG = f"live/goes_mask/{DAY}.csv"
LIST = f"live/inpe_files/{DAY}.csv"
INPE = f"live/inpe_files/{DAY}/focos_10min_20261129_0000.csv.gz"
ASKED = "openmeteo/2026-11-29T000000.asked.json"


def add(root, name: str, data: str) -> None:
    path = root / name
    path.write_bytes(path.read_bytes() + data.encode())


# Each case: a change of the raw folder before its manifest, the level, the path and the text start.
CASES = {
    "mask scan with no log row": (
        lambda root: write(root, MASK, npz(**masks([T0, T1, T2]))),
        ("fail", MASK, f"scans with no row in {LOG}: 1"),
    ),
    "log scan with no mask": (
        lambda root: add(root, LOG, rows([T2])),
        ("review", MASK, f"scans of {LOG} with no mask: 1"),
    ),
    "repeated log row": (
        lambda root: add(root, LOG, rows([T1])),
        ("review", LOG, "rows of the log for a scan that has a row before them: 1"),
    ),
    "scan two times in the mask file": (
        lambda root: write(root, MASK, npz(**masks([T0, T1, T1]))),
        ("review", MASK, "scans that are in the file two or more times: 1"),
    ),
    "listed INPE file absent": (
        lambda root: add(root, LIST, f"focos_10min_20261129_0010.csv,{T1},{T1}\r\n"),
        ("fail", INPE.replace("_0000", "_0010"), "the list of its day has this file"),
    ),
    "INPE file not in the list": (
        lambda root: write(root, LIST, "file,first_seen_at,published_at\r\n"),
        ("review", INPE, "the file is not in the list of its day"),
    ),
    "request file with no answer": (
        lambda root: (root / ASKED.replace(".asked", "")).unlink(),
        ("fail", ASKED, "the request file has no answer file"),
    ),
    "answer with no request file": (
        lambda root: (root / ASKED).unlink(),
        ("info", "openmeteo/", "1 answers have no request file"),
    ),
    "Monitor folder with no published.json": (
        lambda root: write(root, "monitor/2026-10/r00000_c00000.npz", npz(month=np.zeros(2))),
        ("review", "monitor/2026-10/", "the folder has tiles and no published.json"),
    ),
    "weather and wind parts with other days": (
        lambda root: write(root, "wind/2026/11.npz.part", npz(wind=wind(4))),
        ("review", "weather/2026/11.npz.part", "the weather part has 3 days, and the wind part 4"),
    ),
}


@pytest.mark.parametrize("case", CASES)
def test_two_records_of_one_fact_that_do_not_agree_give_a_finding(tmp_path, case):
    change, (level, path, text) = CASES[case]
    root = make_raw(tmp_path / "raw")
    change(root)
    found = check((root, *make_manifest(root, tmp_path / "trust")))
    assert found["areas"]["integrity"] == "pass"
    assert at(found, level)[path].startswith(text)
    assert found["areas"]["consistency"] == ("pass" if level == "info" else level)
    assert found["code"] == {"fail": 4, "review": 3, "info": 0}[level]


@pytest.fixture
def raw(tmp_path):
    root = make_raw(tmp_path / "raw")
    return (root, *make_manifest(root, tmp_path / "trust"))


def listing(root, *names: str) -> dict[str, dict]:
    """Return the bucket objects of local files, as `bucket.list_objects` gives them."""
    objects = {}
    for name in names:
        data = (root / name).read_bytes()
        md5 = base64.b64encode(hashlib.md5(data).digest()).decode()
        objects[name] = {"size": str(len(data)), "md5Hash": md5, "crc32c": "AAAAAA=="}
        objects[name]["generation"] = "1"
    return objects


def with_bucket(raw, monkeypatch, objects: dict) -> dict:
    monkeypatch.setattr(raw_integrity.bucket, "list_objects", lambda: objects)
    return check(raw, bucket=True)


def in_bucket(found: dict, level: str) -> dict[str, str]:
    """Return the bucket findings of one level: an absent file also has an integrity finding."""
    chosen = (one for one in found["findings"] if one["area"] == "bucket")
    return {one["path"]: one["text"] for one in chosen if one["level"] == level}


def test_each_bucket_object_with_the_md5_of_its_local_file_passes(raw, monkeypatch):
    objects = listing(raw[0], FIRMS, "weather/2026/10.npz")
    found = with_bucket(raw, monkeypatch, objects)
    assert found["code"] == 0 and found["areas"]["bucket"] == "pass"
    assert found["bucket"]["objects"] == 2 and found["bucket"]["results"] == {"same": 2}
    assert raw_check.to_json(with_bucket(raw, monkeypatch, objects)) == raw_check.to_json(found)
    objects[FIRMS]["generation"] = "2"
    later = with_bucket(raw, monkeypatch, objects)["bucket"]["inventory_sha256"]
    assert later != found["bucket"]["inventory_sha256"]  # A new generation gives a new inventory.


OTHER_MD5 = base64.b64encode(hashlib.md5(b"x").digest()).decode()


@pytest.mark.parametrize(
    "change, level, text",
    [
        ({"md5Hash": OTHER_MD5}, "fail", "the MD5 is not that of the bucket object (generation 1)"),
        ({"size": "1"}, "fail", "the bucket object has 1 bytes"),
        ({"md5Hash": None}, "review", "the object has no MD5"),
    ],
)
def test_a_bucket_object_that_does_not_agree_gives_a_finding(raw, monkeypatch, change, level, text):
    objects = listing(raw[0], FIRMS)
    objects[FIRMS] = {key: value for key, value in (objects[FIRMS] | change).items() if value}
    found = with_bucket(raw, monkeypatch, objects)
    assert in_bucket(found, level)[FIRMS].startswith(text)
    assert found["areas"]["bucket"] == level and found["code"] == {"fail": 4, "review": 3}[level]


def test_a_local_file_that_only_the_bucket_has_fails_and_a_bucket_only_file_is_a_note(
    raw, monkeypatch
):
    objects = listing(raw[0], FIRMS) | {"../x": {"size": "1"}}
    objects["firms/VIIRS_SNPP_SP/2019-01-01_5d.csv"] = dict(objects[FIRMS])
    (raw[0] / FIRMS).unlink()
    found = with_bucket(raw, monkeypatch, objects)
    assert found["code"] == 4 and found["areas"]["bucket"] == "fail"
    failed = in_bucket(found, "fail")
    assert failed[FIRMS] == "the bucket has the file, but the local file is absent"
    assert failed["'../x'"] == "the object name is not a safe relative path"
    only = in_bucket(found, "info")["firms/VIIRS_SNPP_SP/2019-01-01_5d.csv"]
    assert only == "the file is only in the bucket"


def test_a_listing_that_does_not_come_makes_the_check_of_the_bucket_incomplete(raw, monkeypatch):
    def no_listing():
        raise requests.ConnectionError("no network")

    monkeypatch.setattr(raw_integrity.bucket, "list_objects", no_listing)
    found = check(raw, bucket=True)
    assert found["code"] == 3 and found["areas"]["bucket"] == "review"
    assert found["bucket"] == {"objects": None}
    assert "the check of the bucket is not complete" in at(found, "review")[""]


def test_with_no_bucket_option_the_check_does_not_ask_the_bucket(raw, monkeypatch):
    asked = []
    monkeypatch.setattr(raw_integrity.bucket, "list_objects", lambda: asked.append(1) or {})
    found = check(raw)
    assert not asked and found["bucket"] is None
    assert found["areas"]["bucket"] == "not done: add --bucket"
