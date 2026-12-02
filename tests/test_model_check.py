"""Tests of `chispa model-check`: the second implementations on cases that a person can calculate
on paper, a run where each check passes, and a new model that passes with no change of the check.
`tests/test_model_check_negative.py` has the cases that each check must find."""

import json

import numpy as np
import pytest

from chispa import cli
from chispa.parts import fit as models
from chispa.trust.independent import logistic, scores
from chispa.trust.model_check import model_commands
from chispa.trust.model_check.model_protocol import (
    NOT_APPLICABLE,
    PASS,
    ProtocolError,
    read_protocol,
    selected,
)
from tests import model_cases as cases


def test_the_second_scores_on_paper():
    # Pairs with the outcome first: 0.4 > 0.1, 0.4 = 0.4 (a half), 0.8 > 0.1 and 0.8 > 0.4.
    assert scores.auc(np.array([0.1, 0.4, 0.4, 0.8]), np.array([0, 0, 1, 1])) == 3.5 / 4
    assert scores.auc(np.array([0.2, 0.3]), np.array([1, 1])) is None
    # Mean square error 0.04 against 0.25 for the constant 0.5: the skill is 1 - 0.16.
    assert scores.brier_skill(np.array([0.2, 0.8]), np.array([0, 1]), 0.5) == pytest.approx(0.84)
    assert scores.brier_skill(np.array([0.2]), np.array([1]), 1.0) is None
    assert scores.observed_to_expected(np.array([0.25, 0.25]), np.array([1, 0])) == 2.0
    assert list(scores.mid_ranks(np.array([5.0, 1.0, 5.0, 3.0]))) == [3.5, 1.0, 3.5, 2.0]


def test_the_average_precision_on_paper():
    # In sequence: 0.9 (yes), then 0.5 two times (one yes), then 0.1 (no). Two steps gain recall:
    # 1/2 at the precision 1/1, and 1/2 at the precision 2/3 (the equal values are one step).
    found = scores.average_precision(np.array([0.5, 0.9, 0.1, 0.5]), np.array([1, 1, 0, 0]))
    assert found == pytest.approx(0.5 * 1 + 0.5 * 2 / 3)
    assert scores.average_precision(np.array([0.2, 0.3]), np.array([0, 0])) is None


def test_the_conditions_of_a_percentage_on_paper():
    limits = {"together": [0.8, 1.25], "year": [0.5, 2.0]}
    assert scores.is_percentage([0.9, 1.1], 1.0, [0.1, 0.2], limits)
    assert not scores.is_percentage([0.9, 1.1], 1.0, [0.1, -0.01], limits)  # A skill below 0.
    assert not scores.is_percentage([0.9, 1.1], 1.3, [0.1, 0.2], limits)  # Together too low.
    assert not scores.is_percentage([0.4, 1.1], 1.0, [0.1, 0.2], limits)  # One year too high.


def test_the_null_of_chance_has_a_seed_and_a_mean_of_one_half():
    values, yes = np.arange(200.0), np.array([1, 0] * 100)
    one, two = (
        scores.null_aucs(values, yes, 2000, [1, 2]),
        scores.null_aucs(values, yes, 2000, [1, 2]),
    )
    assert np.array_equal(one, two) and abs(one.mean() - 0.5) < 0.01
    assert np.isnan(scores.null_aucs(values, np.ones(200), 5, [1])).all()


def test_the_second_logistic_fit_agrees_with_the_code():
    random = np.random.default_rng(3)
    inputs = random.normal(size=(400, 3)) * [1.0, 10.0, 0.1]
    yes = (random.random(400) < 1 / (1 + np.exp(-inputs[:, 0]))).astype(float)
    code = models.logistic(inputs, yes, ("a", "b", "c"))
    second = logistic.fit(inputs, yes, 0.001, 100, 1e-12)
    assert np.allclose(second["mean"], code["mean"]) and np.allclose(
        second["spread"], code["spread"]
    )
    found = logistic.probability(second, inputs) - models.probability(code, inputs)
    assert np.abs(found).max() < 1e-5


def test_a_sound_run_passes_each_check(tmp_path, monkeypatch):
    files = cases.approve(tmp_path, cases.world(tmp_path, monkeypatch, cases.make_part()))
    report = model_commands.check(cases.chosen(files))
    checks = report["tasks"]["ember"]["checks"]
    assert {name: one["outcome"] for name, one in checks.items()} == dict.fromkeys(checks, PASS)
    assert list(checks) == ["M1", "M2", "M3", "M4", "M5", "M6", "M7", "M8"]
    assert (report["code"], report["findings"], report["coverage"]) == (0, [], {PASS: 8})
    # The second scores give each cell of the table: the years and the years together.
    assert "10 rows compared" in checks["M6"]["notes"][0]
    assert checks["M1"]["notes"] == [
        "history: the model file has its question and its mark only, and no record of its fit"
    ]
    # The report is the form of an approved performance baseline, and has no time in it.
    assert report["kind"] == "chispa model-check report" and report["performance"] == []
    assert model_commands.check(cases.chosen(files)) == report


def test_the_command_line_gives_the_report_and_the_exit_code(tmp_path, monkeypatch, capsys):
    files = cases.approve(tmp_path, cases.world(tmp_path, monkeypatch, cases.make_part()))
    arguments = ["model-check", str(files["evidence"]), "--protocol", str(files["protocol"])]
    arguments += ["--protocol-sha256", files["protocol_sha256"], "--data", str(files["data"])]
    arguments += ["--data-sha256", files["data_sha256"], "--approved", str(files["approved"])]
    arguments += [
        "--approved-sha256",
        files["approved_sha256"],
        "--findings",
        str(files["findings"]),
    ]
    arguments += ["--findings-sha256", files["findings_sha256"]]
    for name in ("pool", "models", "results"):
        arguments += [f"--{name}", str(files[name])]
    with pytest.raises(SystemExit) as stop:
        cli.main(arguments)
    assert stop.value.code == 0
    assert capsys.readouterr().out.splitlines()[-1].startswith("Result: PASS")


def test_a_new_model_with_its_own_file_passes_as_a_candidate(tmp_path, monkeypatch):
    # The approved model reads x1 and x2. The candidate reads x1 only: its file is different.
    approved = cases.approve(tmp_path, cases.world(tmp_path, monkeypatch, cases.make_part()))
    first = (approved["models"] / "ember.json").read_bytes()
    files = cases.world(tmp_path / "new", monkeypatch, cases.make_part(inputs=("x1",)))
    assert (files["models"] / "ember.json").read_bytes() != first
    found = model_commands.check(cases.chosen(files, candidate="ember"))
    assert found["code"] == 0, found["findings"]
    # The same engine with the approved model of the protocol: the candidate file is not it.
    found = model_commands.check(
        cases.chosen(files | {k: approved[k] for k in ("approved", "approved_sha256")})
    )
    assert (
        "the model file is not the approved file"
        in found["tasks"]["ember"]["checks"]["M1"]["failures"][0]
    )


def test_a_check_that_does_not_apply_has_the_reason_of_the_protocol(tmp_path, monkeypatch):
    files = cases.approve(tmp_path, cases.world(tmp_path, monkeypatch, cases.make_part()))
    body = cases.protocol()
    body["tasks"]["ember"]["not_applicable"] = {"M7": "no second fit for this kind of model"}
    files["protocol_sha256"] = cases.write_json(files["protocol"], body)
    checks = model_commands.check(cases.chosen(files))["tasks"]["ember"]["checks"]
    assert checks["M7"] == {
        "outcome": NOT_APPLICABLE,
        "failures": [],
        "notes": ["no second fit for this kind of model"],
        "agreement": None,
    }


def test_a_protocol_that_is_changed_or_not_valid_stops_the_check(tmp_path):
    path = tmp_path / "protocol.json"
    digest = cases.write_json(path, cases.protocol())
    assert read_protocol(path, digest)["tasks"]["ember"]["kind"] == "logistic"
    with pytest.raises(ProtocolError, match="not the approved"):
        read_protocol(path, "0" * 64)
    body = cases.protocol()
    body["tasks"]["ember"]["models"]["30 minutes"]["learn"] = [{"column": "x1", "near": 1}]
    with pytest.raises(ProtocolError, match="a condition has a column"):
        read_protocol(path, cases.write_json(path, body))
    body = json.loads(json.dumps(cases.protocol()))
    del body["control"]["null_seed"]
    with pytest.raises(ProtocolError, match="null_seed"):
        read_protocol(path, cases.write_json(path, body))


def test_the_conditions_of_a_rule_of_rows_on_paper():
    pool = {"year": np.array([1.0, 1.0, 1.0, 1.0]), "hours": np.array([-2.0, 0.0, 3.0, np.nan])}
    assert list(selected([{"column": "hours", "below": 0}], pool)) == [True, False, False, False]
    assert list(selected([{"column": "hours", "at_least": 0}], pool)) == [False, True, True, False]
    assert list(selected([{"column": "hours", "at_most": 0}], pool)) == [True, True, False, False]
    assert list(selected([{"column": "hours", "present": False}], pool)) == [False] * 3 + [True]


def test_a_protocol_file_with_the_condition_below_selects_the_rows(tmp_path):
    body = cases.protocol()
    rule = {"column": "hours", "below": 0}
    body["tasks"]["ember"]["models"]["30 minutes"]["learn"] = [rule]
    path = tmp_path / "protocol.json"
    found = read_protocol(path, cases.write_json(path, body))
    parsed = found["tasks"]["ember"]["models"]["30 minutes"]["learn"]
    pool = {"year": np.ones(4), "hours": np.array([-2.0, 0.0, 3.0, np.nan])}
    assert list(selected(parsed, pool)) == [True, False, False, False]
