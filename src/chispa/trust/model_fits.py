"""The checks M4, M5 and M7 of a task: the preprocessing, the model file and a second fit.

M4 calculates again what each fit must read from its training rows only: the base rate, and the
mean and the spread of each input of a logistic regression. It also compares the kind of each
answer in the model file with the kind that the second scores give (M6). M5 calculates the values
of the comparison years again from the model file, and compares them with the evidence. M7 fits
each logistic regression again with a second implementation, and compares the values.
`docs/method.md` 11.47 gives the rules and the tolerances.
"""

import numpy as np

from chispa.trust.independent import logistic, scores
from chispa.trust.model_checks import Case, not_checked, result
from chispa.trust.model_protocol import EXACT, NUMERICAL, outcome

TREES = "the settings of the trees come from the rows of each fit: M3 compares those rows"


def _close(found: float, wanted: float, tolerance: float) -> bool:
    return abs(found - wanted) <= tolerance * max(1.0, abs(wanted))


def preprocessing(case: Case, saved: dict | None, kinds: dict[str, str] | None) -> dict:
    """M4. `saved` is the model file as data, and `kinds` has the kind of each model from M6
    (None for a control: its scores are not those of the tables)."""
    failures, tolerance = [], case.protocol["tolerances"]["parameter"]
    for year in case.years:
        fits, training = case.found["fits"][str(year)], case.training_years(year)
        for label, model in case.task["models"].items():
            mask = case.rows(model["learn"], training)
            yes = outcome(model["outcome"], case.pool)[mask]
            params = fits["models"][model["name"]]
            if not len(yes):
                failures.append(f"{label}, fit for {year}: the protocol gives no training rows")
            elif not _close(params["base_rate"], float(yes.mean()), tolerance):
                failures.append(f"{label}, fit for {year}: the base rate is not that of its rows")
            if "mean" in params:
                failures += _scaled(case, params, mask, f"{label}, fit for {year}")
            for value, spec in model["values"].items():
                if spec["source"] == "logistic":
                    found = fits["baselines"][spec["fit"]]
                    failures += _scaled(case, found, mask, f"{label}, {value}, fit for {year}")
    failures += _kinds(case, saved, kinds)
    notes = [TREES] if case.task["kind"] == "trees" else []
    return result(failures, notes, EXACT if not failures else None)


def _scaled(case: Case, params: dict, mask: np.ndarray, where: str) -> list[str]:
    mean, spread = logistic.scale(case.matrix(params["inputs"], mask))
    tolerance = case.protocol["tolerances"]["parameter"]
    pairs = zip((*mean, *spread), (*params["mean"], *params["spread"]), strict=True)
    if all(_close(found, wanted, tolerance) for found, wanted in pairs):
        return []
    return [f"{where}: the mean or the spread is not that of the training rows"]


def _kinds(case: Case, saved: dict | None, kinds: dict[str, str] | None) -> list[str]:
    if kinds is None or saved is None:
        return []
    failures = []
    for label, model in case.task["models"].items():
        if model.get("kind") is None:
            continue
        found = (saved.get("answers") or {}).get(model["name"])
        if found != kinds.get(label):
            failures.append(
                f"{label}: the model file says '{found}'; the scores give '{kinds.get(label)}'"
            )
    return failures


def artifact_values(case: Case, saved: dict | None) -> dict:
    """M5. The values of the comparison years, from the model file, against the evidence."""
    if saved is None:
        return not_checked("M1 did not open the model file")
    largest, tolerance = 0.0, case.protocol["tolerances"]["probability"]
    for year in case.protocol["years"]["comparison"]:
        for label, model in case.task["models"].items():
            mask = case.rows(model["scored"], [year])
            found = file_values(case, saved, model, mask)
            evidence = case.predicted((label, "model"), year, mask)
            largest = max(largest, float(np.nanmax(np.abs(found - evidence), initial=0.0)))
            if np.isnan(evidence).any():
                largest = np.inf
    failures = [] if largest <= tolerance else [f"the largest difference is {largest}"]
    notes = [f"the largest difference of a value of the model file is {largest}"]
    notes.append("two evidence runs must give the same bytes: the procedure compares them")
    return result(failures, notes, EXACT if largest == 0 else NUMERICAL)


def file_values(case: Case, saved: dict, model: dict, mask: np.ndarray) -> np.ndarray:
    """Return the values of one model of the file for some rows. A logistic regression gets a
    second calculation. Trees use the library that fitted them. A model with `combine` gives
    the largest value of the models that it names."""
    found = np.zeros(int(mask.sum()))
    for name in model.get("combine", [model["name"]]):
        one = saved["models"][name]
        inputs = case.matrix(one["inputs"], mask)
        if "weights" in one:
            chance = logistic.probability(one, inputs)
        elif one["trees"] is None:
            chance = np.full(len(found), one["base_rate"])
        else:
            chance = one["trees"].predict_proba(inputs)[:, 1]
        found = np.maximum(found, chance)
    return found


def second_fit(case: Case) -> dict:
    """M7. Fit each logistic regression of each fold again, and compare the scored values. Each
    value must agree in the tolerance of the protocol. Two fits that agree in the tolerance can
    still put two near values in a different sequence: an AUC that then differs is a fact in the
    notes, not a failure. M6 compares the published AUC with the values of the code."""
    largest, notes = 0.0, []
    decimals = case.protocol["decimals"]["auc"]
    for year in case.years:
        for label, model in case.task["models"].items():
            for value, spec in model["values"].items():
                if spec["source"] not in ("model", "logistic"):
                    continue
                inputs = spec.get("inputs") or case.found["models"][label]["inputs"]
                found, evidence, yes = _refit(case, model, inputs, year, (label, value))
                largest = max(largest, float(np.max(np.abs(found - evidence), initial=0.0)))
                one, two = scores.auc(found, yes), scores.auc(evidence, yes)
                if one is not None and round(one, decimals) != round(two, decimals):
                    notes.append(f"{label}, {value}, {year}: the AUC {two}; second fit {one}")
    failures = []
    if largest > case.protocol["tolerances"]["probability"] or np.isnan(largest):
        failures.append(f"the largest difference of a value is {largest}")
    notes.insert(0, f"the largest difference of a value of the second fit is {largest}")
    return result(failures, notes, NUMERICAL)


def _refit(case: Case, model: dict, inputs: list[str], year: int, name: tuple) -> tuple:
    learn = case.rows(model["learn"], case.training_years(year))
    yes = outcome(model["outcome"], case.pool)
    second = logistic.fit(case.matrix(inputs, learn), yes[learn], case.protocol["penalty"])
    scored = case.rows(model["scored"], [year])
    found = logistic.probability(second, case.matrix(inputs, scored))
    return found, case.predicted(name, year, scored), yes[scored]
