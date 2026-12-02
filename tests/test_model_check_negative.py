"""Negative tests of `chispa model-check`: each defect must give a finding in its check.

Each test makes the sound world of `tests/model_cases.py`, changes one thing, and does a check
that the expected check finds it: a wrong input, a leak of the folds, a changed value, a row
that is absent, two times there or not expected, a changed model file, a changed score, a missing
item of the evidence, and the rows of a test year."""

import csv
import io

import pytest

from chispa.evaluation import scores
from chispa.trust.model_check import model_commands
from chispa.trust.model_check.model_protocol import FAIL, NOT_CHECKED, PASS
from tests import model_cases as cases
from tests.test_model_severity import section as severity_section


@pytest.fixture
def files(tmp_path, monkeypatch) -> dict:
    return cases.approve(tmp_path, cases.world(tmp_path, monkeypatch, cases.make_part()))


def outcomes(files: dict, **more: object) -> tuple[dict, int]:
    """Return the outcome of each check of the task, and the exit code."""
    report = model_commands.check(cases.chosen(files, **more))
    checks = report["tasks"]["ember"]["checks"]
    return {
        name: (one["outcome"], " | ".join(one["failures"])) for name, one in checks.items()
    }, report["code"]


def test_an_input_that_is_an_outcome_fails(tmp_path, monkeypatch):
    part = cases.make_part(inputs=("x1", "size_ha"))
    files = cases.approve(tmp_path, cases.world(tmp_path, monkeypatch, part))
    found, code = outcomes(files)
    assert found["M2"] == (FAIL, "30 minutes: the input size_ha is an outcome")
    report = model_commands.check(cases.chosen(files))
    assert any(
        "diagnostic" in one["text"] and "size_ha" in one["text"] for one in report["findings"]
    )
    assert code == 4


def test_a_fold_that_reads_the_year_that_it_scores_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(scores, "fitted_of_years", cases.leaky_folds)
    files = cases.approve(tmp_path, cases.world(tmp_path, monkeypatch, cases.make_part()))
    found, code = outcomes(files)
    assert found["M3"][0] == FAIL and "the fit that scores 2019 read" in found["M3"][1]
    assert found["M4"][0] == found["M7"][0] == FAIL and code == 4


def test_a_mean_that_is_not_that_of_the_training_rows_fails(files):
    def change(body: dict) -> None:
        body["tasks"]["ember"]["fits"]["2020"]["models"]["0"]["mean"][0] += 0.01

    cases.edit_json(files["evidence"] / "evidence.json", change)
    found, _ = outcomes(files)
    assert found["M4"] == (
        FAIL,
        "30 minutes, fit for 2020: the mean or the spread is not that of the training rows",
    )


@pytest.mark.parametrize(("year", "check"), [("2020", "M7"), ("2022", "M5")])
def test_a_changed_prediction_fails(files, year, check):
    def change(header: str, rows: list[list[str]]) -> list[list[str]]:
        first = next(row for row in rows if row[2] == "model" and row[4] == year)
        first[8] = repr(float(first[8]) + 0.01)
        return rows

    cases.edit_csv(files["evidence"] / "predictions.csv", change)
    found, _ = outcomes(files)
    assert found[check][0] == FAIL


@pytest.mark.parametrize(
    ("kind", "text"),
    [
        ("absent", "1 rows absent"),
        ("two", "1 rows two times or more"),
        ("other", "1 rows not expected"),
    ],
)
def test_a_prediction_row_that_is_absent_repeated_or_not_expected_fails(files, kind, text):
    def change(header: str, rows: list[list[str]]) -> list[list[str]]:
        at = next(i for i, row in enumerate(rows) if row[2] == "model" and row[4] == "2021")
        if kind == "absent":
            return rows[:at] + rows[at + 1 :]
        extra = list(rows[at])
        if kind == "other":
            extra[6] = "24"  # The same alert at 24 hours: not a row of the question at 30 minutes.
        return [*rows, extra]

    cases.edit_csv(files["evidence"] / "predictions.csv", change)
    found, code = outcomes(files)
    assert found["M3"][0] == FAIL and text in found["M3"][1] and code == 4


def test_an_outcome_that_is_not_that_of_the_pool_fails(files):
    def change(header: str, rows: list[list[str]]) -> list[list[str]]:
        first = next(row for row in rows if row[2] == "model")
        first[9] = "0" if first[9] == "1" else "1"
        return rows

    cases.edit_csv(files["evidence"] / "predictions.csv", change)
    found, _ = outcomes(files)
    assert "1 outcomes are not those of the pool" in found["M3"][1]


def test_a_baseline_that_is_not_the_pool_column_fails(files):
    def change(header: str, rows: list[list[str]]) -> list[list[str]]:
        first = next(row for row in rows if row[2] == "number of detections")
        first[8] = repr(float(first[8]) + 1.0)
        return rows

    cases.edit_csv(files["evidence"] / "predictions.csv", change)
    found, _ = outcomes(files)
    assert found["M6"][0] == FAIL and "the values are not those of the pool" in found["M6"][1]


def test_a_changed_model_file_fails(files):
    path = files["models"] / "ember.json"
    path.write_bytes(path.read_bytes() + b" ")
    found, code = outcomes(files)
    assert found["M1"][0] == FAIL and "the model file has the SHA-256" in found["M1"][1]
    assert found["M5"][0] == NOT_CHECKED and code == 4


def test_a_pool_that_is_not_the_approved_data_fails(files):
    files["data_sha256"] = cases.edit_json(
        files["data"], lambda body: body["pool"].update({"2020.csv": "0" * 64})
    )
    found, _ = outcomes(files)
    assert found["M1"] == (FAIL, "2020.csv is not the file of the approved data baseline")


def test_a_score_changed_in_its_last_decimal_fails(files):
    path = files["results"] / "2020" / "scores.csv"
    rows = list(csv.DictReader(io.StringIO(path.read_text())))
    model = next(row for row in rows if row["value"] == "model")
    model["auc"] = f"{float(model['auc']) + 0.0001:.4f}"
    text = io.StringIO()
    writer = csv.DictWriter(text, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    path.write_text(text.getvalue())
    found, _ = outcomes(files)
    assert found["M6"][0] == FAIL and "auc: the table has" in found["M6"][1]


def test_missing_evidence_is_not_checked_and_never_a_pass(files):
    cases.edit_json(
        files["evidence"] / "evidence.json", lambda body: body["tasks"]["ember"]["fits"].pop("2020")
    )
    found, code = outcomes(files)
    assert {outcome for outcome, _ in found.values()} == {NOT_CHECKED} and code == 3


def test_a_model_with_no_approved_protocol_is_a_finding(files, monkeypatch):
    cases.edit_json(
        files["evidence"] / "evidence.json", lambda body: body["registered"].append("forecast")
    )
    report = model_commands.check(cases.chosen(files))
    assert report["unregistered"] == ["forecast"] and report["code"] == 3
    # The severity has no fit: a section `severity` of the protocol is its protocol.
    cases.edit_json(
        files["evidence"] / "evidence.json", lambda body: body["registered"].append("severity")
    )
    report = model_commands.check(cases.chosen(files))
    assert report["unregistered"] == ["forecast", "severity"]
    files["protocol_sha256"] = cases.edit_json(
        files["protocol"], lambda body: body.update(severity=severity_section())
    )
    report = model_commands.check(cases.chosen(files))
    assert report["unregistered"] == ["forecast"]


def test_the_rows_of_a_test_year_need_a_frozen_hypothesis(files, tmp_path):
    def change(header: str, rows: list[list[str]]) -> list[list[str]]:
        extra = list(next(row for row in rows if row[2] == "model" and row[4] == "2022"))
        extra[4] = "2023"
        return [*rows, extra]

    cases.edit_csv(files["evidence"] / "predictions.csv", change)
    found, code = outcomes(files)
    assert "rows of the test years [2023]: give --test-run" in found["M3"][1] and code == 4
    hypothesis = tmp_path / "hypothesis.txt"
    hypothesis.write_text("A frozen hypothesis.")
    report = model_commands.check(cases.chosen(files, test_run=hypothesis))
    assert report["tasks"]["ember"]["checks"]["M3"]["outcome"] == PASS
    assert report["code"] == 3 and report["test_run"]["sha256"]


def test_no_data_baseline_is_not_checked_and_never_a_pass(files):
    found, code = outcomes(files, data=None, data_sha256=None)
    assert found["M1"][0] == NOT_CHECKED and code == 3


def test_a_task_of_the_protocol_with_no_evidence_is_never_omitted(files, tmp_path):
    # The run has each task of its protocol. A task with no evidence is NOT CHECKED, and each of its
    # approved AUC values is in the comparison with the performance baseline, with no value now.
    row = {"part": "ember", "model": "0", "year": 2020, "role": "fit", "value": "model", "auc": 0.7}
    task = {"artifact": {"sha256": "0" * 64}, "scores": [row]}
    body = {"kind": "chispa model-check report", "tasks": {"ember": task}}
    files = files | {"approved_sha256": cases.write_json(files["approved"], body)}
    cases.edit_json(files["evidence"] / "evidence.json", lambda body: body["tasks"].pop("ember"))
    report = model_commands.check(cases.chosen(files))
    assert {one["outcome"] for one in report["tasks"]["ember"]["checks"].values()} == {NOT_CHECKED}
    absent = {"task": "ember", "row": ["0", 2020, "fit", "model"], "approved": 0.7, "now": None}
    assert report["performance"] == [absent]
    assert "  ember 0/2020/fit/model: approved 0.7, now None" in model_commands.to_text(report)
