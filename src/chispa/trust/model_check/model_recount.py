"""The check T6: the tables of the checks with Sentinel-2 images or a person, counted again from
the rows that the code saved beside them (`docs/method.md` 11.47).

The section `recount` of the protocol gives the years, the rules (the thresholds of `config.py`
and the groups) and, for each table, its years, its key columns and its compared columns. This
module reads the saved rows of each table in results/<year>/, counts them again with
`model_recount_tables.py`, and compares each cell with the published table. A table that the
saved rows cannot give is NOT CHECKED, with the reason of the protocol. It reads files only.
"""

import csv
from pathlib import Path

from chispa.trust.model_check import model_recount_tables as count
from chispa.trust.model_check import model_results
from chispa.trust.model_check.model_case import not_checked, result
from chispa.trust.model_check.model_protocol import EXACT
from chispa.trust.raw_manifest import read_bytes


def check(results: Path, spec: dict) -> dict:
    """Return the outcome of each year of the section `recount`, and the tables it cannot do."""
    found = {}
    for year in spec["years"]:
        folder, every = results / str(year), year == spec["development_year"]
        names = [name for name, table in spec["tables"].items() if year in table["years"]]
        tables = {name: rows_of(name, folder, spec["rules"], every) for name in names}
        compared = model_results.compare(tables, folder, spec)
        found[str(year)] = result(compared["failures"], compared["notes"], EXACT)
        found[str(year)]["rows"] = tables
    reasons = [f"not checked: {name}: {why}" for name, why in spec["not_checked"].items()]
    return found | ({"all": not_checked(reasons[0]) | {"notes": reasons}} if reasons else {})


def rows_of(name: str, folder: Path, rules: dict, every: bool) -> list[dict]:
    """Return the second rows of one table of one year from its saved rows."""
    targets = read(folder / "burn_check" / "targets.csv")
    if name == "burn_check":
        return count.burn_rows(targets, read(folder / "burn_check" / "measures.csv"), rules, every)
    if name == "burn_rule":
        return count.rule_rows(targets, read(folder / "burn_check" / "measures.csv"), rules)
    if name == "image_check_2":
        look = folder / "image_check_2"
        return count.image_rows(read(look / "key.csv"), read(look / "answers.csv"), rules)
    if name == "advance_check":
        return count.advance_rows(read(folder / "advance_check" / "events.csv"), rules)
    if name == "burn_pixels":
        return count.pixel_rows(targets, read(folder / "burn_pixels" / "areas.csv"), rules)
    days = read(folder / "burn_curve" / "days.csv")
    if name == "burn_curve":
        return count.curve_rows(targets, days, rules)
    if name == "burn_curve_joined":
        return count.joined_rows(targets, read(folder / "burn_curve" / "joined.csv"), days, rules)
    if name == "burn_curve_check":
        measures = read(folder / "burn_candidates" / "measures.csv")
        return count.check_rows(targets, days, measures, rules)
    raise ValueError(f"The recount has no rule for the table {name}.")


def read(path: Path) -> list[dict]:
    """Return the rows of one saved CSV file."""
    return list(csv.DictReader(read_bytes(path).decode().splitlines()))
