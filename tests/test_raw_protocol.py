"""Tests of the frozen protocol of a comparison with a provider copy: the register of evidence and
the expected coverage. Each test makes its folders in its own folder. No test reads `data/raw`.
"""

import json

import pytest

from tests.test_raw_copy import FIRMS, HEADER, MASK, ROWS, compare, make_pair, outcome
from tests.test_raw_files import T0, T1, write
from tests.test_raw_files import mask_arrays as masks
from tests.test_raw_files import npz_bytes as npz


@pytest.fixture
def pair(tmp_path):
    return make_pair(tmp_path)


def register(pair, entries: list[dict] | None = None, expected: list[dict] | None = None) -> None:
    frozen = json.loads(pair[4].read_text())
    frozen |= {"explained": entries or []} | (
        {"expected": frozen["expected"] + expected} if expected else {}
    )
    pair[4].write_text(json.dumps(frozen))


def local(path: str, difference: str) -> dict:
    entry = {"path": path, "difference_sha256": difference, "kind": "local"}
    return entry | {
        "cause": "a pass stopped",
        "evidence": "the poll log",
        "impact": "the GOES view",
    }


def test_an_explained_local_difference_needs_review_and_a_new_difference_stays_unexplained(pair):
    write(pair[1], FIRMS, HEADER + "\n".join([ROWS[0].replace("3.1", "3.2"), ROWS[1]]))
    first = outcome(compare(pair), FIRMS)
    register(pair, [local(FIRMS, first["difference_sha256"])])
    found = compare(pair)
    row = outcome(found, FIRMS)
    assert row["outcome"] == "EXPLAINED LOCAL DIFFERENCE" and found["code"] == 3
    assert row["explanation"]["impact"] == "the GOES view" and row["content"] == first["content"]
    write(pair[1], FIRMS, HEADER + "\n".join([ROWS[0].replace("3.1", "3.3"), ROWS[1]]))
    found = compare(pair)  # The same file with another difference: the register has no entry.
    assert outcome(found, FIRMS)["outcome"] == "UNEXPLAINED DIFFERENCE" and found["code"] == 4


def test_an_entry_of_one_file_does_not_explain_the_same_difference_in_another_file(pair):
    write(pair[1], FIRMS, HEADER + "\n".join([ROWS[0].replace("3.1", "3.2"), ROWS[1]]))
    difference = outcome(compare(pair), FIRMS)["difference_sha256"]
    register(pair, [local("firms/VIIRS_SNPP_SP/2024-01-06_5d.csv", difference)])
    assert outcome(compare(pair), FIRMS)["outcome"] == "UNEXPLAINED DIFFERENCE"


def test_expected_files_and_scans_come_from_the_scope_and_not_from_the_copy(pair):
    expected = [{"unit": "firms/2024", "files": [FIRMS, "firms/VIIRS_SNPP_SP/2024-01-06_5d.csv"]}]
    expected += [{"unit": "poll/2026", "files": [MASK], "scans_per_file": 3}]
    register(pair, expected=expected)
    write(pair[1], MASK, npz(**masks([T0, T1])))
    found = compare(pair)
    review = {
        x["path"]: x["text"]
        for x in found["findings"]
        if x["area"] == "copy" and x["level"] == "review"
    }
    assert review["firms/VIIRS_SNPP_SP/2024-01-06_5d.csv"].endswith(
        "absent in data/raw and the copy"
    )
    assert review[MASK] in (
        "2 of 3 expected scans in data/raw",
        "2 of 3 expected scans in the copy",
    )
    assert found["copy"]["coverage"] == {
        "expected_files": 8,
        "absent": {"data/raw and the copy": 1},
        "fewer_scans": 2,
        "scans_not_read": 0,
    }
    assert found["code"] == 3
