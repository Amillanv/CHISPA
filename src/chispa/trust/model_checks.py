"""The checks M1 to M3 of a task: the provenance, the inputs and the outcome, and the separation.

M1 compares each file with its approved SHA-256: the pool with the data baseline, the model file
with the approved model (or, for a candidate, with the file that its evidence names). M2 does a
check of the inputs that a model reads. M3 gets the expected rows of each fit and each value from
the pool and the approved protocol, and it compares them with the rows that the evidence names:
a row that is absent, two times there or not expected is a failure. `docs/method.md` 11.47 gives
the rules.
"""

import hashlib
import json
import pickle
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cached_property

import numpy as np

from chispa.trust import model_rows as rows
from chispa.trust.independent import scores
from chispa.trust.model_protocol import FAIL, NOT_CHECKED, PASS, outcome, selected
from chispa.trust.raw_manifest import read_bytes

DAY_S, KM_PER_DEGREE = 86_400, 111.32
EXAMPLES = 3  # The report gives the first examples of each kind of difference.


@dataclass
class Case:
    """What each check of one task reads."""

    protocol: dict
    pool: dict[str, np.ndarray]
    values: dict[tuple, dict]
    name: str
    found: dict  # The evidence of the task.

    @property
    def task(self) -> dict:
        return self.protocol["tasks"][self.name]

    @property
    def years(self) -> list[int]:
        return [*self.protocol["years"]["fit"], *self.protocol["years"]["comparison"]]

    def training_years(self, year: int) -> list[int]:
        """Return the years of the fit that scores a year: the other fit years, or each one."""
        fit = self.protocol["years"]["fit"]
        return [one for one in fit if one != year] if year in fit else list(fit)

    def rows(self, rules: list[dict], years: list[int]) -> np.ndarray:
        """Return True for each pool row of some years that a rule of rows selects."""
        return selected(rules, self.pool) & rows.of_years(self.pool, years)

    @cached_property
    def at(self) -> dict:
        """Return the position of each key in the pool."""
        return rows.index(self.pool)

    def matrix(self, names: list[str], mask: np.ndarray) -> np.ndarray:
        """Return the inputs of some rows: one column for each name."""
        return np.column_stack([self.pool[name][mask] for name in names])

    def predicted(self, name: tuple, year: int, mask: np.ndarray) -> np.ndarray:
        """Return the values of the evidence for the rows of a mask, in pool sequence. A row
        with no value in the evidence gets NaN."""
        found = self.values.get((self.name, *name))
        if found is None:
            return np.full(int(mask.sum()), np.nan)
        keep = found["year"] == year
        fields = (found["year"][keep], found["alert"][keep], found["moment_h"][keep])
        found_keys = zip(*(one.tolist() for one in fields), strict=True)
        of_key = dict(zip(found_keys, found["prediction"][keep], strict=True))
        return np.array([of_key.get(key, np.nan) for key in rows.keys(self.pool, mask)])


def result(failures: list[str], notes: list[str] = (), agreement: str | None = None) -> dict:
    """Return the outcome of a check: PASS with no failure, else FAIL."""
    found = {"outcome": FAIL if failures else PASS, "failures": failures, "notes": list(notes)}
    return found | {"agreement": None if failures else agreement}


def not_checked(reason: str) -> dict:
    """Return the outcome of a check that could not run."""
    return {"outcome": NOT_CHECKED, "failures": [], "notes": [reason], "agreement": None}


def provenance(case: Case, files: dict, approved: dict | None, candidate: bool) -> tuple:
    """M1. Return the outcome and the model file as data (None if it was not opened). `files` has
    the pool digests, those that the evidence used, the data baseline (or None) and the folder
    of the model files."""
    failures, notes = _data(files), []
    if files["data"] is None:
        notes.append("not checked: no data baseline (give --data and --data-sha256)")
    path = files["models"] / case.task["artifact"]
    try:
        data = read_bytes(path)
    except OSError:
        return result(failures + [f"the model file {path} is absent"]), None
    found = hashlib.sha256(data).hexdigest()
    recorded = (case.found.get("artifact") or {}).get("sha256")
    if found != recorded:
        failures.append(f"the model file has the SHA-256 {found}; the evidence names {recorded}")
    if not candidate:
        wanted = ((approved or {}).get("tasks", {}).get(case.name) or {}).get("artifact", {})
        if not wanted:
            return not_checked("no approved model: give --approved, or --candidate"), None
        if found != wanted.get("sha256"):
            failures.append(f"the model file is not the approved file {wanted.get('sha256')}")
    if failures:
        return result(failures), None
    saved = pickle.loads(data) if path.suffix == ".pkl" else json.loads(data)
    question = case.found["question"]
    mark = hashlib.sha256(json.dumps(question, sort_keys=True).encode()).hexdigest()[:12]
    if not saved.get("mark") == case.found.get("mark") == mark:
        failures.append(f"the marks of the question differ: file {saved.get('mark')}, {mark}")
    notes.append(_history(saved))
    if not failures and files["data"] is None:
        return not_checked(notes[0]) | {"notes": notes}, saved
    return result(failures, notes), saved


def _data(files: dict) -> list[str]:
    failures, used = [], files["used"]
    for name, digest in files["pool"].items():
        if used.get(name) != digest:
            failures.append(f"the evidence used a different {name}: {used.get(name)}")
    baseline = files["data"] or {"pool": files["pool"]}  # No baseline: M1 is not checked.
    for name, digest in files["pool"].items():
        if baseline.get("pool", {}).get(name) != digest:
            failures.append(f"{name} is not the file of the approved data baseline")
    return failures


def _history(saved: dict) -> str:
    """Return what the model file says of its own fit: its history, not that of this run. A
    text field other than the mark of the question is such a record."""
    records = {key: value for key, value in saved.items() if isinstance(value, str)}
    records.pop("mark", None)
    if records:
        return f"history: the model file records {records}"
    return "history: the model file has its question and its mark only, and no record of its fit"


def inputs(case: Case) -> dict:
    """M2. Each input of each model is a pool column, not an outcome, and a finite number. The
    AUC of one input alone is a diagnostic only: it is not proof of a leak, or of no leak."""
    failures, notes, limit = [], [], case.protocol["diagnostic"]["single_input_auc"]
    for label, model in case.task["models"].items():
        names = case.found["models"][label]["inputs"]
        absent = [name for name in names if name not in case.pool]
        failures += [f"{label}: the input {name} is not a pool column" for name in absent]
        outcomes = sorted(set(names) & set(case.protocol["outcome_columns"]))
        failures += [f"{label}: the input {name} is an outcome" for name in outcomes]
        rows_of = case.rows(model["learn"], case.years) | case.rows(model["scored"], case.years)
        fit_rows = case.rows(model["scored"], case.protocol["years"]["fit"])
        yes = outcome(model["outcome"], case.pool)[fit_rows]
        for name in sorted(set(names) - set(absent)):
            column = case.pool[name]
            if bad := int((~np.isfinite(column[rows_of])).sum()):
                failures.append(f"{label}: {bad} rows have no finite value of {name}")
            finite = np.isfinite(column[fit_rows])
            found = scores.auc(column[fit_rows][finite], yes[finite])
            if found is not None and not limit[0] <= found <= limit[1]:
                notes.append(f"diagnostic: {label}: {name} alone has the AUC {found:.4f}")
    return result(failures, notes)


def separation(case: Case, test_run: bool) -> dict:
    """M3. The rows of each fit and of each value are the rows of the protocol. The rows of a test
    year need --test-run, and this version does not check their scores yet: a person must."""
    failures = _folds(case)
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
        if not same or training["sha256"] != rows.digest(rows.keys(case.pool, mask)):
            text = f"the fit that scores {year} read {training['rows']} rows of {training['years']}"
            failures.append(f"{text}; the protocol gives {int(mask.sum())} rows of {wanted}")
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
    fields = (one["year"].tolist(), one["alert"].tolist(), one["moment_h"].tolist())
    got = list(zip(*fields, strict=True))
    failures, at = _keys(rows.keys(case.pool, mask), got, where), case.at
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
