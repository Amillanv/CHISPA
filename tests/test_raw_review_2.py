"""Regression tests of the findings of the second independent review of pull request 57.

The review read commit db59afe. Each test failed with the code of that commit and passes after
its correction. The numbers are those of the review. Findings 1 and 2 are about the text of
`docs/sources.md`: a correction of the text, with no test. Each test makes its folders in its own
folder. No test reads `data/raw` or uses the network.
"""

import json

import pytest

from chispa import cli, config
from chispa.sources import raw_candidate, raw_check, raw_schema2
from tests.test_raw_check import MASK, at
from tests.test_raw_copy import compare, make_pair, outcome
from tests.test_raw_files import DAY, T0, T1, T2, make_manifest, make_raw, write
from tests.test_raw_files import mask_arrays as masks
from tests.test_raw_files import mask_rows as rows
from tests.test_raw_files import npz_bytes as npz
from tests.test_raw_schema2 import LOG, candidate, check_with

BORDER = "border/pantanal.geojson"
ENTRY = {"path": MASK, "difference_sha256": "0" * 64, "kind": "local"}
ENTRY |= {"cause": "a pass stopped", "evidence": "the poll log", "impact": "the GOES view"}


@pytest.fixture
def pair(tmp_path):
    return make_pair(tmp_path)


def change_scope(pair, change) -> None:
    body = json.loads(pair[4].read_text())
    change(body)
    pair[4].write_text(json.dumps(body))


def stops(pair, text: str) -> None:
    root, copy, manifest, fingerprint, scope = pair
    found = raw_check.run(root, manifest, fingerprint, False, (copy, scope))
    assert isinstance(found, str) and text in found, found


def test_3_a_changed_pixel_in_a_second_occurrence_of_a_scan_is_another_difference(pair):
    copy = masks([T0, T1, T1])  # The two sides have the scan T1 two times.
    copy["mask"][0, 1, 1] = 200  # The difference of the register: a pixel of T0.
    write(pair[0], MASK, npz(**masks([T0, T1, T1])))
    write(pair[1], MASK, npz(**copy))
    known = outcome(compare(pair), MASK)["difference_sha256"]
    change_scope(pair, lambda body: body.update(explained=[ENTRY | {"difference_sha256": known}]))
    assert outcome(compare(pair), MASK)["outcome"] == "EXPLAINED LOCAL DIFFERENCE"
    copy["mask"][2, 4, 4] = 200  # Only in the second occurrence of T1.
    write(pair[1], MASK, npz(**copy))
    found = compare(pair)
    assert outcome(found, MASK)["outcome"] == "UNEXPLAINED DIFFERENCE" and found["code"] == 4


def test_4_anchored_repeated_scans_in_another_sequence_are_a_change(tmp_path):
    root = make_raw(tmp_path / "raw")
    write(root, MASK, npz(**masks([T0, T1, T0])))
    (root / LOG).write_bytes((root / LOG).read_bytes() + rows([T0]).encode())
    path, fingerprint, _ = candidate(tmp_path, root)
    write(root, MASK, npz(**masks([T0, T0, T1])))  # A, B, A to A, A, B.
    found = check_with(root, path, fingerprint)
    assert found["code"] == 4 and '"reordered"' in at(found, "fail")[MASK]
    assert raw_schema2.row_changes(["a", "b", "a"], ["a", "a", "b"]) == {"reordered": True}


@pytest.mark.parametrize("field", ["cause", "evidence", "impact", "path", "difference_sha256"])
def test_5_a_register_entry_needs_a_text_in_each_field(pair, field):
    change_scope(pair, lambda body: body.update(explained=[ENTRY | {field: " "}]))
    stops(pair, "register of evidence")


def test_6_an_inventory_of_another_year_does_not_cover_a_selected_year(pair):
    def rename(body):
        for item in body["expected"]:
            item["unit"] = "firms/20240" if item["unit"] == "firms/2024" else item["unit"]

    change_scope(pair, rename)
    stops(pair, "expected inventory")


def test_7_a_mask_file_with_scans_that_cannot_be_read_is_a_finding(pair):
    def two(body):
        for item in body["expected"]:
            item |= {"scans_per_file": 2} if item["files"] == [MASK] else {}

    change_scope(pair, two)
    write(pair[1], MASK, b"not an npz")
    texts = [x["text"] for x in compare(pair)["findings"] if x["path"] == MASK]
    assert any("cannot be read in the copy" in text for text in texts), texts


@pytest.mark.parametrize(
    "ours, theirs",
    [({"a": True}, {"a": 1}), ([False], [0]), ({"a": [1, 2]}, {"a": [True, 2]})],
)
def test_8_a_json_boolean_is_not_a_number(pair, ours, theirs):
    write(pair[0], BORDER, json.dumps(ours))
    write(pair[1], BORDER, json.dumps(theirs))
    assert outcome(compare(pair), BORDER)["outcome"] == "UNEXPLAINED DIFFERENCE"


def test_9_the_open_day_comes_from_the_record_of_the_acquisition_not_from_a_file_time(pair):
    log = f"live/goes_mask/{DAY}.csv"
    write(pair[1], log, (pair[1] / log).read_bytes() + rows([T2]).encode())  # The copy read more.

    def started_on_the_day(body):
        for item in body["acquisitions"]:
            item |= {"started_at": f"{DAY}T12:00:00+00:00"} if item["source"] == "poll" else {}

    change_scope(pair, started_on_the_day)
    row = outcome(compare(pair), log)  # The files of the copy have a later time.
    assert row["outcome"] == "NOT CHECKED", row
    assert row["why"] == "the day was open at the start of the acquisition"
    change_scope(pair, lambda body: body.update(acquisitions=body["acquisitions"][:1]))
    stops(pair, "no record of its acquisition")


def test_10_a_candidate_never_replaces_a_file_that_another_writer_made(tmp_path, monkeypatch):
    if not config.RAW_DIR.resolve().is_relative_to(tmp_path.resolve()):
        raise RuntimeError(f"config.RAW_DIR is {config.RAW_DIR}: not in the folder of the test.")
    parent, fingerprint = make_manifest(make_raw(config.RAW_DIR), tmp_path / "trust")
    out, build = tmp_path / "candidate.json", raw_candidate.build

    def slow_build(*arguments):
        body = build(*arguments)
        out.write_text("the file of another writer")  # It came during the build.
        return body

    monkeypatch.setattr(raw_candidate, "build", slow_build)
    with pytest.raises(SystemExit, match="exists now"):
        cli.main(["manifest", "--parent", str(parent), "--sha256", fingerprint, "--out", str(out)])
    assert out.read_text() == "the file of another writer"
