"""The areas of a run of `chispa model-check` beside the tasks: the result tables, the severity,
the recount, the inputs in time, the pool outcomes, the claims and the live answers.

The result tables of findings 1 to 3 (`model_results.py`) need a copy of the store (`--store`). The
severity (T4, `model_severity.py`) needs the rows of `chispa severity --evidence` (`--severity`).
The inputs in time (T2, `model_inputs.py`) and the pool outcomes (T1, `model_outcomes.py`) need
the copy of the store and the pool.
The recount of the checks with images (T6, `model_recount.py`) needs the results folder of their
saved rows (`--recount`).
The claims (M9, `model_claims.py`) need an approved register and the folder of the documents. The
second values of a claim come from this run: the second scores of each task and the second rows of
the result tables and of the severity. `docs/method.md` 11.47 gives the rules.
"""

import argparse

from chispa.trust.model_check import (
    model_answers,
    model_claims,
    model_inputs,
    model_outcomes,
    model_recount,
    model_results,
    model_severity,
)
from chispa.trust.model_check.model_case import not_checked


def results_area(protocol: dict, chosen: argparse.Namespace) -> dict:
    """Return the outcome of the result tables of each year of the section `results` of the
    protocol. With no copy of the store, the area is NOT CHECKED."""
    spec = protocol.get("results")
    if spec is None:
        return {}
    if chosen.store is None:
        return {"all": not_checked("not checked: the result tables need --store")}
    found = {}
    for year in spec["years"]:
        second = model_results.year_tables(chosen.store, year, spec["rules"])
        found[str(year)] = model_results.compare(second, chosen.results / str(year), spec)
        found[str(year)]["rows"] = second
    return found


def severity_area(protocol: dict, chosen: argparse.Namespace, data: dict | None) -> dict:
    """Return the outcome of each year of the section `severity` of the protocol. With no rows of
    the severity, the area is NOT CHECKED."""
    spec = protocol.get("severity")
    if spec is None:
        return {}
    if chosen.severity is None:
        return {"all": not_checked("not checked: the severity needs --severity")}
    return model_severity.check(chosen.severity, chosen.results, spec, data)


def recount_area(protocol: dict, chosen: argparse.Namespace) -> dict:
    """Return the outcome of each year of the section `recount` of the protocol (T6). With no
    folder of the saved rows, the area is NOT CHECKED."""
    if "recount" not in protocol:
        return {}
    if chosen.recount is None:
        return {"all": not_checked("not checked: the recount needs --recount")}
    return model_recount.check(chosen.recount, protocol["recount"])


def inputs_area(protocol: dict, chosen: argparse.Namespace) -> dict:
    """Return the outcome of each year of the section `inputs` of the protocol (T2). With no copy
    of the store, the area is NOT CHECKED."""
    if "inputs" not in protocol:
        return {}
    if chosen.store is None:
        return {"all": not_checked("not checked: the inputs in time need --store")}
    return model_inputs.check(chosen.store, chosen.pool, protocol["inputs"])


def outcomes_area(protocol: dict, chosen: argparse.Namespace) -> dict:
    """Return the outcome of each year of the section `outcomes` of the protocol (T1). With no
    copy of the store, the area is NOT CHECKED."""
    if "outcomes" not in protocol:
        return {}
    if chosen.store is None:
        return {"all": not_checked("not checked: the pool outcomes need --store")}
    return model_outcomes.check(chosen.store, chosen.pool, protocol)


def claims_area(chosen: argparse.Namespace, report: dict, protocol: dict) -> dict:
    """Return the outcome of each claim of the register (M9), or {} with no register."""
    if chosen.claims is None:
        return {}
    claims = model_claims.read_register(chosen.claims, chosen.claims_sha256)
    second = second_cells(report, protocol)
    return model_claims.check(claims, chosen.documents, chosen.results, second)


def second_cells(report: dict, protocol: dict) -> dict:
    """Return each second value of this run by (table, key, column): the second scores of each
    task, and the second rows of the result tables, of the severity and of the recount."""
    found, last = {}, protocol["years"]["fit"][-1]
    for task in report["tasks"].values():
        for row in (one for one in task["scores"] if "part" in one):  # The table `scores` only.
            table = f"{row['year'] if row['year'].isdigit() else last}/scores.csv"
            key = tuple(
                sorted((name, str(row[name])) for name in ("part", "model", "year", "value"))
            )
            found |= {(table, key, column): value for column, value in row.items()}
    for name in ("results", "severity", "recount"):
        for year, area in report[name].items():
            for table, rows in area.get("rows", {}).items():
                found |= _cells(f"{year}/{table}.csv", rows, protocol[name]["tables"][table]["key"])
    return found


def _cells(table: str, rows: list[dict], names: list[str]) -> dict:
    """Return each cell of the second rows of one table by (table, key, column)."""
    found = {}
    for row in rows:
        key = tuple(sorted((name, str(row[name])) for name in names))
        found |= {(table, key, column): value for column, value in row.items()}
    return found


def answers_area(protocol: dict, chosen: argparse.Namespace, report: dict) -> dict:
    """Return the counts of the saved live answers (T7), or {} with no folder of answers."""
    if chosen.answers is None or "answers" not in protocol:
        return {}
    of_now = {name: (task["artifact"] or {}).get("mark") for name, task in report["tasks"].items()}
    pool = chosen.store.parent / "pool" if chosen.store else chosen.pool
    return {"all": model_answers.check(chosen.answers, of_now, pool, protocol["answers"])}
