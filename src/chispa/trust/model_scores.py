"""The checks M6 and M8 of a task: the second scores, the references and the negative control.

M6 calculates each score of the table `scores` again with a second implementation (`docs/method.md`
11.21): from the values of the evidence, the outcomes of the pool and the base rate of the training
rows. A baseline that is a pool column gets its values from the pool, not from the evidence. Then
M6 compares each cell with the table: a tolerance applies only where the protocol gives one.

M8 makes sure that each value of the protocol has its scores, and it fits a reference model (a
second logistic regression) for trees. In a negative control, M8 compares the mean AUC of each
model with a seeded null distribution: the AUC of the same values against the outcomes of the year
in a random sequence. The control outcomes have a random sequence in each year and moment, thus
the units of a year are exchangeable, and this null holds for their dependence and their number.
"""

import csv
from pathlib import Path

import numpy as np

from chispa.trust.independent import logistic, scores
from chispa.trust.model_checks import Case, result
from chispa.trust.model_protocol import EXACT, LEVELLED, NUMERICAL, outcome
from chispa.trust.raw_manifest import read_bytes

LEVEL = ("expected", "observed_to_expected", "brier_skill")
COLUMNS = ("rows", "yes", "base_rate", "auc", *LEVEL, "level_smallest_year", "level_largest_year")
COLUMNS += ("answer",)
PLACES = {"base_rate": "share", "auc": "auc", "expected": "expected", "brier_skill": "brier_skill"}
PLACES |= {"observed_to_expected": "share", "level_smallest_year": "share"}
PLACES |= {"level_largest_year": "share"}
TABLE_KEY = ("model", "year", "role", "value")


def second_scores(case: Case) -> tuple[list[dict], dict[str, str], list[str]]:
    """Return the rows of the table `scores` of the task, the kind of the answer of each model,
    and the failures of the baselines that are pool columns."""
    table, kinds, failures = [], {}, []
    for label, model in case.task["models"].items():
        of_value = {}
        for value, spec in model["values"].items():
            of_value[value], problems = _years(case, (label, value), model, spec)
            failures += problems
        rows, kinds[label] = _rows(case, label, model, of_value)
        table += rows
    return table, kinds, failures


def _years(case: Case, name: tuple, model: dict, spec: dict) -> tuple[dict, list[str]]:
    found, failures, yes_of = {}, [], outcome(model["outcome"], case.pool)
    for year in case.years:
        learn = case.rows(model["learn"], case.training_years(year))
        constant = float(yes_of[learn].mean()) if learn.any() else None
        mask, values = _values(case, name, model, spec, year)
        if spec["source"] == "column":
            column = spec["sign"] * np.nan_to_num(case.pool[spec["column"]][mask], nan=0.0)
            if not np.array_equal(values, column):
                failures.append(f"{', '.join(name)}, {year}: the values are not those of the pool")
            values = column
        yes = yes_of[mask] if len(values) == int(mask.sum()) else np.full(len(values), np.nan)
        found[year] = _measures(values, yes, constant, spec["source"] in LEVELLED)
        for count, rules in model.get("counts", {}).items():
            found[year][count] = int(case.rows(rules, [year]).sum())
    return found, failures


def _values(case: Case, name: tuple, model: dict, spec: dict, year: int) -> tuple:
    """Return the rows of one value in one year, and the values of the evidence for them."""
    if spec["source"] != "positional":
        mask = case.rows(model["scored"], [year])
        return mask, case.predicted(name, year, mask)
    one = case.values.get((case.name, *name))
    values = one["prediction"][one["year"] == year] if one else np.array([])
    return case.rows(spec["population"], [year]), values


def _measures(values: np.ndarray, yes: np.ndarray, constant: float | None, levelled: bool) -> dict:
    """Return the scores of one year at full precision. Only a probability gets a level."""
    found = {"rows": len(yes), "yes": int(np.nansum(yes)), "auc": scores.auc(values, yes)}
    found["base_rate"] = found["yes"] / len(yes) if len(yes) else None
    if not levelled:
        return found | dict.fromkeys(LEVEL)
    skill = None if constant is None else scores.brier_skill(values, yes, constant)
    found |= {"expected": float(np.sum(values)), "brier_skill": skill}
    return found | {"observed_to_expected": scores.observed_to_expected(values, yes)}


def _rows(case: Case, label: str, model: dict, of_value: dict) -> tuple[list[dict], str | None]:
    """Return the rows of one model, for each year and for the fit years together, and its kind."""
    fit, protocol = case.protocol["years"]["fit"], case.protocol
    together = {}
    for value, of_year in of_value.items():
        levelled = model["values"][value]["source"] in LEVELLED
        together[value] = _together([of_year[year] for year in fit], levelled, protocol)
    kind = _kind(model.get("kind"), of_value, together, fit)
    if kind is not None and model["kind"]["rule"] == "rank":
        together["model"]["answer"] = kind
    rows, counts = [], list(model.get("counts", {}))
    for value, of_year in of_value.items():
        extra = counts if value == "model" else []
        for year, found in [*of_year.items(), (f"{fit[0]} to {fit[-1]}", together[value])]:
            role = "together" if year not in of_year else "fit" if year in fit else "comparison"
            head = {"part": case.name, "model": label, "year": str(year), "value": value}
            rows.append(head | {"role": protocol["roles"][role]} | _printed(found, protocol, extra))
    return rows, kind


def _printed(found: dict, protocol: dict, counts: list[str]) -> dict:
    """Return one row of the table with the decimals of the protocol."""
    decimals = protocol["decimals"]
    row = {name: found.get(name) for name in ("rows", "yes", "answer", *counts)}
    for name, place in PLACES.items():
        row[name] = _printed_value(found.get(name), decimals[place])
    return row


def _printed_value(value: float | None, decimals: int) -> float | None:
    return None if value is None else round(float(value), decimals)


def _together(years: list[dict], levelled: bool, protocol: dict) -> dict:
    """Return the scores of the fit years together: the sums, the mean AUC, and the level.

    The method does not say if the level of the years together comes from the full values of
    each year or from their printed values. The protocol freezes one reading (`together_from`).
    With "printed", the expected number, observed to expected and the Brier skill score of each
    year get the decimals of the table first. A run with the other reading measures the
    difference: a rule finding."""
    percentage, decimals = protocol["percentage"], protocol["decimals"]
    if percentage["together_from"] == "printed":
        places = {name: decimals[PLACES[name]] for name in LEVEL}
        years = [one | {n: _printed_value(one[n], d) for n, d in places.items()} for one in years]
    found = {"rows": sum(one["rows"] for one in years), "yes": sum(one["yes"] for one in years)}
    found["base_rate"] = found["yes"] / found["rows"] if found["rows"] else None
    aucs = [one["auc"] for one in years if one["auc"] is not None]
    found["auc"] = float(np.mean(aucs)) if aucs else None
    for name in set(years[0]) - set(COLUMNS):
        found[name] = sum(one[name] for one in years)
    if not levelled:
        return found
    levels = [one["observed_to_expected"] for one in years]
    skills = [one["brier_skill"] for one in years]
    found["expected"] = sum(one["expected"] for one in years)
    found["observed_to_expected"] = found["yes"] / found["expected"] if found["expected"] else None
    found |= {"brier_skill": min(skills), "level_smallest_year": min(levels)}
    found["level_largest_year"] = max(levels)
    holds = scores.is_percentage(levels, found["observed_to_expected"], skills, percentage)
    return found | {"answer": percentage["texts"]["yes" if holds else "no"]}


def _kind(spec: dict | None, of_value: dict, together: dict, fit: list[int]) -> str | None:
    """Return the kind of the answer of a model by the rule of its protocol."""
    if spec is None:
        return None
    if spec["rule"] == "level":
        return together[spec["value"]].get("answer")
    found = together["model"]
    yes = found["yes"] + (found.get(spec["extra"], 0) if spec.get("extra") else 0)
    if yes < spec["min_yes"]:
        return spec["texts"]["few"]
    pairs = [(of_value["model"][y]["auc"], of_value[spec["baseline"]][y]["auc"]) for y in fit]
    above = sum(one is not None and two is not None and one > two for one, two in pairs)
    better = found["auc"] > together[spec["baseline"]]["auc"]
    return spec["texts"]["yes" if better and above >= spec["min_years"] else "no"]


def tables(case: Case, rows: list[dict], folder: Path) -> dict:
    """M6. Compare each row of the second scores with the row of the table `scores`."""
    wanted = {tuple(row[name] for name in TABLE_KEY): row for row in rows}
    found, failures, numerical = _table_rows(case, folder), [], 0
    for key in sorted(set(wanted) - set(found)):
        failures.append(f"the table has no row {key}")
    for key in sorted(set(found) - set(wanted)):
        failures.append(f"the table has a row that the protocol does not give: {key}")
    printed = case.protocol["tolerances"]["printed"]
    for key in sorted(set(wanted) & set(found)):
        for name in (*COLUMNS, *(set(wanted[key]) - set(COLUMNS) - {"part", *TABLE_KEY})):
            one, two = wanted[key].get(name), found[key].get(name)
            if one == two:
                continue
            numbers = isinstance(one, int | float) and isinstance(two, int | float)
            if numbers and abs(one - two) <= printed.get(name, 0.0):
                numerical += 1
                continue
            failures.append(f"{key}, {name}: the table has {two}, the second scores give {one}")
    notes = [f"{len(wanted)} rows compared; {numerical} cells agree in a tolerance only"]
    return result(failures, notes, NUMERICAL if numerical else EXACT)


def _table_rows(case: Case, folder: Path) -> dict[tuple, dict]:
    """Return the rows of the task in the tables `scores` of each year, as numbers and text."""
    found = {}
    for year in case.years:
        data = read_bytes(folder / str(year) / "scores.csv").decode()
        for row in csv.DictReader(data.splitlines()):
            if row["part"] == case.name:
                values = {name: _number(name, text) for name, text in row.items()}
                found[tuple(values[name] for name in TABLE_KEY)] = values
    return found


def _number(name: str, text: str) -> object:
    if text == "" or name in ("part", *TABLE_KEY, "answer"):
        return text or None
    return int(text) if name in ("rows", "yes") or text.isdigit() else float(text)


def references(case: Case, rows: list[dict]) -> dict:
    """M8. Each value of the protocol has its scores. Trees get a reference model: a second
    logistic regression on the same inputs, with its mean AUC beside that of the model."""
    failures, notes, fit = [], [], case.protocol["years"]["fit"]
    scored = {(row["model"], row["value"]) for row in rows if row["rows"]}
    for label, model in case.task["models"].items():
        failures += [
            f"{label}: no scores of {value}"
            for value in model["values"]
            if (label, value) not in scored
        ]
        if case.task["kind"] == "trees":
            aucs = [_reference(case, label, model, year) for year in fit]
            mean = np.mean([one for one in aucs if one is not None]) if any(aucs) else None
            notes.append(f"{label}: the reference model has the mean AUC {mean}")
    notes.append("the negative control is a separate evidence run (--control)")
    return result(failures, notes)


def _reference(case: Case, label: str, model: dict, year: int) -> float | None:
    inputs, yes = case.found["models"][label]["inputs"], outcome(model["outcome"], case.pool)
    learn = case.rows(model["learn"], case.training_years(year))
    second = logistic.fit(case.matrix(inputs, learn), yes[learn], case.protocol["penalty"])
    scored = case.rows(model["scored"], [year])
    return scores.auc(logistic.probability(second, case.matrix(inputs, scored)), yes[scored])


def control(case: Case, number: int, tests: int) -> dict:
    """M8 of a negative control. `number` is the place of the task in the run, and `tests` the
    number of models of the run: each model must have a p-value of alpha / tests or more."""
    spec, fit, failures, notes = case.protocol["control"], case.protocol["years"]["fit"], [], []
    least = spec["alpha"] / tests
    for at, (label, model) in enumerate(case.task["models"].items()):
        observed, draws = [], []
        for year in fit:
            mask = case.rows(model["scored"], [year])
            values, yes = (
                case.predicted((label, "model"), year, mask),
                outcome(model["outcome"], case.pool)[mask],
            )
            observed.append(scores.auc(values, yes))
            seed = [spec["null_seed"], number, at, year]
            draws.append(scores.null_aucs(values, yes, spec["permutations"], seed))
        mean = float(np.mean([one for one in observed if one is not None]))
        null = np.nanmean(np.array(draws), axis=0)
        chance = (1 + int((null >= mean).sum())) / (len(null) + 1)
        top = np.percentile(null, 99)
        text = f"{label}: mean AUC {mean:.4f}, p {chance:.5f}"
        notes.append(f"{text}, 99 percent of chance {top:.4f}")
        if chance < least:
            failures.append(
                f"{label}: a signal in a control (p {chance:.5f} < {least:.5f}): a leak"
            )
    return result(failures, notes)
