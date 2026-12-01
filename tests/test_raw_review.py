"""Regression tests of the ten findings of the independent review of pull request 57.

Each test failed with the code of commit 59e3724 and passes after its correction. Each test makes
its folders in its own folder. No test reads `data/raw` or uses the network.
"""

import hashlib
import json
import re
from pathlib import Path

import numpy as np
import pytest

from chispa.sources import raw_candidate, raw_check
from tests.test_raw_check import MASK, at
from tests.test_raw_copy import FIRMS, compare, make_pair, outcome
from tests.test_raw_files import T0, T1, T2, make_raw, write
from tests.test_raw_files import mask_arrays as masks
from tests.test_raw_files import mask_rows as rows
from tests.test_raw_files import npz_bytes as npz
from tests.test_raw_schema2 import GAP, LOG, MADE, candidate, check_with

DOCS = Path(__file__).resolve().parent.parent / "docs" / "sources.md"


@pytest.fixture
def pair(tmp_path):
    return make_pair(tmp_path)


def frozen(pair, **more) -> None:
    pair[4].write_text(json.dumps(json.loads(pair[4].read_text()) | more))


def test_1_the_cells_of_the_direct_comparison_are_the_sum_of_their_parts():
    line = next(x for x in DOCS.read_text().splitlines() if x.startswith("| MapBiomas, Monitor |"))
    stated = int(re.search(r"(\d+) cells", line).group(1))
    assert stated == sum(int(n) for n in re.findall(r"\d+ of (\d+)", line))


def test_2_the_raw_folder_or_a_folder_in_it_is_not_a_copy(pair):
    root, _, manifest, fingerprint, scope = pair
    for place in (root, root / "firms"):
        found = raw_check.run(root, manifest, fingerprint, False, (place, scope))
        assert isinstance(found, str) and "not a second copy" in found


def test_3_a_scan_inserted_among_the_anchored_scans_is_a_change(tmp_path):
    root = make_raw(tmp_path / "raw")
    path, fingerprint, _ = candidate(tmp_path, root)
    write(root, MASK, npz(**masks([T0, T2, T1])))
    (root / LOG).write_bytes((root / LOG).read_bytes() + rows([T2]).encode())
    found = check_with(root, path, fingerprint)
    assert found["code"] == 4 and '"inserted"' in at(found, "fail")[MASK]


def test_4_a_registered_pixel_difference_does_not_explain_a_moved_pixel(pair):
    places = [(1, 1), (1, 2), (1, 3), (1, 4), (1, 5), (5, 5), (9, 9)]

    def changed(sixth: tuple[int, int]) -> bytes:
        arrays = masks([T0, T1])
        for row, col in [*places[:5], sixth, places[6]]:
            arrays["mask"][0, row, col] = 200
        return npz(**arrays)

    write(pair[1], MASK, changed(places[5]))
    first = outcome(compare(pair), MASK)
    entry = {"path": MASK, "difference_sha256": first["difference_sha256"], "kind": "local"}
    frozen(pair, explained=[entry | {"cause": "c", "evidence": "e", "impact": "i"}])
    assert outcome(compare(pair), MASK)["outcome"] == "EXPLAINED LOCAL DIFFERENCE"
    write(pair[1], MASK, changed((6, 6)))  # The same values, the first five places and the box.
    assert outcome(compare(pair), MASK)["outcome"] == "UNEXPLAINED DIFFERENCE"


@pytest.mark.parametrize(
    "ours, theirs",
    [
        ([{"id": "a", "v": 1}, {"v": 2}], [{"id": "a", "v": 1}, {"v": 3}]),  # No id on one entry.
        ([{"id": "a", "v": 1}, {"id": "a", "v": 2}], [{"id": "a", "v": 3}, {"id": "a", "v": 2}]),
    ],
)
def test_5_a_list_with_an_entry_with_no_id_or_a_repeated_id_is_compared_in_full(pair, ours, theirs):
    border = "border/pantanal.geojson"
    write(pair[0], border, json.dumps({"features": ours}))
    write(pair[1], border, json.dumps({"features": theirs}))
    assert outcome(compare(pair), border)["outcome"] == "UNEXPLAINED DIFFERENCE"


@pytest.mark.parametrize("keep", [lambda items: [], lambda items: items[1:]])
def test_6_each_selected_unit_needs_an_explicit_expected_inventory(pair, keep):
    root, copy, manifest, fingerprint, scope = pair
    body = json.loads(scope.read_text())
    if keep(body["expected"]):
        body["expected"] = keep(body["expected"])
    else:
        del body["expected"]
    scope.write_text(json.dumps(body))
    found = raw_check.run(root, manifest, fingerprint, False, (copy, scope))
    assert isinstance(found, str) and "expected inventory" in found


def test_7_a_mask_with_the_same_bytes_and_another_shape_is_a_change(tmp_path):
    root = make_raw(tmp_path / "raw")
    path, fingerprint, _ = candidate(tmp_path, root)
    arrays = masks([T0, T1])
    count, rows_, cols = arrays["mask"].shape
    arrays["mask"] = np.ascontiguousarray(arrays["mask"]).reshape(count, cols, rows_)
    write(root, MASK, npz(**arrays))
    found = check_with(root, path, fingerprint)
    integrity = [
        x["text"] for x in found["findings"] if x["area"] == "integrity" and x["path"] == MASK
    ]
    assert any(
        x["level"] == "fail" and "shape" in x["text"]
        for x in found["findings"]
        if x["area"] == "integrity" and x["path"] == MASK
    ), integrity


def test_8_a_new_candidate_keeps_each_unresolved_difference_of_its_parent(tmp_path):
    root = make_raw(tmp_path / "raw")
    parent, fingerprint, _ = candidate(tmp_path, root, {"unresolved": [GAP]})
    body = raw_candidate.build(root, parent, fingerprint, {}, MADE)
    assert GAP in body["unresolved"]


def test_9_a_repeated_scan_time_is_not_an_expected_scan(pair):
    body = json.loads(pair[4].read_text())
    for item in body["expected"]:
        item |= {"scans_per_file": 3} if item["files"] == [MASK] else {}
    pair[4].write_text(json.dumps(body))
    for folder in pair[:2]:
        write(folder, MASK, npz(**masks([T0, T1, T1])))
    found = compare(pair)
    texts = [x["text"] for x in found["findings"] if x["path"] == MASK and x["area"] == "copy"]
    assert "2 of 3 expected scans in data/raw" in texts


def test_10_the_scope_fingerprint_is_of_the_bytes_that_the_check_read(pair, monkeypatch):
    from chispa.sources import raw_copy

    read = raw_copy.files.read_bytes
    used = json.dumps(json.loads(pair[4].read_text()) | {"seed": 8}).encode()
    monkeypatch.setattr(
        raw_copy.files, "read_bytes", lambda path: used if path == pair[4] else read(path)
    )
    found = compare(pair)
    assert found["copy"]["scope"]["sha256"] == hashlib.sha256(used).hexdigest()
    assert found["copy"]["scope"]["seed"] == 8
    assert FIRMS  # The pair has the files of the other tests.
