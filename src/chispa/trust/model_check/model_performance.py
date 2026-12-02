"""The comparison of the AUC of each model value with the approved performance baseline.

It is a separate part of the report of `chispa model-check`: a fact for the owner, not an outcome
of a check (`docs/method.md` 11.47). It reads the long rows of the table `scores` by their key, and
the AUC columns of a wide table (`model_wide.py`) by their year, model and column.
"""

from chispa.trust.model_check import model_scores


def performance(tasks: dict, approved: dict | None) -> list[dict]:
    """Return each AUC that differs from the approved performance, and each approved AUC with no
    value now ("now": None): a fact for the owner, not an outcome of a check."""
    if approved is None:
        return []
    found = []
    for name, task in tasks.items():
        before = dict(_aucs(approved.get("tasks", {}).get(name, {}).get("scores", [])))
        now = dict(_aucs(task["scores"]))
        for key in [*now, *(key for key in before if key not in now)]:
            if key in before and before[key] != now.get(key):
                row = {"task": name, "row": list(key), "approved": before[key], "now": now.get(key)}
                found.append(row)
    return found


def _aucs(rows: list[dict]) -> list[tuple]:
    """Return (key, AUC) for each AUC of some rows: a row of the table `scores` by its key, and
    each AUC column of a row of a wide table (`model_wide.py`) by its year, model and column."""
    found = []
    for row in rows:
        if "part" in row:
            found.append((tuple(row[name] for name in model_scores.TABLE_KEY), row["auc"]))
        elif "year" in row and "model" in row:
            found += [
                ((row["year"], row["model"], column), value)
                for column, value in row.items()
                if column.startswith("auc_")
            ]
    return found
