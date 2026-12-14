"""Tests of the comparison of `data/raw` with a second copy from the providers (`--copy`).

Each test makes two small raw folders, a manifest and a scope in its own folder. No test reads
`data/raw`, and no test uses the network.
"""

import gzip
import hashlib
import io
import json
import os
import zipfile

import numpy as np
import pytest

from chispa import cli, config
from chispa.trust import raw_check, raw_scope
from tests.test_raw_files import COLS as MASK_COLS
from tests.test_raw_files import DAY, T0, T1, T2, make_manifest, make_raw, write
from tests.test_raw_files import ROWS as MASK_ROWS
from tests.test_raw_files import mask_arrays as masks
from tests.test_raw_files import npz_bytes as npz

FIRMS = "firms/VIIRS_SNPP_SP/2024-01-01_5d.csv"
MASK = f"live/goes_mask/2026/{DAY}.npz"
HEADER = "latitude,longitude,acq_date,acq_time,satellite,frp,version\n"
ROWS = ["-18.1,-57.2,2024-01-01,513,N,3.1,2.0", "-18.2,-57.3,2024-01-01,514,N,,2.0"]
SCOPE = [
    {"source": "firms", "years": [2024]},
    {"source": "poll", "since": "2026-11-20"},
]  # No years: each.
SCOPE += [{"source": "weather", "years": [2026]}, {"source": "inpe", "years": [2024]}]
SCOPE += [{"source": "border", "years": None}]
# An explicit expected inventory for each unit of the scope; a test adds its own expected files.
EXPECTED = [
    {"unit": "firms/2024", "files": [FIRMS]},
    {"unit": "poll/2026", "files": [f"live/goes_mask/{DAY}.csv"]},
    {"unit": "poll/2026 masks", "files": [MASK]},
    {"unit": "weather/2026", "files": ["weather/2026/10.npz", "wind/2026/10.npz"]},
    {"unit": "inpe/2024", "files": []},
    {"unit": "border/all", "files": []},
]
# The record of the acquisition of each unit: its start, not the time of a file of the copy.
STARTED = "2026-12-01T00:00:00+00:00"  # After each day of the files.
ACQUISITIONS = [
    {"source": source, "year": year, "started_at": STARTED}
    for source, year in (("firms", 2024), ("poll", None), ("weather", 2026), ("inpe", 2024))
]
ACQUISITIONS += [{"source": "border", "year": None, "started_at": STARTED}]


@pytest.fixture
def pair(tmp_path):
    return make_pair(tmp_path)


def make_pair(tmp_path) -> tuple:
    """Make a raw folder, a copy of it, a manifest and a frozen scope in the folder of a test."""
    root, copy = make_raw(tmp_path / "raw"), make_raw(tmp_path / "copy")
    for folder in (root, copy):
        write(folder, FIRMS, HEADER + "\n".join(ROWS))
    manifest, fingerprint = make_manifest(root, tmp_path / "trust")
    frozen = {"made_at": "x", "seed": 7, "units": SCOPE, "protocol": raw_scope.protocol()}
    frozen |= {"expected": EXPECTED, "acquisitions": ACQUISITIONS}
    scope = write(tmp_path, "scope.json", json.dumps(frozen))
    return root, copy, manifest, fingerprint, scope


def compare(pair) -> dict:
    root, copy, manifest, fingerprint, scope = pair
    found = raw_check.run(root, manifest, fingerprint, False, (copy, scope))
    assert isinstance(found, dict), found
    return found


def outcome(found: dict, path: str) -> dict:
    return next(row for row in found["copy"]["files"] if row["path"] == path)


def test_the_same_files_are_an_exact_match_and_each_file_has_an_outcome(pair):
    found = compare(pair)
    assert found["code"] == 0 and found["areas"]["copy"] == "pass"
    assert (
        outcome(found, FIRMS)["outcome"] == "EXACT MATCH" and outcome(found, FIRMS)["records"] == 2
    )
    assert (
        outcome(found, MASK)["records"] == 2 + 2 * MASK_ROWS * MASK_COLS + 2 + 2
    )  # times, mask, seen, published
    assert found["copy"]["units"]["firms/2024"] == {"EXACT MATCH": 1}
    reasons = {row["why"] for row in found["copy"]["files"] if row["outcome"] == "NOT CHECKED"}
    assert reasons == {"it changes on purpose"}  # The weather parts. Out of scope: a count.
    assert found["copy"]["units"]["weather/2026"]["NOT CHECKED"] == 2  # The parts change.
    assert found["copy"]["units"]["outside the scope"]["NOT CHECKED"] >= 4
    assert found["copy"]["scope"]["seed"] == 7 and len(found["copy"]["scope"]["sha256"]) == 64


def zip_bytes(text: str, when: tuple) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(zipfile.ZipInfo("focos.csv", when), text)
    return buffer.getvalue()


def test_the_same_content_with_other_bytes_is_a_logical_match(pair):
    root, copy = pair[0], pair[1]
    write(copy, FIRMS, (HEADER + "\n".join(reversed(ROWS))).replace("\n", "\r\n"))
    buffer = io.BytesIO()
    np.savez(buffer, **masks([T0, T1]))  # Not compressed: other bytes, the same arrays.
    write(copy, MASK, buffer.getvalue())
    inpe = "inpe/focos_mensal_br_202401.zip"
    text = "lat,lon,satelite,data_hora_gmt\n-18.1,-57.2,AQUA,2024-01-01 05:00:00\n"
    write(root, inpe, zip_bytes(text, (2024, 1, 1, 0, 0, 0)))
    write(copy, inpe, zip_bytes(text, (2026, 12, 1, 0, 0, 0)))
    gz = f"live/inpe_files/{DAY}/focos_10min_20261129_0000.csv.gz"
    write(copy, gz, gzip.compress(gzip.decompress((root / gz).read_bytes()), mtime=1))
    found = compare(pair)
    for path in (FIRMS, MASK, gz, inpe):
        assert outcome(found, path)["outcome"] == "LOGICAL MATCH", path
    assert outcome(found, inpe)["content"]["members"] == {"focos.csv": "same bytes"}
    assert found["code"] == 0


@pytest.mark.parametrize(
    "rows, detail",
    [
        ([ROWS[0].replace("3.1", "3.2"), ROWS[1]], {"fields_changed": {"frp": 1}}),
        ([ROWS[0], ROWS[1].replace(",,", ",0.5,")], {"missing_values_changed": {"frp": 1}}),
        ([ROWS[0].replace("-57.2", "-57.25"), ROWS[1]], {"keys_only_ours": 1, "keys_only_copy": 1}),
        ([*ROWS, ROWS[1]], {"rows_with_another_number": 1, "rows_only_copy": 1}),
    ],
)
def test_a_record_that_differs_is_an_unexplained_difference_with_its_fields(pair, rows, detail):
    write(pair[1], FIRMS, HEADER + "\n".join(rows))
    found = compare(pair)
    row = outcome(found, FIRMS)
    assert row["outcome"] == "UNEXPLAINED DIFFERENCE" and found["code"] == 4
    assert row["content"].items() >= detail.items()
    assert row["content"]["key"] == ["satellite", "acq_date", "acq_time", "latitude", "longitude"]


def test_a_new_product_version_needs_provenance_to_be_a_provider_revision(pair):
    write(pair[1], FIRMS, HEADER + "\n".join(row.replace(",2.0", ",2.1") for row in ROWS))
    row = outcome(found := compare(pair), FIRMS)
    assert row["outcome"] == "UNEXPLAINED DIFFERENCE" and found["code"] == 4
    assert row["why"].endswith("a version change with no provenance in the register")
    entry = {"path": FIRMS, "difference_sha256": row["difference_sha256"], "kind": "provider"}
    entry |= {"cause": "reprocessing", "evidence": "a notice of the provider", "impact": "none"}
    frozen = json.loads(pair[4].read_text()) | {"explained": [entry]}
    pair[4].write_text(json.dumps(frozen))
    row = outcome(found := compare(pair), FIRMS)
    assert row["outcome"] == "PROVIDER REVISION" and found["code"] == 3
    assert row["why"] == "the product version changed: ['2.0'] to ['2.1']"


def test_a_pixel_that_differs_gives_its_place_and_a_scan_only_in_the_copy_is_listed(pair):
    changed = masks([T0, T1])
    changed["mask"][1, 7, 9] = 200
    write(pair[1], MASK, npz(**changed))
    content = outcome(compare(pair), MASK)["content"]
    assert content["arrays"]["mask"]["first_places"] == [[1, 7, 9]]
    assert content["arrays"]["mask"]["values_changed"] == 1
    more = masks([T0, T1, T2])
    more["seen"][:] = "2026-12-01T00:00:00+00:00"  # A second read has another time.
    write(pair[1], MASK, npz(**more))
    row = outcome(compare(pair), MASK)
    assert row["outcome"] == "UNEXPLAINED DIFFERENCE"
    [only] = row["content"]["scans_only_copy"]  # With its occurrence and its content.
    assert (only["time"], only["occurrence"], len(only["sha256"])) == (T2, 0, 64)
    assert row["content"]["arrays"] == {}
    assert row["content"]["not_compared"] == ["seen"]
    older = masks([T0, T1])
    del older["published"]  # The first form of the live mask file had no publication time.
    write(pair[0], MASK, npz(**older))
    write(pair[1], MASK, npz(**masks([T0, T1])))
    row = outcome(compare(pair), MASK)
    assert row["content"]["arrays_only"] == {"ours": [], "copy": ["published"]}
    assert row["content"]["scans_compared"] == 2 and row["content"]["arrays"] == {}


def test_an_absent_copy_an_open_day_and_a_bad_file_cannot_establish_agreement(pair):
    root, copy = pair[0], pair[1]
    (copy / FIRMS).unlink()
    write(copy, f"live/goes_mask/{DAY}.csv", b"not,a,log\n")  # The log of a closed day.
    write(root, "live/goes/2026-12-01.csv", "observed_at\n")
    write(copy, "live/goes/2026-12-01.csv", "observed_at\nx\n")
    (copy / MASK).write_bytes(b"not an npz")
    write(copy, "firms/VIIRS_SNPP_SP/2024-01-06_5d.csv", HEADER)
    found = compare(pair)
    absent = outcome(found, FIRMS)
    assert absent["outcome"] == "INCOMPLETE" and absent["why"] == "the copy has no file"
    assert outcome(found, MASK)["outcome"] == "INCOMPLETE"
    assert (
        outcome(found, "live/goes/2026-12-01.csv")["why"]
        == "the day was open at the start of the acquisition"
    )
    only = outcome(found, "firms/VIIRS_SNPP_SP/2024-01-06_5d.csv")
    assert only["outcome"] == "NOT CHECKED" and only["why"] == "only in the copy"
    assert outcome(found, f"live/goes_mask/{DAY}.csv")["outcome"] == "UNEXPLAINED DIFFERENCE"


def test_a_symlink_in_the_copy_is_not_followed(pair, tmp_path):
    outside = write(tmp_path, "outside.csv", HEADER)
    (pair[1] / FIRMS).unlink()
    os.symlink(outside, pair[1] / FIRMS)
    row = outcome(compare(pair), FIRMS)
    assert row["outcome"] == "INCOMPLETE" and row["why"] == "the copy has a symlink"


def test_a_first_view_time_is_not_compared_in_a_live_log(pair):
    goes = f"live/goes/{DAY}.csv"
    header = "observed_at,lat,lon,frp,first_seen_at,published_at\n"
    write(pair[0], goes, header + f"{T0},-18,-57,3,{T0},{T0}\n")
    write(pair[1], goes, header + f"{T0},-18,-57,3,{T1},{T0}\n")
    row = outcome(compare(pair), goes)
    assert row["outcome"] == "LOGICAL MATCH"
    assert row["content"]["not_compared"] == ["first_seen_at"]


def test_the_time_of_a_provider_answer_is_not_compared_and_a_changed_value_has_its_path(pair):
    border = "border/pantanal.geojson"
    shape = {
        "type": "FeatureCollection",
        "features": [{"id": "a", "properties": {"name": "Pantanal"}}],
    }
    write(pair[0], border, json.dumps(shape | {"timeStamp": "2026-11-20T21:32:45Z"}))
    write(pair[1], border, json.dumps(shape | {"timeStamp": "2026-12-01T03:26:55Z"}, indent=1))
    row = outcome(compare(pair), border)
    assert row["outcome"] == "LOGICAL MATCH" and row["content"]["not_compared"] == ["timeStamp"]
    shape["features"][0]["properties"]["name"] = "Other"
    write(pair[1], border, json.dumps(shape))
    row = outcome(compare(pair), border)
    assert row["outcome"] == "UNEXPLAINED DIFFERENCE"
    assert row["content"]["changed"] == ["/features/id=a/properties/name: Pantanal to Other"]


def test_a_scope_that_is_absent_or_bad_stops_the_check(pair, tmp_path):
    root, copy, manifest, fingerprint, scope = pair
    assert raw_check.run(
        root, manifest, fingerprint, False, (copy, tmp_path / "no.json")
    ).startswith("The check cannot run.")
    no_protocol = {"made_at": "x", "seed": 1, "units": SCOPE}
    scope.write_text(json.dumps(no_protocol))
    assert "no frozen protocol" in raw_check.run(root, manifest, fingerprint, False, (copy, scope))
    other = no_protocol | {"protocol": raw_scope.protocol() | {"keys": []}}
    scope.write_text(json.dumps(other))
    assert "no frozen protocol" in raw_check.run(root, manifest, fingerprint, False, (copy, scope))
    scope.write_text(json.dumps({"units": [{"source": "firms", "years": ["2024"]}]}))
    assert "must have made_at, seed and units" in raw_check.run(
        root, manifest, fingerprint, False, (copy, scope)
    )


def test_the_comparison_changes_no_file_and_gives_the_same_report(pair):
    def state() -> dict:
        return {
            path: (path.stat().st_mtime_ns, hashlib.sha256(path.read_bytes()).digest())
            for folder in pair[:2]
            for path in sorted(folder.rglob("*"))
            if path.is_file()
        }

    first = raw_check.to_json(compare(pair))
    before = state()
    assert raw_check.to_json(compare(pair)) == first
    assert state() == before
    assert "Outcomes: EXACT MATCH" in raw_check.to_text(json.loads(first))


def test_the_command_needs_a_copy_and_a_scope_together(tmp_path):
    if not config.RAW_DIR.resolve().is_relative_to(tmp_path.resolve()):
        raise RuntimeError(f"config.RAW_DIR is {config.RAW_DIR}: not in the folder of the test.")
    with pytest.raises(SystemExit) as stop:
        cli.main(["raw-check", "--manifest", str(tmp_path / "m.json"), "--copy", str(tmp_path)])
    assert stop.value.code == "Give --copy and --scope together."
