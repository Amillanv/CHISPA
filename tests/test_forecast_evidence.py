"""Tests of the evidence of the growth forecast: the pool of fronts that it writes, its digest of
the training rows and its negative control agree with what `chispa model-check` reads and makes."""

import csv
import io

import numpy as np

from chispa import config
from chispa.evaluation.forecast import forecast_evidence, forecast_run
from chispa.evaluation.report import write_tables
from chispa.parts import fit as models
from chispa.trust.model_check import (
    model_checks,
    model_evidence,
    model_fits,
    model_performance,
    model_rows,
    model_scores,
)
from chispa.trust.model_check.model_case import Case
from tests import model_cases

NAN = float("nan")


def case(seed: int, rows: int, wind: bool = False) -> dict:
    random = np.random.default_rng(seed)
    found = {"x": random.random((rows, 2)), "y": (random.random(rows) < 0.5).astype(float)}
    found["x"][0, 1] = NAN  # The trees read a missing input.
    found |= {"names": ["a", "b_s" if wind else "b"], "small": random.random(rows) < 0.3}
    found["persistence"] = random.random(rows)
    return found | ({"wind": random.random(rows)} if wind else {})


def cases() -> dict:
    return {
        year: {("new_ground", 12): case(year, 5), ("sector", 12): case(year + 1, 8, wind=True)}
        for year in (2019, 2020, 2021)
    }


def test_the_pool_of_fronts_gives_the_digest_of_the_training_rows(tmp_path):
    found = cases()
    digests = forecast_evidence.write_pool(tmp_path / "fronts", found)
    assert sorted(digests) == ["2019.csv", "2020.csv", "2021.csv"]
    pool, read = model_rows.read_pool(tmp_path / "fronts", [2019, 2020, 2021])
    assert read == digests
    # The training rows of the fold of 2021: each row of 2019 and 2020.
    mask = model_rows.of_years(pool, [2019, 2020])
    keys = model_rows.keys(pool, mask, list(forecast_evidence.KEY))
    record = forecast_evidence.training_rows(found, (2019, 2020))
    assert (record["rows"], record["sha256"]) == (26, model_rows.digest(keys))
    # A missing input stays missing; a column of a different question is empty.
    first = np.flatnonzero((pool["year"] == 2019) & (pool["question"] == 0))[0]
    assert np.isnan(pool["b"][first]) and np.isnan(pool["b_s"][first])


def test_the_control_of_the_forecast_is_the_control_that_the_check_makes(tmp_path):
    found = cases()
    forecast_evidence.write_pool(tmp_path / "fronts", found)
    pool, _ = model_rows.read_pool(tmp_path / "fronts", [2019, 2020, 2021])
    mine = forecast_evidence.controlled(found, 7)
    theirs = model_rows.controlled(pool, 7, ["y"], ["year", "question", "hours"])
    for year, of_year in mine.items():
        for (question, hours), one in of_year.items():
            code = 0 if question == "new_ground" else 2
            at = (pool["year"] == year) & (pool["question"] == code) & (pool["hours"] == hours)
            assert np.array_equal(theirs["y"][at], one["y"])


def wide_protocol() -> dict:
    """Return a protocol of the forecast for the cases of `cases`: two questions at 12 hours."""
    found = model_cases.protocol()
    found["key"] = list(forecast_evidence.KEY)
    found["years"] = {"fit": [2019, 2020, 2021], "comparison": [2022], "test": []}
    columns = {"rows": "rows", "yes": "positive", "expected": "expected_trees"}
    columns |= {"brier_skill": "brier_skill_trees", "average_precision": "average_precision_trees"}
    columns["auc"] = {"model": "auc_trees", "regression": "auc_regression"}
    columns["auc"] |= {"persistence": "auc_persistence", "wind": "auc_wind"}
    models = {}
    for code, question in ((0, "new_ground"), (2, "sector")):
        learn = [{"column": "question", "equals": code}, {"column": "hours", "equals": 12}]
        for small, size in forecast_evidence.SIZES.items():
            values = {"model": {"source": "model"}, "persistence": column("persistence")}
            values["regression"] = {"source": "logistic", "fit": f"regression_{question}_12"}
            values |= {"wind": column("wind")} if question == "sector" else {}
            own = [*learn, {"column": "small", "equals": int(small)}]
            model = {"name": f"{question}_12", "learn": learn, "scored": own, "constant": own}
            model |= {"outcome": {"column": "y", "equals": 1}, "values": values}
            models[f"{question}, 12 hours, {size}"] = model | {
                "row": {"question": question, "hours": "12", "size": size}
            }
    task = {"kind": "trees", "artifact": "forecast.pkl", "missing_inputs": "permitted"}
    task["table"] = {"file": "forecast.csv", "columns": columns}
    return found | {"tasks": {"forecast": task | {"models": models}}}


def column(name: str) -> dict:
    return {"source": "column", "column": name, "sign": 1}


def test_the_second_scores_of_the_forecast_give_its_wide_table(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "FRONT_YEARS", (2019, 2020, 2021))
    monkeypatch.setattr(config, "TREES_MAX", 4)
    monkeypatch.setattr(config, "TREES_LEAVES", (4,))
    monkeypatch.setattr(config, "TREES_MIN_LEAF", 3)
    found = {
        year: {("new_ground", 12): case(year, 80), ("sector", 12): case(year + 50, 90, wind=True)}
        for year in (2019, 2020, 2021, 2022)
    }
    text, fits = io.StringIO(), {}
    writer = csv.writer(text, lineterminator="\n")
    writer.writerow(forecast_evidence.COLUMNS)
    for year in found:  # The evidence of the adapter, and the table of `chispa forecast`.
        training = tuple(one for one in config.FRONT_YEARS if one != year)
        fits[str(year)] = forecast_evidence.fold(found, year, training, writer)
        rows = []
        for key in forecast_evidence.cases_of(found[year]):
            train = forecast_run.training(found, training, key)
            chances, _ = forecast_run._models(train, found[year][key])
            rows += forecast_run._scores(key, train, found[year][key], chances)
        write_tables({"forecast": rows}, year, tmp_path / "results")
    forecast_evidence.write_pool(tmp_path / "fronts", found)
    pool, _ = model_rows.read_pool(tmp_path / "fronts", list(found))
    values = model_evidence.values_of(text.getvalue().encode(), list(forecast_evidence.KEY))
    task = {"fits": fits, "models": forecast_evidence.model_names(found[2019])}
    protocol = wide_protocol()
    second, _, failures = model_scores.second_scores(Case(protocol, pool, values, "forecast", task))
    assert failures == []
    m6 = model_scores.tables(
        Case(protocol, pool, values, "forecast", task), second, tmp_path / "results"
    )
    assert (m6["outcome"], m6["failures"]) == ("PASS", [])
    m8 = model_scores.references(Case(protocol, pool, values, "forecast", task), second)
    assert (m8["outcome"], m8["failures"]) == ("PASS", [])
    # M2 reads the inputs of a model and of its own baselines: no input of the sector question.
    notes = model_checks.inputs(Case(protocol, pool, values, "forecast", task), None)["notes"]
    assert any(text.startswith("sector, 12 hours") and "b_s" in text for text in notes)
    assert not any(text.startswith("new_ground") and "b_s" in text for text in notes)
    # M5: a file of trees by (question, hours), with their inputs in `names`, as `--trees` saves it.
    saved = {"models": {}, "names": {}}
    for key in forecast_evidence.cases_of(found[2019]):
        train = forecast_run.training(found, config.FRONT_YEARS, key)
        saved["models"][key] = models.trees(train["x"], train["y"], train["years"])
        saved["names"][key] = list(found[2019][key]["names"])
    m5 = model_fits.artifact_values(Case(protocol, pool, values, "forecast", task), saved)
    assert (m5["outcome"], m5["agreement"]) == ("PASS", "EXACT")
    del saved["models"][("sector", 12)]
    m5 = model_fits.artifact_values(Case(protocol, pool, values, "forecast", task), saved)
    assert m5["failures"][0] == "sector, 12 hours, 3 or more: the model file has no model sector_12"
    # A value of the protocol with no column of AUC in the table has no scores.
    protocol["tasks"]["forecast"]["models"]["sector, 12 hours, 1 or 2"]["values"]["near"] = column(
        "a"
    )
    m8 = model_scores.references(Case(protocol, pool, values, "forecast", task), second)
    assert m8["failures"] == ["sector, 12 hours, 1 or 2: no scores of near"]


def test_an_approved_auc_with_no_value_now_is_listed():
    row = {"year": "2025", "model": "sector, 12 hours, 1 or 2", "auc_trees": 0.81}
    approved = {"tasks": {"forecast": {"scores": [row | {"auc_wind": 0.6}]}}}
    found = model_performance.performance({"forecast": {"scores": [row]}}, approved)
    key = ["2025", "sector, 12 hours, 1 or 2", "auc_wind"]
    assert found == [{"task": "forecast", "row": key, "approved": 0.6, "now": None}]


def test_the_performance_of_a_wide_table_against_the_approved():
    row = {"year": "2025", "model": "sector, 12 hours, 1 or 2", "auc_trees": 0.81, "auc_wind": 0.6}
    approved = {"tasks": {"forecast": {"scores": [row | {"auc_trees": 0.8}]}}}
    found = model_performance.performance({"forecast": {"scores": [row]}}, approved)
    assert found == [
        {
            "task": "forecast",
            "row": ["2025", "sector, 12 hours, 1 or 2", "auc_trees"],
            "approved": 0.8,
            "now": 0.81,
        }
    ]
