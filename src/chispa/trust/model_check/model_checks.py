"""The checks M2 and M3 of a task: the inputs and the outcome, and the separation.

M2 does a check of the inputs that each model reads. M3 gets the expected rows of each fit and of
each value from the pool and the approved protocol, and it compares them with the rows that the
evidence names: a row that is absent, two times there or not expected is a failure. It also
compares what each model fit read with the rows, inputs and outcomes of the protocol.
`docs/method.md` 11.47 gives the rules.
"""

from collections import Counter
from datetime import UTC, datetime

import numpy as np

from chispa.trust.independent import scores
from chispa.trust.model_check import model_fits
from chispa.trust.model_check import model_rows as rows
from chispa.trust.model_check.model_case import Case, fit_digest, result
from chispa.trust.model_check.model_protocol import outcome

DAY_S, KM_PER_DEGREE = 86_400, 111.32
EXAMPLES = 3  # The report gives the first examples of each kind of difference.


def inputs(case: Case, saved: dict | None) -> dict:
    """M2. Each input of each model is a pool column, not an outcome, and a finite number: the
    inputs of each fold, of each fitted baseline and of the model file. The AUC of one input
    alone is a diagnostic only: it is not proof of a leak, or of no leak."""
    failures, notes, limit = [], [], case.protocol["diagnostic"]["single_input_auc"]
    for label, model in case.task["models"].items():
        names = _all_inputs(case, label, model, saved)
        absent = sorted(name for name in names if name not in case.pool)
        failures += [f"{label}: the input {name} is not a pool column" for name in absent]
        outcomes = sorted(names & set(case.protocol["outcome_columns"]))
        failures += [f"{label}: the input {name} is an outcome" for name in outcomes]
        rows_of = case.rows(model["learn"], case.years) | case.rows(model["scored"], case.years)
        fit_rows = case.rows(model["scored"], case.protocol["years"]["fit"])
        yes = outcome(model["outcome"], case.pool)[fit_rows]
        for name in sorted(names - set(absent)):
            column = case.pool[name]
            if bad := int((~np.isfinite(column[rows_of])).sum()):
                text = f"{label}: {bad} rows have no finite value of {name}"
                permitted = case.task.get("missing_inputs") == "permitted"
                (notes if permitted else failures).append(text)
            finite = np.isfinite(column[fit_rows])
            found = scores.auc(column[fit_rows][finite], yes[finite])
            if found is not None and not limit[0] <= found <= limit[1]:
                notes.append(f"diagnostic: {label}: {name} alone has the AUC {found:.4f}")
    return result(failures, notes)


def _all_inputs(case: Case, label: str, model: dict, saved: dict | None) -> set[str]:
    """Return each input that a model of the task reads: in each fold, in each fitted baseline of
    its values and in the model file."""
    names = set(case.found["models"][label]["inputs"])
    fitted = [spec["fit"] for spec in model["values"].values() if "fit" in spec]
    for fits in case.found["fits"].values():
        names |= set(fits["models"].get(model["name"], {}).get("inputs", []))
        for name in fitted:
            names |= set(fits.get("baselines", {}).get(name, {}).get("inputs", []))
    for name in model.get("combine", [model["name"]]) if saved else []:
        names |= set(model_fits.saved_model(saved, name)[1] or [])
    return names


def separation(case: Case, test_run: bool) -> dict:
    """M3. The rows of each fit and of each value are the rows of the protocol. The rows of a test
    year need --test-run, and this version does not check their scores yet: a person must."""
    failures = _folds(case) + _model_fits(case)
    for label, model in case.task["models"].items():
        for value, spec in model["values"].items():
            failures += _population(case, (label, value), model, spec, test_run)
    notes = _exposure(case)
    years = {
        year
        for name, found in case.values.items()
        if name[0] == case.name
        for year in found["year"].tolist()
    }
    if test_run and (test := sorted(years & set(case.protocol["years"]["test"]))):
        notes.append(
            f"not checked: the rows of the test years {test} have no check in this version"
        )
    return result(failures, notes)


def _folds(case: Case) -> list[str]:
    failures = []
    for year in case.years:
        training, wanted = case.found["fits"][str(year)]["training"], case.training_years(year)
        mask = rows.of_years(case.pool, wanted)
        same = training["years"] == wanted and training["rows"] == int(mask.sum())
        if not same or training["sha256"] != rows.digest(case.keys(mask)):
            text = f"the fit that scores {year} read {training['rows']} rows of {training['years']}"
            failures.append(f"{text}; the protocol gives {int(mask.sum())} rows of {wanted}")
    return failures


def _model_fits(case: Case) -> list[str]:
    """Return a failure for each model fit that did not read the rows, the inputs and the
    outcomes of the protocol. The evidence has a digest of what each fit read. A model with one
    answer in its rows has no fit: it is a constant (`trees` None)."""
    failures, yes_of = [], {}
    for year in case.years:
        fits, training = case.found["fits"][str(year)], case.training_years(year)
        read = {one["sha256"] for one in fits["training"]["fits"]}
        for label, model in case.task["models"].items():
            mask = case.rows(model["learn"], training)
            yes = yes_of.setdefault(label, outcome(model["outcome"], case.pool))[mask]
            params = fits["models"][model["name"]]
            # The model reads its inputs as they are (trees read a missing value). A logistic
            # regression reads them with each missing value filled where the task permits it.
            fitted = "weights" in params or params.get("trees")
            wanted = [(params["inputs"], "weights" in params)] if fitted else []
            wanted += [
                (one.get("inputs") or params["inputs"], True)
                for one in model["values"].values()
                if one["source"] == "logistic"
            ]
            for names, filled in wanted:
                inputs = case.matrix(names, mask, mask if filled else None)
                if fit_digest(inputs, yes) not in read:
                    text = f"{label}, fit for {year}: no model fit read the rows, inputs"
                    failures.append(f"{text} {names} and outcomes of the protocol")
    return failures


def _population(case: Case, name: tuple, model: dict, spec: dict, test_run: bool) -> list[str]:
    found, where = case.values.get((case.name, *name)), ", ".join(name)
    if found is None:
        return [f"{where}: the evidence has no values"]
    failures = _years_and_roles(case, found, where, test_run)
    positional = spec["source"] == "positional"
    rules = spec["population"] if positional else model["scored"]
    expected = outcome(model["outcome"], case.pool)
    for year in case.years:
        mask, keep = case.rows(rules, [year]), found["year"] == year
        one = {field: column[keep] for field, column in found.items()}
        check = _in_sequence if positional else _by_key
        failures += check(case, mask, one, expected, f"{where}, {year}")
    return failures


def _in_sequence(case: Case, mask: np.ndarray, one: dict, expected: np.ndarray, where: str) -> list:
    """Values with a place: the same number of rows, and the outcomes of the pool in sequence."""
    if len(one["outcome"]) == int(mask.sum()) and np.array_equal(one["outcome"], expected[mask]):
        return []
    return [f"{where}: the values with a place are not the rows of the protocol"]


def _by_key(case: Case, mask: np.ndarray, one: dict, expected: np.ndarray, where: str) -> list:
    """Values with a key: each expected key one time, and the outcome of the pool row."""
    got = one["keys"].tolist()
    failures, at = _keys(case.keys(mask), got, where), case.at
    pairs = zip(got, one["outcome"], strict=True)
    wrong = sum(key in at and expected[at[key]] != value for key, value in pairs)
    return failures + ([f"{where}: {wrong} outcomes are not those of the pool"] if wrong else [])


def _keys(wanted: list, got: list, where: str) -> list[str]:
    count, wanted_set = Counter(got), set(wanted)
    kinds = {
        "two times or more": [key for key, n in count.items() if n > 1],
        "absent": sorted(wanted_set - set(count)),
        "not expected": sorted(set(count) - wanted_set),
    }
    return [
        f"{where}: {len(found)} rows {kind}, as {found[:EXAMPLES]}"
        for kind, found in kinds.items()
        if found
    ]


def _years_and_roles(case: Case, found: dict, where: str, test_run: bool) -> list[str]:
    failures, roles = [], case.protocol["roles"]
    other = sorted(set(found["year"].tolist()) - set(case.years))
    test = [year for year in other if year in case.protocol["years"]["test"]]
    if test and not test_run:
        failures.append(f"{where}: rows of the test years {test}: give --test-run")
    if unknown := [year for year in other if year not in test]:
        failures.append(f"{where}: rows of years that the protocol does not have: {unknown}")
    fit = np.isin(found["year"], case.protocol["years"]["fit"])
    wanted = np.where(fit, roles["fit"], roles["comparison"])
    if bad := int((found["role"] != wanted).sum()):
        failures.append(f"{where}: {bad} rows have a role that is not that of their year")
    return failures


def _exposure(case: Case) -> list[str]:
    """Return the facts of the rows near a different year: an alert in two years, and the rows of
    a scored year near the rows of the next fit year, in time and in place. They are facts."""
    exposure, fit, pool = case.protocol["exposure"], case.protocol["years"]["fit"], case.pool
    if "days" not in exposure or any(name not in pool for name in ("at", "lat", "lon")):
        return ["exposure: the protocol or the pool gives no time and place of a row"]
    notes = []
    for year in fit[:-1]:
        limit = datetime(year + 1, 1, 1, tzinfo=UTC).timestamp()
        before = (pool["year"] == year) & (pool["at"] >= limit - exposure["days"] * DAY_S)
        after = (pool["year"] == year + 1) & (pool["at"] < limit + exposure["days"] * DAY_S)
        near = _near(pool, np.flatnonzero(before), np.flatnonzero(after), exposure["km"])
        alerts = [set(pool["alert"][pool["year"] == one]) for one in (year, year + 1)]
        text = f"exposure {year}/{year + 1}: {near} rows near the other year"
        limits = f"({exposure['days']} days, {exposure['km']} km)"
        notes.append(f"{text} {limits}; {len(alerts[0] & alerts[1])} alerts in both")
    return notes


def _near(pool: dict, one: np.ndarray, two: np.ndarray, km: float) -> int:
    if not len(one) or not len(two):
        return 0
    lat = np.radians(pool["lat"][one])[:, None]
    north = (pool["lat"][one][:, None] - pool["lat"][two][None, :]) * KM_PER_DEGREE
    east = (pool["lon"][one][:, None] - pool["lon"][two][None, :]) * KM_PER_DEGREE * np.cos(lat)
    close = np.hypot(north, east) <= km
    return int(close.any(axis=1).sum() + close.any(axis=0).sum())
