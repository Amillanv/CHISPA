"""The areas of a run of `chispa model-check` beside the tasks: the result tables and the claims.

The result tables of findings 1 to 3 (`model_results.py`) need a copy of the store (`--store`). The
claims (M9, `model_claims.py`) need an approved register and the folder of the documents. The
second values of a claim come from this run: the second scores of each task and the second rows of
the result tables. `docs/method.md` 11.47 gives the rules.
"""

import argparse

from chispa.trust import model_answers, model_claims, model_results
from chispa.trust.model_case import not_checked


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


def claims_area(chosen: argparse.Namespace, report: dict, protocol: dict) -> dict:
    """Return the outcome of each claim of the register (M9), or {} with no register."""
    if chosen.claims is None:
        return {}
    claims = model_claims.read_register(chosen.claims, chosen.claims_sha256)
    second = second_cells(report, protocol)
    return model_claims.check(claims, chosen.documents, chosen.results, second)


def second_cells(report: dict, protocol: dict) -> dict:
    """Return each second value of this run by (table, key, column): the second scores of each
    task, and the second rows of the result tables."""
    found, last = {}, protocol["years"]["fit"][-1]
    for task in report["tasks"].values():
        for row in (one for one in task["scores"] if "part" in one):  # The table `scores` only.
            table = f"{row['year'] if row['year'].isdigit() else last}/scores.csv"
            key = tuple(
                sorted((name, str(row[name])) for name in ("part", "model", "year", "value"))
            )
            found |= {(table, key, column): value for column, value in row.items()}
    for year, area in report["results"].items():
        for table, rows in area.get("rows", {}).items():
            names = protocol["results"]["tables"][table]["key"]
            for row in rows:
                key = tuple(sorted((name, str(row[name])) for name in names))
                found |= {
                    (f"{year}/{table}.csv", key, column): value for column, value in row.items()
                }
    return found


def answers_area(protocol: dict, chosen: argparse.Namespace, report: dict) -> dict:
    """Return the counts of the saved live answers (T7), or {} with no folder of answers."""
    if chosen.answers is None or "answers" not in protocol:
        return {}
    of_now = {name: (task["artifact"] or {}).get("mark") for name, task in report["tasks"].items()}
    pool = chosen.store.parent / "pool" if chosen.store else chosen.pool
    return {"all": model_answers.check(chosen.answers, of_now, pool, protocol["answers"])}
