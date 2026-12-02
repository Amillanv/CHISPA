"""The evidence of the parts of an alert: the files that `chispa model-check` reads.

`chispa scores --evidence DIR` writes the evidence into a new folder (`docs/method.md` 11.47). For
each part of `parts.PARTS`, it fits each fold of the cross-validation as `chispa scores` does
(`scores.fitted_of_years`). It records the pool rows that each fit read, the parameters of each
fit, the value of each model and baseline for each scored row, and the outcome of the row. It
changes no table and no model file.

The evidence is not its own proof. `trust/` gets the expected rows and outcomes from the pool
and an approved protocol, and it calculates the values again from the fitted parameters.

`--control SEED` makes a negative control: the outcomes of the pool first get a random sequence
in each year and moment. A significant signal of a model is then a finding to examine, not proof
of a leak.
"""

import argparse
import csv
import hashlib
import json
import pickle
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import scipy
import sklearn

import chispa
from chispa import config, parts
from chispa.config_hash import config_hash
from chispa.evaluation import scores
from chispa.inputs import pool
from chispa.parts import fit as models

KIND = "chispa model evidence"
KEY = ("year", "alert", "moment_h")  # The key of a pool row.
COLUMNS = ("task", "model", "value", "role", *KEY, "position", "prediction", "outcome")
# The columns that come from a map or from later detections. A control moves them together.
CONTROL = ("known", *pool.OUTCOMES)
PARAMETERS = ("inputs", "mean", "spread", "start", "weights", "base_rate")


def add_options(command: argparse.ArgumentParser) -> None:
    """Add the options of the evidence to the command `scores`."""
    command.add_argument("--evidence", type=Path, help="Write the evidence of each part here.")
    control = "With --evidence: give the outcomes a random sequence first (a negative control)."
    command.add_argument("--control", type=int, metavar="SEED", help=control)


def run(folder: Path, control: int | None) -> str:
    """Write the evidence of each part into a new folder, and return one line."""
    folder.mkdir(parents=True)  # A new folder only: the evidence of a run never changes.
    rows_of = scores.read_pool(config.POOL_DIR)
    if control is not None:
        rows_of = controlled(rows_of, control)
    tasks = {}
    with (folder / "predictions.csv").open("w", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(COLUMNS)
        for part in parts.PARTS:
            tasks[part.NAME] = task(part, rows_of, writer)
    head = {"kind": KIND, "version": 1, "control": control, "key": list(KEY)}
    head |= {"registered": list(parts.names()), "provenance": provenance(sorted(rows_of))}
    text = json.dumps(head | {"tasks": tasks}, indent=1, sort_keys=True)
    (folder / "evidence.json").write_text(text + "\n")
    return f"The evidence of {len(tasks)} parts is in {folder}."


def controlled(rows_of: dict[int, list[dict]], seed: int) -> dict[int, list[dict]]:
    """Return the rows with the columns of `CONTROL` in a seeded random sequence: in each year
    (ascending) and each moment (ascending as text), row i gets the values of row order[i]."""
    generator, found = np.random.default_rng(seed), {}
    for year in sorted(rows_of):
        rows, old = [dict(row) for row in rows_of[year]], rows_of[year]
        for moment in sorted({row["moment_h"] for row in old}):
            at = [i for i, row in enumerate(old) if row["moment_h"] == moment]
            order = generator.permutation(len(at))
            for i, j in zip(at, order, strict=True):
                rows[i].update({name: old[at[j]][name] for name in CONTROL})
        found[year] = rows
    return found


def task(part: object, rows_of: dict[int, list[dict]], writer: csv.writer) -> dict:
    """Write the values of each model of one part, and return the evidence of the part."""
    proxy, read = recorded(part)
    fitted = scores.fitted_of_years(proxy, rows_of)
    found = {"kind": "trees" if getattr(part, "TREES", False) else "logistic"}
    found |= {"question": part.question(), "mark": models.mark(part.question())}
    found |= {"artifact": artifact(part), "models": {}}
    found["fits"] = {
        str(year): {"training": read[id(one)]} | fit_of(one) for year, one in fitted.items()
    }
    for key in part.keys():
        name, label = part.name_of(key), part.label(key)
        inputs = fitted[min(fitted)]["models"][name]["inputs"]
        found["models"][label] = {"name": name, "inputs": list(inputs)}
        found["models"][label]["values"] = write_model(part, rows_of, fitted, key, writer)
    return found


def recorded(part: object) -> tuple[SimpleNamespace, dict[int, dict]]:
    """Return the part with a fit that records the key of each row that it reads, and what each
    model fit of it read, by the id of the fitted part. The scores use the fit of the part."""
    read = {}

    def fit(rows: list[dict]) -> dict:
        calls = []
        with watched(calls):
            fitted = part.fit(rows)
        read[id(fitted)] = training(rows) | {"fits": calls}
        return fitted

    names = {name: getattr(part, name) for name in dir(part) if not name.startswith("__")}
    return SimpleNamespace(**(names | {"fit": fit})), read


@contextmanager
def watched(calls: list[dict], made: list | None = None) -> Iterator[None]:
    """Record what each model fit reads: the inputs and the outcomes of each call of
    `fit.logistic` and `fit.trees`, and in `made` what each call returns. A part calls them
    through the module `fit`, thus the record needs no change of a part (the parts are what the
    check tests). The two functions of the module are put back after the one fit: it is the one
    change of module state in a run."""
    first = {"logistic": models.logistic, "trees": models.trees}

    def wrap(kind: str, function: Callable) -> Callable:
        def call(inputs: np.ndarray, yes: np.ndarray, *more: object) -> object:
            calls.append(fit_digest(kind, inputs, yes))
            found = function(inputs, yes, *more)
            if made is not None:
                made.append((kind, found))
            return found

        return call

    for kind, function in first.items():
        setattr(models, kind, wrap(kind, function))
    try:
        yield
    finally:
        for kind, function in first.items():
            setattr(models, kind, function)


def fit_digest(kind: str, inputs: np.ndarray, yes: np.ndarray) -> dict:
    """Return what one model fit read: the kind, the rows, the inputs, and the SHA-256 of the
    shape (as text), the bytes of the inputs and the bytes of the outcomes, as float64."""
    table, outcome = np.ascontiguousarray(inputs, float), np.ascontiguousarray(yes, float)
    digest = hashlib.sha256(f"{table.shape}".encode() + table.tobytes() + outcome.tobytes())
    return {"kind": kind, "rows": len(outcome), "sha256": digest.hexdigest()}


def training(rows: list[dict]) -> dict:
    """Return the training rows of a fit: their years, their number and the SHA-256 of their
    keys, one line `year,alert,moment_h` each, in the sequence of the keys."""
    keys = sorted((row["year"], row["alert"], row["moment_h"]) for row in rows)
    digest = hashlib.sha256("".join(f"{y},{a},{m}\n" for y, a, m in keys).encode())
    return {
        "years": sorted({key[0] for key in keys}),
        "rows": len(keys),
        "sha256": digest.hexdigest(),
    }


def fit_of(fitted: dict) -> dict:
    """Return the parameters of each model of a fitted part: those of a logistic regression, or
    the settings of the trees. A model of a baseline (a different logistic regression) also."""
    found = {}
    for name, model in fitted["models"].items():
        if "weights" in model:
            found[name] = {field: model[field] for field in PARAMETERS}
            continue
        trees = model["trees"]
        settings = None if trees is None else {"leaves": trees.max_leaf_nodes}
        settings = settings and settings | {"trees": trees.max_iter}
        found[name] = {"inputs": model["inputs"], "base_rate": model["base_rate"]}
        found[name]["trees"] = settings
    other = {
        key: {field: value[field] for field in PARAMETERS}
        for key, value in fitted.items()
        if isinstance(value, dict) and "weights" in value
    }
    return {"models": found, "baselines": other}


def write_model(part: object, rows_of: dict, fitted: dict, key: object, writer: csv.writer) -> list:
    """Write each value of one model for each scored row, and return the names of the values."""
    label, facts = part.label(key), scores.facts_of(part, rows_of, fitted, key)
    for year, one in facts.items():
        role = scores.CROSS if year in config.POOL_FIT_YEARS else scores.COMPARISON
        head, keys = (part.NAME, label), [tuple(row[name] for name in KEY) for row in one["rows"]]
        write(writer, (*head, scores.MODEL, role), keys, one["value"], one["yes"])
        for name, field in part.baselines(key).items():
            value = scores.baseline_values(field, one["fitted"], one["rows"])
            write(writer, (*head, name, role), keys, value, one["yes"])
    live = part.live_values(rows_of, fitted, key) if hasattr(part, "live_values") else {}
    for name, of_year in live.items():
        for year, (chance, kept) in of_year.items():
            role = scores.CROSS if year in config.POOL_FIT_YEARS else scores.COMPARISON
            keys = [(year, None, None)] * len(chance)  # These values have a place, not a key.
            write(writer, (part.NAME, label, name, role), keys, chance, kept)
    return [scores.MODEL, *part.baselines(key), *live]


def write(writer: csv.writer, head: tuple, keys: list, values: np.ndarray, yes: np.ndarray) -> None:
    """Write one CSV row for each value. A value keeps each of its decimals. A key with no
    alert is a value with a place only: the row has its place in the sequence."""
    for position, (key, value, outcome) in enumerate(zip(keys, values, yes, strict=True)):
        place = position if key[1] is None else ""
        key_text = ["" if one is None else one for one in key]
        writer.writerow([*head, *key_text, place, repr(float(value)), int(outcome)])


def artifact(part: object) -> dict | None:
    """Return the saved file of a part that the live answers use: its name, its SHA-256, and the
    mark and the kinds of the answers that it holds. None: the part has no saved file."""
    path = models.path_of(part.NAME, getattr(part, "TREES", False))
    if not path.exists():
        return None
    data = path.read_bytes()
    saved = pickle.loads(data) if path.suffix == ".pkl" else json.loads(data)
    found = {"file": path.name, "sha256": hashlib.sha256(data).hexdigest()}
    return found | {"mark": saved.get("mark"), "answers": saved.get("answers")}


def provenance(years: list[int]) -> dict:
    """Return what made this evidence: the code, the configuration, the libraries and the pool.
    It is the provenance of this run. It says nothing of how an older model file was made."""
    pool_files = {f"{year}.csv": _sha256(config.POOL_DIR / f"{year}.csv") for year in years}
    versions = {
        "python": sys.version.split()[0],
        "numpy": np.__version__,
        "scipy": scipy.__version__,
    }
    return {
        "code_sha256": code_sha256(),
        "commit": commit(),
        "config_hash": config_hash(),
        "libraries": versions | {"sklearn": sklearn.__version__},
        "pool": pool_files,
    }


def code_sha256() -> str:
    """Return the SHA-256 of the code of the package: one line with the path and the SHA-256 of
    each Python file, in the sequence of the paths."""
    root = Path(chispa.__file__).parent
    found = hashlib.sha256()
    for path in sorted(root.rglob("*.py")):
        found.update(f"{path.relative_to(root).as_posix()} {_sha256(path)}\n".encode())
    return found.hexdigest()


def commit() -> str | None:
    """Return the commit of the working tree, or None with no git folder (a copy from
    `git archive`): the record of such a run gives the commit."""
    folder = Path(chispa.__file__).parents[2] / ".git"
    head = folder / "HEAD"
    if not head.is_file():
        return None
    text = head.read_text().strip()
    if not text.startswith("ref: "):
        return text
    ref = text.removeprefix("ref: ")
    if (folder / ref).is_file():
        return (folder / ref).read_text().strip()
    packed = folder / "packed-refs"
    lines = packed.read_text().splitlines() if packed.is_file() else []
    return next((line.split()[0] for line in lines if line.endswith(f" {ref}")), None)


def _sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()
