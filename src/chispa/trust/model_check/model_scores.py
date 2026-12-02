"""The checks M6 and M8 of a task: the second scores, the references and the negative control.

M6 calculates each score of the table `scores` again with a second implementation (`docs/method.md`
11.21): from the values of the evidence, the outcomes of the pool and the base rate of the training
rows. A baseline that is a pool column gets its values from the pool, not from the evidence. Then
M6 compares each cell with the table: a tolerance applies only where the protocol gives one.

M8 makes sure that each value of the protocol has its scores, and it fits a reference model (a
second logistic regression) for trees. In a negative control, M8 compares the AUC of each model in
each fit year with the permutation distribution of the year: the AUC of the same values against the
outcomes of the year in a random sequence. The seeded sequences of the protocol give a Monte Carlo
approximation of it, not the exact distribution. A significant result is a finding, not a proof.
"""

import csv
from pathlib import Path

import numpy as np

from chispa.trust.independent import logistic, scores
from chispa.trust.model_check import model_wide
from chispa.trust.model_check.model_case import Case, not_checked, result
from chispa.trust.model_check.model_protocol import EXACT, LEVELLED, NUMERICAL, outcome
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
        if "table" in case.task:  # A table with one row for each model and year.
            table += model_wide.rows(case, label, model, of_value)
            kinds[label] = None
            continue
        rows, kinds[label] = _rows(case, label, model, of_value)
        table += rows
    return table, kinds, failures


def _years(case: Case, name: tuple, model: dict, spec: dict) -> tuple[dict, list[str]]:
    found, failures, yes_of = {}, [], outcome(model["outcome"], case.pool)
    for year in case.years:
        # The rows of the constant of the Brier skill score: the training rows of the model, or
        # those that the protocol gives (`constant`).
        learn = case.rows(model.get("constant", model["learn"]), case.training_years(year))
        constant = float(yes_of[learn].mean()) if learn.any() else None
        mask, values = _values(case, name, model, spec, year)
        if spec["source"] == "column":
            column = spec["sign"] * np.nan_to_num(case.pool[spec["column"]][mask], nan=0.0)
            if not np.array_equal(values, column):
                failures.append(f"{', '.join(name)}, {year}: the values are not those of the pool")
            values = column
        yes = yes_of[mask] if len(values) == int(mask.sum()) else np.full(len(values), np.nan)
        found[year] = _measures(values, yes, constant, spec["source"] in LEVELLED)
        if "table" in case.task and spec["source"] == "model":
            found[year]["average_precision"] = scores.average_precision(values, yes)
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
    if "undefined" in found:
        row["undefined"] = found["undefined"]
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
    if None in (*levels, *skills, found["observed_to_expected"]):
        # A year with no level: the conditions of a percentage cannot be established.
        return found | {"answer": None, "undefined": "a year has no level or no skill score"}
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
    if None in (found["auc"], together[spec["baseline"]]["auc"]):
        return None  # No AUC of a side: the rule cannot be established.
    better = found["auc"] > together[spec["baseline"]]["auc"]
    return spec["texts"]["yes" if better and above >= spec["min_years"] else "no"]


def tables(case: Case, rows: list[dict], folder: Path) -> dict:
    """M6. Compare each row of the second scores with the row of the table `scores`, or of the
    table of the task (`model_wide.py`)."""
    if "table" in case.task:
        return model_wide.compare(case, rows, folder)
    wanted = {tuple(row[name] for name in TABLE_KEY): row for row in rows}
    (found, failures), numerical = _table_rows(case, folder), 0
    for key in sorted(set(wanted) - set(found)):
        failures.append(f"the table has no row {key}")
    for key in sorted(set(found) - set(wanted)):
        failures.append(f"the table has a row that the protocol does not give: {key}")
    printed = case.protocol["tolerances"]["printed"]
    for key in sorted(set(wanted) & set(found)):
        extra = set(wanted[key]) - set(COLUMNS) - {"part", "undefined", *TABLE_KEY}
        if "undefined" in wanted[key]:
            failures.append(f"{key}: {wanted[key]['undefined']}: no percentage can be established")
        for name in (*COLUMNS, *sorted(extra)):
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


def _table_rows(case: Case, folder: Path) -> tuple[dict[tuple, dict], list[str]]:
    """Return the rows of the task in the tables `scores` of each year, as numbers and text, and
    a failure for each key that is in the tables two times or more: the check does not choose."""
    found, places, failures = {}, {}, []
    for year in case.years:
        data = read_bytes(folder / str(year) / "scores.csv").decode()
        for line, row in enumerate(csv.DictReader(data.splitlines()), start=2):
            if row["part"] == case.name:
                values = {name: _number(name, text) for name, text in row.items()}
                key = tuple(values[name] for name in TABLE_KEY)
                places.setdefault(key, []).append(f"{year}/scores.csv line {line}")
                found[key] = values
    for key, at in places.items():
        if len(at) > 1:
            failures.append(f"the tables have the row {key} {len(at)} times: {', '.join(at)}")
            found.pop(key)
    return found, failures


def _number(name: str, text: str) -> object:
    if text == "" or name in ("part", *TABLE_KEY, "answer"):
        return text or None
    return int(text) if name in ("rows", "yes") or text.isdigit() else float(text)


def references(case: Case, rows: list[dict]) -> dict:
    """M8. Each value of the protocol has its scores. Trees get a reference model: a second
    logistic regression on the same inputs, with its mean AUC beside that of the model."""
    failures, notes, fit = [], [], case.protocol["years"]["fit"]
    if "table" in case.task:
        scored = model_wide.scored(case, rows)
    else:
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
    second = case.second_fit(inputs, learn, yes)
    scored = case.rows(model["scored"], [year])
    return scores.auc(logistic.probability(second, case.matrix(inputs, scored, learn)), yes[scored])


def control(case: Case, number: int, tests: int) -> dict:
    """M8 of a negative control. Each model in each fit year is one test: its AUC against a Monte
    Carlo approximation of the permutation distribution of that year, p = (1 + null AUC values at
    or above it) / (sequences + 1). `number` is the place of the task in the run, `tests` the number
    of tests of the run: each p-value must be alpha / tests or more. With too few random
    sequences, no p-value can be so small: the control is then not checked."""
    spec, fit, failures, notes = case.protocol["control"], case.protocol["years"]["fit"], [], []
    least = spec["alpha"] / tests
    if 1 / (spec["permutations"] + 1) >= least:
        reason = f"not checked: {spec['permutations']} random sequences cannot give p < {least}"
        return not_checked(reason)
    for at, (label, model) in enumerate(case.task["models"].items()):
        smallest = (2.0, 0)  # Above each p-value: the first test replaces it.
        for year in fit:
            mask = case.rows(model["scored"], [year])
            values = case.predicted((label, "model"), year, mask)
            yes = outcome(model["outcome"], case.pool)[mask]
            found = scores.auc(values, yes)
            if found is None:
                notes.append(f"{label}, {year}: one outcome only: no test")
                continue
            null = scores.null_aucs(
                values, yes, spec["permutations"], [spec["null_seed"], number, at, year]
            )
            chance = (1 + int((null >= found).sum())) / (len(null) + 1)
            smallest = min(smallest, (chance, year))
            if chance < least:
                text = f"{label}, {year}: a significant control (AUC {found:.4f}, Monte Carlo"
                failures.append(
                    f"{text} p {chance:.6f}): a finding to examine, not a proof of a leak"
                )
        lowest = f"the smallest Monte Carlo p-value {smallest[0]:.6f} ({smallest[1]})"
        notes.append(f"{label}: {lowest}; limit {least:.6f}")
    return result(failures, notes)
