"""Tests of the independent readers of raw rows and of times (`trust/independent/`).

The parsers of CHISPA are the second reader here: on the real sample files of `tests/samples/`,
each row that the independent reader keeps must give the detection that the parser gives, value by
value. The times of a live row are compared with `sources/arrival.py` and `fusion/build.py` on
small poll logs. Each test makes its files in its own folder.
"""

import csv
import zipfile
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from chispa import config
from chispa.fusion import build
from chispa.fusion.store import to_text
from chispa.models import Detection
from chispa.sources import arrival, firms, goes, inpe
from chispa.trust.independent import rows, times
from chispa.trust.store_sources import rules
from tests.test_raw_files import write

SAMPLES = Path(__file__).parent / "samples"
FIRMS_FILES = {"firms_VIIRS_SNPP_SP.csv": "VIIRS_SNPP_SP", "firms_MODIS_SP.csv": "MODIS_SP"}
FIRMS_FILES |= {"firms_GOES_NRT.csv": "GOES_NRT"}
INPE_FILES = ("inpe_202302.csv", "inpe_anual_sample.csv")  # A monthly and an annual form.
KEPT, OUTSIDE, NOT_USED = rows.KEPT, rows.OUTSIDE, rows.NOT_USED
# The outcome of each row of each sample file, in its sequence. A row is outside the box (north of
# 15.5 S), or its satellite is not used (Met10, G16FRP, NOAA-15, MSG-03: docs/sources.md 8.1, 8.3).
EXPECTED = {
    "firms_VIIRS_SNPP_SP.csv": [KEPT] * 4,
    "firms_MODIS_SP.csv": [KEPT] * 4,
    "firms_GOES_NRT.csv": [KEPT, KEPT, NOT_USED, NOT_USED, KEPT, KEPT],
    "inpe_202302.csv": [OUTSIDE] + [KEPT] * 10,
    "inpe_anual_sample.csv": [OUTSIDE, *[KEPT] * 4, NOT_USED, KEPT, NOT_USED],
}
VALUES = ("source", "platform", "sensor_family", "lat", "lon", "footprint_m", "frp_mw")
VALUES += ("source_confidence",)
LIVE = Detection(
    source="firms",
    sensor_family="viirs",
    platform="NOAA20",
    observed_at=datetime(2026, 11, 25, tzinfo=UTC),
    available_at=datetime(2026, 11, 25, 4, tzinfo=UTC),
    lat=-18.0,
    lon=-57.0,
    footprint_m=187.5,
    frp_mw=None,
    source_confidence="nominal",
    available_estimated=False,
)


def read(name: str) -> list[dict]:
    """Return what the independent reader gives for each row of one sample file."""
    values, path = rules(), SAMPLES / name
    if name in FIRMS_FILES:
        return [rows.firms_row(row, FIRMS_FILES[name], values) for row in rows.iter_rows(path)]
    return [rows.inpe_row(row, values) for row in rows.iter_rows(path)]


def as_parsed(detection: dict) -> tuple:
    """Return the values of a detection of the reader in the form of the parser."""
    when, mark = times.archive(detection["observed_at"], detection["sensor_family"], rules())
    values = tuple(detection[name] for name in VALUES)
    return (*values, detection["observed_at"], when, bool(mark))


def of_parser(detection: Detection) -> tuple:
    values = tuple(getattr(detection, name) for name in VALUES)
    times_ = (to_text(detection.observed_at), to_text(detection.available_at))
    return (*values, *times_, detection.available_estimated)


def test_the_reader_gives_the_outcome_of_each_row_of_the_samples():
    assert set(rules()) == {*rows.RULES, *times.RULES}  # Each value that a reader names.
    assert {name: [one["outcome"] for one in read(name)] for name in EXPECTED} == EXPECTED


def test_each_kept_row_gives_the_detection_of_the_parser():
    for name, product in FIRMS_FILES.items():
        parsed, rejected = firms.parse_file(SAMPLES / name, product)
        kept = [as_parsed(one["detection"]) for one in read(name) if one["outcome"] == KEPT]
        assert rejected == 0 and kept == [of_parser(one) for one in parsed], name
    for name in INPE_FILES:
        parsed, rejected, _ = inpe.parse_file(SAMPLES / name)
        kept = [as_parsed(one["detection"]) for one in read(name) if one["outcome"] == KEPT]
        assert rejected == 0 and kept == [of_parser(one) for one in parsed], name


def test_a_goes_row_gives_the_detection_of_the_parser_and_a_bad_class_is_not_valid(tmp_path):
    lines = ["observed_at,lat,lon,mask,frp_mw", "2024-10-01T12:00:00+00:00,-18.5,-57.25,30,12.5"]
    lines += [
        "2024-10-01T12:10:00+00:00,-18.51,-57.26,11,",
        "2024-10-01T12:20:00+00:00,-18,-57,12,1",
    ]
    path = write(tmp_path, "goes/2024-10-01.csv", "\r\n".join(lines) + "\r\n")
    found = [rows.goes_row(row, "GOES16", rules()) for row in rows.iter_rows(path)]
    assert [one["outcome"] for one in found] == [KEPT, KEPT, rows.NOT_VALID]
    assert "not a fire pixel" in found[2]["why"]
    with pytest.raises(KeyError):  # The parser stops on the class 12: the build would stop.
        goes.parse_file(path, "GOES16")
    path.write_text("\r\n".join(lines[:3]) + "\r\n")
    parsed = goes.parse_file(path, "GOES16")
    assert [as_parsed(one["detection"]) for one in found[:2]] == [of_parser(x) for x in parsed]


def test_the_time_of_a_live_goes_or_inpe_row_agrees_with_the_rule_of_the_owner():
    published = datetime(2026, 11, 25, 12, 10, 5, tzinfo=UTC)
    for wait in (0, 60, 15 * 60, 15 * 60 + 1, 3 * 3600):
        seen = published + timedelta(seconds=wait)
        want = arrival.live_available(seen, published)
        found = times.published_file(seen.isoformat(), published.isoformat(), rules())
        assert found == (to_text(want[0]), int(want[1])), wait


def test_the_time_of_a_live_firms_row_agrees_with_the_estimate_after_a_stop(tmp_path):
    # Passes at 00:00 and 00:05 read the product; the pass of 00:10 failed; the poller then
    # stopped to 02:00. A row first seen at 02:00:30 was read late.
    product, day = "VIIRS_NOAA20_NRT", "2026-11-25"
    passes = [("00:00:05", "ok"), ("00:05:05", "ok"), ("00:10:05", "failed: HTTP 500")]
    passes += [("02:00:05", "ok"), ("02:05:05", "ok")]
    log = ["polled_at,source,item,result,new_rows"]
    log += [f"{day}T{clock}+00:00,firms,{product},{result},0" for clock, result in passes]
    write(tmp_path, f"live/polls/{day}.csv", "\r\n".join(log) + "\r\n")
    known = times.Passes(tmp_path / "live" / "polls")
    for seen in ("00:05:30", "00:10:30", "02:00:30", "02:05:30"):
        first = datetime.fromisoformat(f"{day}T{seen}+00:00")
        detection = replace(LIVE, observed_at=first - timedelta(hours=4), available_at=first)
        [want] = build.after_stop([detection], tmp_path, product)
        row = {"first_seen_at": first.isoformat(), "observed_at": to_text(detection.observed_at)}
        found = times.firms_live(row | {"sensor_family": "viirs"}, product, known, rules())
        assert found == (to_text(want.available_at), int(want.available_estimated)), seen
    assert known.answered_before(datetime(2026, 11, 24, tzinfo=UTC), product, rules()) == (
        config.LIVE_START
    )


def test_a_zip_file_gives_the_rows_of_its_one_member(tmp_path):
    archive = tmp_path / "focos_mensal_br_202302.zip"
    with zipfile.ZipFile(archive, "w") as writer:
        writer.writestr("focos_mensal_br_202302.csv", (SAMPLES / "inpe_202302.csv").read_bytes())
    assert list(rows.iter_rows(archive)) == list(rows.iter_rows(SAMPLES / "inpe_202302.csv"))


def test_a_row_that_is_not_valid_says_why():
    with (SAMPLES / "firms_MODIS_SP.csv").open(newline="") as file:
        row = next(csv.DictReader(file))
    found = rows.firms_row(row | {"acq_time": "12h"}, "MODIS_SP", rules())
    assert found["outcome"] == rows.NOT_VALID and found["why"].startswith("ValueError")
    found = rows.firms_row(row, "VIIRS_SNPP_SP", rules())  # A MODIS row in a VIIRS product.
    assert found["outcome"] == rows.NOT_VALID and "instrument" in found["why"]
