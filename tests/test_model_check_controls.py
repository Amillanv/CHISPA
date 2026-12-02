"""Tests of the negative control of `chispa model-check`, of the frozen reading of the years
together, and of the rule of a rank.

A control gives the outcomes of the pool a seeded random sequence in each year and moment. Then
no model can have a signal on the rows that it scores. A part that memorizes its training rows has
none, unless a fold also reads the year that it scores: the control must then find the leak."""

import pytest

from chispa.evaluation import scores
from chispa.trust.model_check import model_commands, model_scores
from chispa.trust.model_check.model_protocol import FAIL, NOT_APPLICABLE, PASS, ProtocolError
from tests import model_cases as cases


def control_report(tmp_path, monkeypatch, part, body=None) -> dict:
    files = cases.world(tmp_path, monkeypatch, part, control=7, body=body)
    report = model_commands.check(cases.chosen(files, candidate=part.NAME))
    return report["tasks"][part.NAME]["checks"]


def test_a_sound_model_has_no_signal_in_a_control(tmp_path, monkeypatch):
    checks = control_report(tmp_path, monkeypatch, cases.make_part())
    assert checks["M8"]["outcome"] == PASS, checks["M8"]
    # The check makes the random sequence again from the seed: the control rows are those of M3.
    assert checks["M3"]["outcome"] == checks["M7"]["outcome"] == PASS
    assert checks["M5"]["outcome"] == checks["M6"]["outcome"] == NOT_APPLICABLE


def test_a_model_that_memorizes_has_no_signal_with_sound_folds(tmp_path, monkeypatch):
    checks = control_report(tmp_path, monkeypatch, cases.memory_part(), cases.memory_protocol())
    assert checks["M8"]["outcome"] == PASS, checks["M8"]
    assert checks["M7"]["outcome"] == NOT_APPLICABLE


def test_the_control_finds_a_fold_that_reads_the_year_that_it_scores(tmp_path, monkeypatch):
    monkeypatch.setattr(scores, "fitted_of_years", cases.leaky_folds)
    checks = control_report(tmp_path, monkeypatch, cases.memory_part(), cases.memory_protocol())
    assert checks["M8"]["outcome"] == FAIL
    assert "a signal in a control" in checks["M8"]["failures"][0]


def test_a_control_with_a_seed_that_is_not_approved_stops_the_check(tmp_path, monkeypatch):
    files = cases.world(tmp_path, monkeypatch, cases.make_part(), control=8)
    with pytest.raises(ProtocolError, match="not 7"):
        model_commands.check(cases.chosen(files, candidate="ember"))


def test_the_other_reading_of_the_years_together_measures_a_difference(tmp_path, monkeypatch):
    # The code adds the printed expected number of each year. The full values give a different
    # level for these small years: with the reading "full", the difference is a finding.
    files = cases.world(tmp_path, monkeypatch, cases.make_part(inputs=("x1",)))
    found = model_commands.check(cases.chosen(files, candidate="ember"))
    assert found["tasks"]["ember"]["checks"]["M6"]["outcome"] == PASS
    body = cases.protocol()
    body["percentage"]["together_from"] = "full"
    files["protocol_sha256"] = cases.write_json(files["protocol"], body)
    found = model_commands.check(cases.chosen(files, candidate="ember"))
    failures = found["tasks"]["ember"]["checks"]["M6"]["failures"]
    row = "('30 minutes', '2019 to 2021', 'cross-validation by year, the years together', 'model')"
    assert failures == [
        f"{row}, expected: the table has 142.3, the second scores give 142.4",
        f"{row}, observed_to_expected: the table has 0.9979, the second scores give 0.9975",
    ]


def test_the_rule_of_a_rank_on_paper():
    texts = {"yes": "a rank", "few": "no rank: few", "no": "no rank: the distance does as well"}
    spec = {"rule": "rank", "baseline": "distance", "min_yes": 5, "min_years": 2}
    spec |= {"extra": "yes_before_moment", "texts": texts}
    of_value = {
        "model": {2019: {"auc": 0.7}, 2020: {"auc": 0.6}, 2021: {"auc": 0.8}},
        "distance": {2019: {"auc": 0.6}, 2020: {"auc": 0.65}, 2021: {"auc": 0.7}},
    }
    together = {"model": {"yes": 3, "yes_before_moment": 2, "auc": 0.7}, "distance": {"auc": 0.65}}
    fit = [2019, 2020, 2021]
    # 3 + 2 answers yes; better in 2019 and 2021; a mean AUC of 0.7 against 0.65.
    assert model_scores._kind(spec, of_value, together, fit) == "a rank"
    assert model_scores._kind(spec | {"min_years": 3}, of_value, together, fit) == texts["no"]
    assert model_scores._kind(spec | {"min_yes": 6}, of_value, together, fit) == texts["few"]
