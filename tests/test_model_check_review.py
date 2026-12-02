"""Regression tests of the ten corrections of `chispa model-check` after the review of PR 62.

Each test makes the sound world of `tests/model_cases.py`, changes one thing, and does a check that
the corrected check finds it. The number of each test is the number of the finding of the review."""

import csv
import hashlib
import io
import json

import pytest

from chispa.parts import fit as models
from chispa.trust.model_check import model_commands, model_provenance, model_scores
from chispa.trust.model_check.model_protocol import (
    FAIL,
    NOT_CHECKED,
    PASS,
    ProtocolError,
    read_protocol,
)
from tests import model_cases as cases


def checks_of(files: dict, **more: object) -> dict:
    report = model_commands.check(cases.chosen(files, **more))
    return report["tasks"][next(iter(report["tasks"]))]["checks"]


def test_1_a_model_fit_that_reads_other_rows_fails_m3(tmp_path, monkeypatch):
    # The part gets the same rows, but its model learns from the alerts at 24 hours.
    part = cases.make_part()

    def fit(rows: list[dict]) -> dict:
        own = [row for row in rows if row["moment_h"] == "24" and not row["known"]]
        yes = part.outcomes(own, "0")
        return {
            "models": {"0": models.logistic(models.table(own, ("x1", "x2")), yes, ("x1", "x2"))}
        }

    part.fit = fit
    files = cases.approve(tmp_path, cases.world(tmp_path, monkeypatch, part))
    m3 = checks_of(files)["M3"]
    assert m3["outcome"] == FAIL and "no model fit read the rows" in m3["failures"][0]


def test_2_a_control_with_too_few_random_sequences_is_not_checked(tmp_path, monkeypatch):
    body = cases.protocol()
    body["control"]["permutations"] = 100  # 1 / 101 is not below 0.01 / 3 tests.
    files = cases.world(tmp_path, monkeypatch, cases.make_part(), control=7, body=body)
    m8 = checks_of(files, candidate="ember")["M8"]
    assert m8["outcome"] == NOT_CHECKED and "cannot give p" in m8["notes"][0]


def test_3_a_candidate_pickle_file_is_opened_only_with_the_sha256_of_a_person(
    tmp_path, monkeypatch
):
    part = cases.make_part()
    part.TREES = True  # The file of the part is a pickle file.
    body = cases.protocol()
    body["tasks"]["ember"]["artifact"] = "ember.pkl"
    files = cases.world(tmp_path, monkeypatch, part, body=body)

    def no_load(data: bytes) -> None:
        raise AssertionError("the check opened a pickle file")

    monkeypatch.setattr(model_provenance.pickle, "loads", no_load)
    found = checks_of(files, candidate="ember")
    assert (found["M1"]["outcome"], found["M5"]["outcome"]) == (NOT_CHECKED, NOT_CHECKED)
    monkeypatch.undo()
    digest = hashlib.sha256((files["models"] / "ember.pkl").read_bytes()).hexdigest()
    found = checks_of(files, candidate="ember", candidate_sha256=digest)
    assert (found["M1"]["outcome"], found["M5"]["outcome"]) == (PASS, PASS)


def test_4_a_year_in_two_groups_stops_the_check(tmp_path):
    body = cases.protocol()
    body["years"]["test"] = [2021]
    path = tmp_path / "protocol.json"
    with pytest.raises(ProtocolError, match="one group of years"):
        read_protocol(path, cases.write_json(path, body))


def test_5_an_outcome_in_the_inputs_of_one_fold_fails_m2(tmp_path, monkeypatch):
    files = cases.approve(tmp_path, cases.world(tmp_path, monkeypatch, cases.make_part()))

    def change(body: dict) -> None:
        body["tasks"]["ember"]["fits"]["2020"]["models"]["0"]["inputs"].append("size_ha")

    cases.edit_json(files["evidence"] / "evidence.json", change)
    m2 = checks_of(files)["M2"]
    assert m2["outcome"] == FAIL and "30 minutes: the input size_ha is an outcome" in m2["failures"]


def test_6_a_value_that_is_not_finite_fails_m5_and_m7(tmp_path, monkeypatch):
    files = cases.world(tmp_path, monkeypatch, cases.make_part())
    path = files["models"] / "ember.json"
    saved = json.loads(path.read_text())
    saved["models"]["0"]["weights"][0] = float("nan")  # The model file gives NaN.
    path.write_text(json.dumps(saved))
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    cases.edit_json(
        files["evidence"] / "evidence.json",
        lambda body: body["tasks"]["ember"]["artifact"].update(sha256=digest),
    )

    def change(header: str, rows: list[list[str]]) -> list[list[str]]:
        next(row for row in rows if row[2] == "model" and row[4] == "2020")[8] = "nan"
        return rows

    cases.edit_csv(files["evidence"] / "predictions.csv", change)
    found = checks_of(files, candidate="ember")
    assert found["M5"]["outcome"] == found["M7"]["outcome"] == FAIL
    assert "values of the check or of the evidence are not finite" in found["M5"]["failures"][0]
    assert any("not finite" in text for text in found["M7"]["failures"])


def test_7_a_row_two_times_in_the_tables_fails_m6(tmp_path, monkeypatch):
    files = cases.approve(tmp_path, cases.world(tmp_path, monkeypatch, cases.make_part()))
    path = files["results"] / "2020" / "scores.csv"
    rows = list(csv.DictReader(io.StringIO(path.read_text())))
    wrong = next(row for row in rows if row["value"] == "model") | {"auc": "0.9999"}
    text = io.StringIO()
    writer = csv.DictWriter(text, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows([wrong, *rows])  # A wrong row first, then the correct row.
    path.write_text(text.getvalue())
    m6 = checks_of(files)["M6"]
    assert m6["outcome"] == FAIL and "2 times: 2020/scores.csv line 2" in m6["failures"][0]


def test_8_a_year_with_no_level_is_a_fact_and_not_a_stop():
    year = {"rows": 10, "yes": 2, "auc": 0.6, "base_rate": 0.2, "expected": 2.0}
    years = [
        year | {"observed_to_expected": 1.0, "brier_skill": None},
        year | {"observed_to_expected": 1.0, "brier_skill": 0.1},
    ]
    found = model_scores._together(years, True, cases.protocol())
    assert found["answer"] is None and found["undefined"].startswith("a year has no level")


def test_9_a_failure_stays_a_failure_with_no_approved_model(tmp_path, monkeypatch):
    files = cases.world(tmp_path, monkeypatch, cases.make_part())
    files["data_sha256"] = cases.edit_json(
        files["data"], lambda body: body["pool"].update({"2020.csv": "0" * 64})
    )
    m1 = checks_of(files)["M1"]
    assert (
        m1["outcome"] == FAIL
        and "2020.csv is not the file of the approved data baseline" in m1["failures"]
    )
    assert "not checked: no approved model (give --approved, or --candidate)" in m1["notes"]


def test_10_the_second_fit_takes_its_stop_rule_from_the_protocol(tmp_path, monkeypatch):
    files = cases.approve(tmp_path, cases.world(tmp_path, monkeypatch, cases.make_part()))
    assert checks_of(files)["M7"]["outcome"] == PASS
    body = cases.protocol()
    body["second_fit"]["steps"] = 1  # One Newton step from 0 is not the fit.
    files["protocol_sha256"] = cases.write_json(files["protocol"], body)
    assert checks_of(files)["M7"]["outcome"] == FAIL
    del body["second_fit"]
    with pytest.raises(ProtocolError, match="second_fit"):
        read_protocol(files["protocol"], cases.write_json(files["protocol"], body))
