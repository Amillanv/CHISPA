"""The evidence of a run of the models, as the check reads it, and the items of the contract.

`chispa scores --evidence DIR` writes two files (`evaluation/evidence.py`): `evidence.json` with
the provenance of the run, the registered models and, for each task, its question, its model file
and the parameters and training rows of each fit; and `predictions.csv` with each value of each
model for each scored row. The check does not take a row, an outcome or a population from these
files as true: it compares them with the pool and the approved protocol (`docs/method.md` 11.47).

The contract is the list of items that each task must give. An item that is absent gives the
outcome NOT CHECKED for the checks that read it. It is never a pass.
"""

import csv
import hashlib
import io
import json
from pathlib import Path

import numpy as np

from chispa.trust.model_check.model_protocol import ProtocolError
from chispa.trust.raw_manifest import read_bytes

KIND = "chispa model evidence"
# The columns of the predictions: these four, the key columns of the evidence, and the last three.
HEAD, TAIL = ["task", "model", "value", "role"], ["position", "prediction", "outcome"]
# The items of the contract of a task (`docs/method.md` 11.47), with the field that holds each.
CONTRACT = {
    "identity and model file": "artifact",
    "inputs and outcome": "question",
    "populations and fits": "fits",
    "models": "models",
}


def read_evidence(folder: Path) -> tuple[dict, dict[tuple, dict], dict[str, str]]:
    """Return the head of the evidence, the values of each (task, model, value), and the SHA-256
    of the two files."""
    try:
        head_bytes = read_bytes(folder / "evidence.json")
        rows_bytes = read_bytes(folder / "predictions.csv")
        head = json.loads(head_bytes)
    except (OSError, ValueError) as error:
        raise ProtocolError(f"The evidence in {folder} cannot be read: {error}") from None
    if not isinstance(head, dict) or head.get("kind") != KIND or head.get("version") != 1:
        raise ProtocolError(f"{folder}/evidence.json is not evidence of the version 1.")
    for name in ("control", "provenance", "registered", "tasks"):
        if name not in head:
            raise ProtocolError(f"{folder}/evidence.json has no {name}.")
    identities = {
        "evidence.json": hashlib.sha256(head_bytes).hexdigest(),
        "predictions.csv": hashlib.sha256(rows_bytes).hexdigest(),
    }
    return head, values_of(rows_bytes, head.get("key", [])), identities


def values_of(data: bytes, key: list[str]) -> dict[tuple, dict]:
    """Return the rows of the predictions, grouped by (task, model, value), as arrays. The key
    columns must be those of the evidence head, with the year first."""
    rows = list(csv.reader(io.StringIO(data.decode())))
    if not rows or rows[0] != [*HEAD, *key, *TAIL] or key[:1] != ["year"]:
        raise ProtocolError(f"The predictions must have the columns {[*HEAD, *key, *TAIL]}.")
    groups: dict[tuple, list[list[str]]] = {}
    for row in rows[1:]:
        groups.setdefault(tuple(row[:3]), []).append(row[3:])
    return {name: _arrays(found, len(key)) for name, found in groups.items()}


def _arrays(rows: list[list[str]], width: int) -> dict[str, np.ndarray]:
    """Return the arrays of one group. `keys` has the key of each row as a tuple of texts (a row
    with a place only has empty texts after the year); an absent place is -1."""
    columns = list(zip(*rows, strict=True))
    keys = np.empty(len(rows), dtype=object)
    keys[:] = list(zip(*columns[1 : 1 + width], strict=True))
    return {
        "role": np.array(columns[0]),
        "year": np.array([int(one) for one in columns[1]]),
        "keys": keys,
        "position": np.array([int(one) if one else -1 for one in columns[1 + width]]),
        "prediction": np.array(columns[2 + width], dtype=float),
        "outcome": np.array(columns[3 + width], dtype=float),
    }


def missing(task: dict | None, protocol_task: dict, years: list[int]) -> list[str]:
    """Return each item of the contract that the evidence of a task does not have."""
    if task is None:
        return ["the evidence has no record of the task"]
    found = [item for item, field in CONTRACT.items() if not task.get(field)]
    for year in years:
        fit = task.get("fits", {}).get(str(year))
        if fit is None:
            found.append(f"the fit that scores {year}")
        elif "fits" not in fit.get("training", {}):
            found.append(f"the record of each model fit of the fold of {year}")
    for label in protocol_task["models"]:
        if label not in task.get("models", {}):
            found.append(f"the model {label}")
    return found


def rows_of(values: dict, name: tuple, year: int | None = None) -> dict[str, np.ndarray] | None:
    """Return the values of one (task, model, value), of one year if a year is given. None: the
    evidence has no such value."""
    found = values.get(name)
    if found is None or year is None:
        return found
    keep = found["year"] == year
    return {field: column[keep] for field, column in found.items()}
