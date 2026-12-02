"""The approved protocol of the check of the models, and the approved files that a check reads.

A protocol is a JSON file that the owner approves before a run (`docs/method.md` 11.47). It comes
from the question of each task, not from a model: a candidate model gets the protocol of its task.
For each model of a task it gives the rows that the model learns from, the rows that it scores,
the outcome, the values of the table of scores and the rule of the kind of an answer. It also
gives the years, the decimals, the tolerances, the controls and the checks that do not apply.

A rule of rows is a list of conditions on one pool column each, and each must be true:
`{"column": c, "equals": x}`, `"at_least"`, `"at_most"`, `"below"` (strictly less), or
`{"column": c, "present": true}` (a row with a value) and `{"column": c, "present": false}` (a row
with no value).
An outcome is one such condition: 1 if it is true. This module reads files only. A file that is
absent, that is not the approved file, or that is not valid stops the check.
"""

import hashlib
import json
import math
from pathlib import Path

import numpy as np

from chispa.trust.raw_manifest import read_bytes

PASS, FAIL = "PASS", "FAIL"
NOT_CHECKED, NOT_APPLICABLE = "NOT CHECKED", "NOT APPLICABLE"
EXACT, NUMERICAL = "EXACT", "NUMERICAL"  # Two values agree: equal, or in a frozen tolerance.
CHECKS = ("M1", "M2", "M3", "M4", "M5", "M6", "M7", "M8")
KINDS = {
    "protocol": "chispa evaluation protocol",
    "data": "chispa data baseline",
    "approved": "chispa model-check report",
    "claims": "chispa claim register",
    "findings": "chispa findings register",
}
OPERATORS = ("equals", "at_least", "at_most", "below", "present")
SOURCES = ("model", "column", "logistic", "positional")  # Where the values of a row come from.
LEVELLED = ("model", "positional")  # The values that are probabilities: they get a level.
TOP = ("key", "years", "roles", "decimals", "percentage", "tolerances", "penalty")
TOP += ("outcome_columns", "control", "exposure", "diagnostic", "second_fit", "tasks")


class ProtocolError(ValueError):
    """An approved file is absent, changed or not valid: the check cannot use it."""


def read_fixed(path: Path, sha256: str, kind: str) -> dict:
    """Return an approved JSON file of one kind. Its SHA-256 must be the approved SHA-256: the
    digest is of the bytes that this function parses."""
    try:
        data = read_bytes(path)
        body = json.loads(data)
    except (OSError, ValueError) as error:
        raise ProtocolError(f"The file {path} cannot be read: {error}") from None
    found = hashlib.sha256(data).hexdigest()
    if found != sha256:
        raise ProtocolError(f"{path} has the SHA-256 {found}, not the approved {sha256}.")
    if not isinstance(body, dict) or body.get("kind") != KINDS[kind]:
        raise ProtocolError(f"{path} is not a file of the kind '{KINDS[kind]}'.")
    return body | {"path": str(path), "sha256": found}


def read_protocol(path: Path, sha256: str) -> dict:
    """Return the approved protocol after a check of its form."""
    found = read_fixed(path, sha256, "protocol")
    _need(found.get("version") == 1, "The protocol must have the version 1.")
    _need(all(name in found for name in TOP), f"The protocol must have each of {TOP}.")
    _need(set(found["years"]) == {"fit", "comparison", "test"}, "years: fit, comparison, test.")
    _need(len(found["years"]["fit"]) >= 2, "The protocol needs two or more fit years.")
    every = [year for group in found["years"].values() for year in group]
    _need(len(every) == len(set(every)), "A year is in one group of years one time only.")
    fit = found["second_fit"]
    _need(isinstance(fit.get("steps"), int) and fit.get("stop", 0) > 0, "second_fit: steps, stop.")
    _need(
        set(found["roles"]) == {"fit", "comparison", "together"},
        "roles: fit, comparison, together.",
    )
    _need(set(found["percentage"].get("texts", {})) == {"yes", "no"}, "percentage: give the texts.")
    readings = ("printed", "full")
    _need(
        found["percentage"].get("together_from") in readings, f"together_from: one of {readings}."
    )
    for name in ("parameter", "probability", "printed"):
        _need(name in found["tolerances"], f"tolerances: give {name}.")
    for name in ("seed", "null_seed", "permutations", "alpha", "columns"):
        _need(name in found["control"], f"control: give {name}.")
    for name, task in found["tasks"].items():
        _task(name, task)
    if "results" in found:
        _results(found["results"])
    if "severity" in found:
        _severity(found["severity"])
    if "recount" in found:
        _recount(found["recount"])
    if "inputs" in found:
        _inputs(found["inputs"])
    if "outcomes" in found:
        _outcomes(found)
    if "answers" in found:
        spec = found["answers"]
        _need("seen_until" in spec and "late_s" in spec, "answers: give seen_until and late_s.")
    return found


def _results(spec: dict) -> None:
    """The section of the result tables: the years, the rules of the match and the columns."""
    _need(bool(spec.get("years")), "results: give the years.")
    rules = ("margin_m", "day_margin", "months_before", "min_fire_ha", "size_classes_ha")
    _need(all(name in spec.get("rules", {}) for name in rules), f"results: give the rules {rules}.")
    for name, table in spec.get("tables", {}).items():
        _need(
            bool(table.get("key")) and bool(table.get("columns")), f"results: {name} needs a key."
        )


def _severity(spec: dict) -> None:
    """The section of the severity (T4): the rules of the points, the classes and the tables."""
    names = ("years", "development_year", "parts", "steps", "measured", "cover", "land", "classes")
    names += ("measures", "outcome", "after", "percentiles", "decimals", "tolerance", "tables")
    _need(all(name in spec for name in names), f"severity: give each of {names}.")
    _need(spec["development_year"] in spec["years"], "severity: the development year is a year.")
    _need(
        set(spec["parts"]) == {*spec["steps"], "cover", "land"},
        "severity: the parts are the steps, cover and land.",
    )
    for part, rule in spec["steps"].items():
        _need({"fact", "steps", "points"} <= set(rule), f"severity: {part} needs its steps.")
        _need(rule["steps"] == sorted(rule["steps"]), f"severity: the steps of {part} go up.")
    _need(
        all("input" in spec["steps"][part] for part in spec["measured"]),
        "severity: a measured part needs its input.",
    )
    land = ("facts", "inside", "near", "near_km")
    _need(all(name in spec["land"] for name in land), f"severity: the land needs {land}.")
    for name in ("severity", "severity_rank", "severity_inputs"):
        _need(name in spec["tables"], f"severity: give the table {name}.")


def _recount(spec: dict) -> None:
    """The section of the recount (T6): the rules, and the years and columns of each table."""
    names = ("years", "development_year", "rules", "tables", "not_checked")
    _need(all(name in spec for name in names), f"recount: give each of {names}.")
    rules = ("min_clear", "dnbr_step", "min_ha", "dnbr_steps", "ha_steps", "parts", "labels")
    rules += ("answers", "seen", "curve_days", "curve_min_ha", "others", "pixel_min_ha")
    rules += ("advance_factor", "advance_deg")
    _need(all(name in spec["rules"] for name in rules), f"recount: the rules need {rules}.")
    for name, table in spec["tables"].items():
        ok = {"years", "key", "columns"} <= set(table) and set(table["years"]) <= set(spec["years"])
        _need(ok, f"recount: {name} needs its years in the years, a key and columns.")


def _inputs(spec: dict) -> None:
    """The section of the inputs in time (T2): the sample and the rules of each kind of input."""
    names = ("years", "seed", "rows", "targeted", "tolerance", "day_start_s", "event", "near")
    names += ("cover", "burned", "weather", "static")
    _need(all(name in spec for name in names), f"inputs: give each of {names}.")
    _need(spec["rows"] > 0 and spec["tolerance"] >= 0, "inputs: give rows and a tolerance.")


def _outcomes(found: dict) -> None:
    """The section of the pool outcomes (T1): the years, the sources and the groups. It uses the
    match rules of the section `results`."""
    spec = found["outcomes"]
    _need("results" in found, "outcomes: give the section results: the outcomes use its rules.")
    names = ("years", "viirs", "front_source", "front_hours", "longest_hours", "zone_cells")
    names += ("groups", "tolerance", "not_checked")
    _need(all(name in spec for name in names), f"outcomes: give each of {names}.")
    tolerance = spec["tolerance"]
    _need(0 <= tolerance < math.inf, "outcomes: give a finite tolerance of 0 or more.")
    _need(0 < spec["front_hours"] < math.inf, "outcomes: give front hours above 0.")
    _need(0 < spec["longest_hours"] < math.inf, "outcomes: give longest hours above 0.")
    cells = spec["zone_cells"]
    _need(
        type(cells) is int and cells >= 0, "outcomes: give zone cells as a whole number, 0 or more."
    )
    kinds = [kind for group in spec["groups"].values() for kind in group]
    _need(all(len(kind) == 3 for kind in kinds), "outcomes: a kind is a file, a key and a least.")


def _task(name: str, task: dict) -> None:
    _need(task.get("kind") in ("logistic", "trees"), f"{name}: the kind is logistic or trees.")
    _need(isinstance(task.get("artifact"), str), f"{name}: give the file name of the model.")
    for check in task.get("not_applicable", {}):
        _need(check in CHECKS, f"{name}: {check} is not a check.")
    _need(bool(task.get("models")), f"{name}: give one or more models.")
    for label, model in task["models"].items():
        where = f"{name}, {label}"
        _need(isinstance(model.get("name"), str), f"{where}: give the name of the model.")
        for rules in (model.get("learn"), model.get("scored"), *model.get("counts", {}).values()):
            _rules(rules, where)
        _rules([model.get("outcome")], where)
        _need("model" in model.get("values", {}), f"{where}: the values need 'model'.")
        for value in model["values"].values():
            _value(value, where)
        _kind(model.get("kind"), model["values"], where)


def _rules(rules: object, where: str) -> None:
    _need(isinstance(rules, list), f"{where}: a rule of rows is a list.")
    for one in rules:
        known = [name for name in OPERATORS if name in one]
        ok = isinstance(one, dict) and isinstance(one.get("column"), str) and len(known) == 1
        _need(ok and len(one) == 2, f"{where}: a condition has a column and one of {OPERATORS}.")


def _value(value: dict, where: str) -> None:
    source = value.get("source")
    _need(source in SOURCES, f"{where}: the source of a value is one of {SOURCES}.")
    if source == "column":
        _need(isinstance(value.get("column"), str), f"{where}: give the column of the value.")
        _need(value.get("sign") in (1, -1), f"{where}: the sign of a column is 1 or -1.")
    if source == "logistic":  # With no inputs, the baseline reads the inputs of its model.
        _need(isinstance(value.get("inputs", []), list), f"{where}: the inputs are a list.")
        _need(isinstance(value.get("fit"), str), f"{where}: give the name of its fit.")
    if source == "positional":
        _rules(value.get("population"), where)


def _kind(kind: dict | None, values: dict, where: str) -> None:
    if kind is None:
        return
    if kind.get("rule") == "level":
        _need(kind.get("value") in values, f"{where}: the kind reads a value of the model.")
        return
    _need(kind.get("rule") == "rank", f"{where}: the rule of the kind is level or rank.")
    _need(kind.get("baseline") in values, f"{where}: the rank rule reads a baseline.")
    for name in ("min_yes", "min_years"):
        _need(isinstance(kind.get(name), int), f"{where}: give {name} of the rank rule.")
    _need(set(kind.get("texts", {})) == {"yes", "few", "no"}, f"{where}: give the texts of a rank.")


def _need(condition: bool, message: str) -> None:
    if not condition:
        raise ProtocolError(f"The protocol is not valid. {message}")


def selected(rules: list[dict], pool: dict[str, np.ndarray]) -> np.ndarray:
    """Return True for each pool row that each condition of a rule of rows selects. A row with
    no value in a column fails each condition on that column, except `present: false`."""
    found = np.ones(len(pool["year"]), dtype=bool)
    for one in rules:
        if one["column"] not in pool:
            raise ProtocolError(f"The pool has no column {one['column']}.")
        column = pool[one["column"]]
        with np.errstate(invalid="ignore"):
            if "present" in one:
                found &= ~np.isnan(column) if one["present"] else np.isnan(column)
            elif "equals" in one:
                found &= column == one["equals"]
            elif "at_least" in one:
                found &= column >= one["at_least"]
            elif "below" in one:
                found &= column < one["below"]
            else:
                found &= column <= one["at_most"]
    return found


def outcome(rule: dict, pool: dict[str, np.ndarray]) -> np.ndarray:
    """Return the outcome of each pool row: 1.0 if the one condition of the rule is true."""
    return selected([rule], pool).astype(float)
