"""The evidence of the growth forecast, in the form that `chispa model-check` reads.

`chispa forecast --evidence DIR` writes it into a new folder (`docs/method.md` 11.47). The unit of
the forecast is a front at its look, not a row of the pool: each question and window has its own
rows (`forecast_run.year_cases`). This module writes them as a pool of fronts, one CSV file for each
year in DIR/fronts, with the key year, question (its place in `forecast_part.QUESTIONS`), hours and
row (the place of the row in its case), and the columns small, y, persistence, wind and the inputs.
Then it fits each fold as `chispa forecast` does (`forecast_run.training` and `_models`), records
what each model fit read (`evidence.watched`), and writes the values of the trees, the regression,
the persistence and the wind for each row. It changes no table and no model file.

`--control SEED` gives the answers of each case a seeded random sequence first (by year, question
and hours): a negative control. The pool of fronts keeps the real answers: the check makes the same
random sequence again from the seed.
"""

import csv
import hashlib
import json
import pickle
from pathlib import Path

import numpy as np

from chispa import config
from chispa.evaluation import evidence, scores
from chispa.evaluation.forecast import forecast, forecast_run
from chispa.grid import pantanal_grid
from chispa.parts import fit as models
from chispa.parts import forecast as forecast_part
from chispa.sources import border

KEY = ("year", "question", "hours", "row")
COLUMNS = ("task", "model", "value", "role", *KEY, "position", "prediction", "outcome")
SIZES = {False: "3 or more", True: "1 or 2"}  # The sizes of a front in the table `forecast`.


def run(folder: Path, control: int | None) -> str:
    """Write the evidence of the growth forecast into a new folder, and return one line."""
    folder.mkdir(parents=True)
    rings = border.read_rings(config.RAW_DIR / "border" / "pantanal.geojson")
    in_biome = border.rasterize(rings, pantanal_grid())
    years = (*config.FRONT_YEARS, *config.FRONT_TEST_YEARS)
    found = {
        year: forecast.year_rows(year, config.STORE_PATH, config.RAW_DIR, in_biome)
        for year in years
    }
    del in_biome
    cases = forecast_run.year_cases(found)
    pool = write_pool(folder / "fronts", cases)
    if control is not None:
        cases = controlled(cases, control)
    fits = {}
    with (folder / "predictions.csv").open("w", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(COLUMNS)
        for year in years:
            training = tuple(one for one in config.FRONT_YEARS if one != year)
            fits[str(year)] = fold(cases, year, training, writer)
    head = {"kind": evidence.KIND, "version": 1, "control": control, "key": list(KEY)}
    head |= {"registered": [forecast_part.NAME], "provenance": provenance(pool)}
    task = {"kind": "trees", "question": forecast_part.question(), "fits": fits}
    task |= {"mark": models.mark(forecast_part.question()), "artifact": artifact()}
    task["models"] = model_names(cases[years[0]])
    text = json.dumps(head | {"tasks": {forecast_part.NAME: task}}, indent=1, sort_keys=True)
    (folder / "evidence.json").write_text(text + "\n")
    return f"The evidence of the growth forecast is in {folder}."


def cases_of(of_year: dict) -> list[tuple[str, int]]:
    """Return the (question, hours) of the cases of a year, in the sequence of the key."""
    code = {name: at for at, name in enumerate(forecast_part.QUESTIONS)}
    return sorted(of_year, key=lambda key: (code[key[0]], key[1]))


def write_pool(folder: Path, cases: dict) -> dict[str, str]:
    """Write the rows of each case of each year as a pool file, and return the SHA-256 of each."""
    folder.mkdir()
    names = sorted(
        {name for of_year in cases.values() for case in of_year.values() for name in case["names"]}
    )
    head = [*KEY, "small", "y", "persistence", "wind", *names]
    found = {}
    for year, of_year in sorted(cases.items()):
        path = folder / f"{year}.csv"
        with path.open("w", newline="") as file:
            writer = csv.writer(file, lineterminator="\n")
            writer.writerow(head)
            for question, hours in cases_of(of_year):
                writer.writerows(
                    _rows_of(year, (question, hours), of_year[(question, hours)], names)
                )
        found[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return found


def _rows_of(year: int, key: tuple[str, int], case: dict, names: list[str]) -> list[list[str]]:
    code = forecast_part.QUESTIONS.index(key[0])
    column = {name: at for at, name in enumerate(case["names"])}
    rows = []
    for at in range(len(case["y"])):
        row = [str(year), str(code), str(key[1]), str(at), str(int(case["small"][at]))]
        row += [
            _text(case[name][at]) if name in case else "" for name in ("y", "persistence", "wind")
        ]
        row += [_text(case["x"][at, column[name]]) if name in column else "" for name in names]
        rows.append(row)
    return rows


def _text(value: float) -> str:
    return "" if np.isnan(value) else repr(float(value))


def controlled(cases: dict, seed: int) -> dict:
    """Return the cases with the answers of each case in a seeded random sequence: in the sequence
    of the key (year, question, hours), row i of a case gets the answer of row order[i]."""
    generator, found = np.random.default_rng(seed), {}
    for year, of_year in sorted(cases.items()):
        found[year] = dict(of_year)
        for key in cases_of(of_year):
            order = generator.permutation(len(of_year[key]["y"]))
            found[year][key] = of_year[key] | {"y": of_year[key]["y"][order]}
    return found


def fold(cases: dict, year: int, training: tuple[int, ...], writer: csv.writer) -> dict:
    """Fit each question and window for one year from its training years, as `chispa forecast`
    does, write the values of each row, and return the evidence of the fold."""
    training = training if year in config.FRONT_YEARS else tuple(config.FRONT_YEARS)
    role = scores.CROSS if year in config.FRONT_YEARS else scores.COMPARISON
    found, calls = {"models": {}, "baselines": {}}, []
    for question, hours in cases_of(cases[year]):
        train, held = (
            forecast_run.training(cases, training, (question, hours)),
            cases[year][(question, hours)],
        )
        made = []
        with evidence.watched(calls, made):
            chances, trees = forecast_run._models(train, held)
        name = f"{question}_{hours}"
        found["models"][name] = {
            "inputs": list(held["names"]),
            "base_rate": float(train["y"].mean()),
        }
        found["models"][name]["trees"] = {"leaves": trees.max_leaf_nodes, "trees": trees.max_iter}
        regression = next(one for kind, one in made if kind == "logistic")
        found["baselines"][f"regression_{name}"] = {
            field: regression[field] for field in evidence.PARAMETERS
        }
        values = {"model": chances["trees"], "regression": chances["regression"]}
        values |= {base: held[base] for base in ("persistence", "wind") if base in held}
        code = forecast_part.QUESTIONS.index(question)
        for small, size in SIZES.items():
            part = np.flatnonzero(held["small"] == small)
            label = f"{question}, {hours} hours, {size}"
            for value, numbers in values.items():
                for at in part:
                    head = ["forecast", label, value, role, year, code, hours, at, ""]
                    writer.writerow([*head, repr(float(numbers[at])), int(held["y"][at])])
    return found | {"training": training_rows(cases, training) | {"fits": calls}}


def training_rows(cases: dict, training: tuple[int, ...]) -> dict:
    """Return the rows of the training years of a fold: their years, their number and the
    SHA-256 of their keys, one line of the key values with commas each, in key sequence."""
    keys = []
    for year in training:
        for question, hours in cases_of(cases[year]):
            code = forecast_part.QUESTIONS.index(question)
            keys += [
                (year, code, hours, at) for at in range(len(cases[year][(question, hours)]["y"]))
            ]
    lines = "".join(",".join(map(str, key)) + "\n" for key in sorted(keys))
    digest = hashlib.sha256(lines.encode()).hexdigest()
    return {"years": list(training), "rows": len(keys), "sha256": digest}


def model_names(of_year: dict) -> dict:
    """Return each model of the forecast: its label, its name and its inputs."""
    found = {}
    for question, hours in cases_of(of_year):
        for size in SIZES.values():
            label = f"{question}, {hours} hours, {size}"
            found[label] = {
                "name": f"{question}_{hours}",
                "inputs": list(of_year[(question, hours)]["names"]),
            }
    return found


def artifact() -> dict | None:
    """Return the saved trees of the live forecast: the file, its SHA-256 and its marks."""
    path = models.path_of(forecast_part.NAME, binary=True)
    if not path.exists():
        return None
    data = path.read_bytes()
    saved = pickle.loads(data)
    return {
        "file": path.name,
        "sha256": hashlib.sha256(data).hexdigest(),
        "mark": saved.get("mark"),
        "answers": None,
    }


def provenance(pool: dict[str, str]) -> dict:
    """Return what made this evidence: the code, the configuration, the libraries and the pool."""
    found = evidence.provenance([])
    return found | {"pool": pool}
