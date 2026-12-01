"""Tests of the known findings of `chispa verify --known`.

A known finding matches by its exact area, path, level and text, and it has its evidence. The exit
code comes from all findings. Each test makes its folders in its own folder. No test reads
`data/raw`.
"""

import json

import pytest

from chispa import cli, config
from chispa.trust import raw_check, raw_known
from chispa.trust.raw_manifest import ManifestError
from tests.test_raw_check import FIRMS
from tests.test_raw_files import make_manifest, make_raw, write

TEMPORARY = "firms/x.csv.part"  # A temporary file: a finding to review.
EVIDENCE = "docs/sources.md 8.10, and the unresolved record of the manifest"


@pytest.fixture
def raw(tmp_path):
    root = make_raw(tmp_path / "raw")
    path, fingerprint = make_manifest(root, tmp_path / "trust")
    return root, path, fingerprint


def entry(finding: dict, **change) -> dict:
    return {key: finding[key] for key in raw_known.KEYS} | {"evidence": EVIDENCE} | change


def mark(found: dict, tmp_path, entries: list[dict]) -> dict:
    path = write(tmp_path, "known.json", json.dumps({"known": entries}))
    return raw_known.mark(found, raw_known.read_known(path))


def to_act_on(found: dict) -> list[dict]:
    return [one for one in found["findings"] if one["level"] in ("review", "fail")]


def original(one: dict) -> dict:
    return {key: value for key, value in one.items() if key != "known"}


def test_a_known_review_is_marked_and_the_exit_code_does_not_change(raw, tmp_path):
    write(raw[0], TEMPORARY, "x")
    found = raw_check.run(*raw, False)
    [review] = to_act_on(found)
    marked = mark(found, tmp_path, [entry(review)])
    assert marked["code"] == 3 and marked["result"] == found["result"]
    assert to_act_on(marked) == [review | {"known": EVIDENCE}]
    assert marked["known"] | {"path": "", "sha256": ""} == {
        "path": "",
        "sha256": "",
        "listed": 1,
        "found": 1,
        "absent": 0,
        "unexpected": 0,
    }


def test_a_known_failure_is_still_a_failure(raw, tmp_path):
    path = raw[0] / FIRMS
    path.write_bytes(path.read_bytes().replace(b"3.1", b"9.1"))
    found = raw_check.run(*raw, False)
    failures = [one for one in found["findings"] if one["level"] == "fail"]
    marked = mark(found, tmp_path, [entry(one) for one in failures])
    assert failures and marked["code"] == 4 and marked["result"].startswith("FAIL")
    assert marked["known"]["unexpected"] == 0 and marked["areas"] == found["areas"]


@pytest.mark.parametrize(
    "change",
    [{"text": "another text"}, {"level": "fail"}, {"path": "firms/y.csv.part"}, {"area": "bucket"}],
)
def test_only_the_exact_finding_is_known_and_a_known_finding_that_is_absent_is_a_review(
    raw, tmp_path, change
):
    write(raw[0], TEMPORARY, "x")
    found = raw_check.run(*raw, False)
    [review] = to_act_on(found)
    marked = mark(found, tmp_path, [entry(review, **change)])
    assert marked["known"]["absent"] == 1 and marked["known"]["unexpected"] == 2
    [absent] = [one for one in marked["findings"] if one["text"].startswith(raw_known.ABSENT)]
    assert absent["level"] == "review" and absent["known"] is None and EVIDENCE in absent["text"]
    assert review | {"known": None} in marked["findings"] and marked["code"] == 3


def test_the_report_keeps_each_original_finding(raw, tmp_path):
    write(raw[0], TEMPORARY, "x")
    found = raw_check.run(*raw, False)
    before = json.loads(json.dumps(found["findings"]))
    marked = mark(found, tmp_path, [])
    assert [original(one) for one in marked["findings"]] == before == found["findings"]


GOOD = {"area": "structure", "path": "p", "level": "review", "text": "t", "evidence": "e"}


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"known": [{key: GOOD[key] for key in raw_known.KEYS}]},  # No evidence.
        {"known": [GOOD | {"evidence": " "}]},
        {"known": [GOOD | {"level": "info"}]},  # A note is not a finding to act on.
        {"known": [GOOD | {"area": "structures"}]},  # An area that the report does not have.
        {"known": [GOOD | {"more": "x"}]},
        {"known": [GOOD, GOOD]},
    ],
)
def test_a_bad_file_of_known_findings_stops_the_check(tmp_path, body):
    with pytest.raises(ManifestError, match="known findings"):
        raw_known.read_known(write(tmp_path, "known.json", json.dumps(body)))


def test_the_command_marks_the_known_findings_and_keeps_its_exit_code(tmp_path, capsys):
    if not config.RAW_DIR.resolve().is_relative_to(tmp_path.resolve()):
        raise RuntimeError(f"config.RAW_DIR is {config.RAW_DIR}: not in the folder of the test.")
    write(make_raw(config.RAW_DIR), TEMPORARY, "x")
    path, fingerprint = make_manifest(config.RAW_DIR, tmp_path / "trust")
    command = ["verify", "--manifest", str(path), "--sha256", fingerprint]
    with pytest.raises(SystemExit):
        cli.main([*command, "--json"])
    [review] = to_act_on(json.loads(capsys.readouterr().out))
    known = write(tmp_path, "known.json", json.dumps({"known": [entry(review)]}))
    with pytest.raises(SystemExit) as stop:
        cli.main([*command, "--known", str(known)])
    assert stop.value.code == 3
    assert "1 of 1 found, 0 absent; unexpected findings: 0" in capsys.readouterr().out
    mistyped = write(tmp_path, "mistyped.json", json.dumps({"known": [entry(review, area="x")]}))
    for path in (tmp_path / "absent.json", mistyped):
        with pytest.raises(SystemExit) as stop:
            cli.main([*command, "--known", str(path)])
        assert "The check cannot run" in str(stop.value.code)
