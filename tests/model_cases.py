"""A small world for the tests of `chispa model-check`: a part, a pool, a protocol and the files.

The part `ember` is a logistic regression that a test makes: it is not in `parts.PARTS`. The pool
has four years of synthetic alerts with a seed: 2019 to 2021 are the fit years and 2022 is the
comparison year. The code of CHISPA then makes the tables `scores`, the model file and the
evidence, as for a real part. Each path is in the folder of the test (`conftest.py`).
"""

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from chispa import config, parts
from chispa.evaluation import evidence, scores
from chispa.inputs import pool
from chispa.parts import fit as models

FIT, COMPARISON, TEST = (2019, 2020, 2021), (2022,), (2023,)
LEARN = [{"column": "moment_h", "equals": 0}, {"column": "known", "equals": 0}]
ROLES = {"fit": scores.CROSS, "comparison": scores.COMPARISON, "together": scores.ALL}


def make_part(name: str = "ember", inputs: tuple = ("x1", "x2")) -> SimpleNamespace:
    """Return a part with one logistic regression: for an alert at 30 minutes that is not on a
    known fire, the chance of a new fire of 10 hectares or more."""

    def asked(rows: list[dict], key: str) -> list[dict]:
        return [row for row in rows if row["moment_h"] == key and not row["known"]]

    def outcomes(rows: list[dict], key: str) -> np.ndarray:
        return np.array([row["size_ha"] >= 10 for row in rows], dtype=float)

    def fit(rows: list[dict]) -> dict:
        own = asked(rows, "0")
        return {
            "models": {"0": models.logistic(models.table(own, inputs), outcomes(own, "0"), inputs)}
        }

    def values(fitted: dict, rows: list[dict], key: str) -> np.ndarray:
        model = fitted["models"]["0"]
        return models.probability(model, models.table(rows, tuple(model["inputs"])))

    def question() -> dict:
        return {
            "part": name,
            "inputs": list(inputs),
            "outcome": "a new fire of 10 hectares or more",
        }

    return SimpleNamespace(
        NAME=name,
        keys=lambda: ("0",),
        name_of=lambda key: key,
        label=lambda key: "30 minutes",
        asked=asked,
        outcomes=outcomes,
        baselines=lambda key: {"number of detections": "detections_log"},
        fit=fit,
        values=values,
        question=question,
    )


def pool_rows(year: int, seed: int) -> list[dict]:
    """Return the rows of one synthetic year: 150 alerts at 0 and at 24 hours."""
    random = np.random.default_rng(seed)
    start, rows = datetime(year, 1, 1, tzinfo=UTC).timestamp(), []
    for number in range(150):
        x1, x2 = random.normal(size=2)
        fire = random.random() < 1 / (1 + np.exp(-(1.5 * x1 - 1.0)))
        place = {"lat": -18 + random.random(), "lon": -57 + random.random()}
        for moment in ("0", "24"):
            row = {"year": year, "alert": year * 10_000 + number, "moment_h": moment}
            row |= {"at": start + number * 86_400 * 2 + (1800 if moment == "0" else 86_400)}
            row |= place | {"known": random.random() < 0.1, "matched": bool(fire)}
            row |= {"size_ha": 50.0 if fire else 0.0, "front_24h": None}
            row |= {f"hours_{group}": None for group in config.REACH_GROUPS}
            row |= {"detections_log": x1 + random.normal(), "x1": x1, "x2": x2}
            rows.append(row)
    return rows


def write_json(path: Path, body: dict) -> str:
    """Write a JSON file and return its SHA-256."""
    path.write_text(json.dumps(body, indent=1, sort_keys=True))
    return hashlib.sha256(path.read_bytes()).hexdigest()


def protocol(name: str = "ember") -> dict:
    """Return a protocol for the task of `make_part`: it gives no input of a model."""
    model = {"name": "0", "learn": LEARN, "scored": LEARN}
    model |= {"outcome": {"column": "size_ha", "at_least": 10}}
    model["values"] = {
        "model": {"source": "model"},
        "number of detections": {"source": "column", "column": "detections_log", "sign": 1},
    }
    model["kind"] = {"rule": "level", "value": "model"}
    texts = {"yes": "a percentage", "no": "a rank"}
    found = {"kind": "chispa evaluation protocol", "version": 1, "key": list(evidence.KEY)}
    found |= {"years": {"fit": list(FIT), "comparison": list(COMPARISON), "test": list(TEST)}}
    found |= {"roles": ROLES, "decimals": {"share": 4, "auc": 4, "expected": 1, "brier_skill": 4}}
    percentage = {"together": [0.8, 1.25], "year": [0.5, 2.0], "texts": texts}
    found |= {"percentage": percentage | {"together_from": "printed"}}
    found |= {"tolerances": {"parameter": 1e-9, "probability": 1e-4, "printed": {}}}
    found |= {"penalty": config.LOGISTIC_PENALTY, "outcome_columns": list(evidence.CONTROL)}
    control = {"seed": 7, "null_seed": 11, "permutations": 400, "alpha": 0.01}
    found |= {"control": control | {"columns": list(evidence.CONTROL)}}
    found |= {"exposure": {"days": 7, "km": 10}, "diagnostic": {"single_input_auc": [0.05, 0.95]}}
    found |= {"second_fit": {"steps": 100, "stop": 1e-12}}
    task = {"kind": "logistic", "artifact": f"{name}.json", "models": {"30 minutes": model}}
    return found | {"tasks": {name: task}}


def world(
    tmp_path: Path, monkeypatch, part: SimpleNamespace, control: int | None = None, body=None
) -> dict:
    """Make the pool, the tables `scores`, the model file and the evidence of a part with the
    code of CHISPA, and the approved files. Return the paths and the SHA-256 of each."""
    monkeypatch.setattr(parts, "PARTS", (part,))
    monkeypatch.setattr(parts, "names", lambda: (part.NAME,))
    monkeypatch.setattr(config, "POOL_FIT_YEARS", FIT)
    monkeypatch.setattr(config, "POOL_COMPARE_YEARS", COMPARISON)
    for at, year in enumerate((*FIT, *COMPARISON)):
        pool.write(pool_rows(year, at), config.POOL_DIR / f"{year}.csv")
    scores.run("scores")
    scores.run("fit")
    folder = tmp_path / ("control" if control is not None else "evidence")
    evidence.run(folder, control)
    files = {"evidence": folder, "pool": config.POOL_DIR, "models": config.MODELS_DIR}
    files |= {"results": config.RESULTS_DIR, "protocol": tmp_path / "protocol.json"}
    files["protocol_sha256"] = write_json(files["protocol"], body or protocol(part.NAME))
    digests = {
        f"{year}.csv": _sha256(config.POOL_DIR / f"{year}.csv") for year in (*FIT, *COMPARISON)
    }
    files["data"] = tmp_path / "data.json"
    files["data_sha256"] = write_json(
        files["data"], {"kind": "chispa data baseline", "pool": digests}
    )
    return files | register(tmp_path / "findings.json", [])


def register(path: Path, findings: list[dict]) -> dict:
    """Write an approved findings register and return its path and its SHA-256."""
    body = {"kind": "chispa findings register", "version": 1, "findings": findings}
    return {"findings": path, "findings_sha256": write_json(path, body)}


def approve(tmp_path: Path, files: dict, name: str = "ember") -> dict:
    """Return the files with an approved report that holds the model file of now."""
    artifact = {"sha256": _sha256(files["models"] / f"{name}.json")}
    body = {
        "kind": "chispa model-check report",
        "tasks": {name: {"artifact": artifact, "scores": []}},
    }
    files = files | {"approved": tmp_path / "approved.json"}
    return files | {"approved_sha256": write_json(files["approved"], body)}


def chosen(files: dict, **more: object) -> argparse.Namespace:
    """Return the arguments of the command for the files of a world."""
    found = {"approved": None, "approved_sha256": None, "candidate": None, "test_run": None}
    found["candidate_sha256"] = None
    found |= {"store": None, "claims": None, "claims_sha256": None, "documents": None}
    found |= {"findings": None, "findings_sha256": None}
    found["answers"] = found["severity"] = found["recount"] = None
    found |= {"json": True, "data": None, "data_sha256": None}
    names = ("evidence", "protocol", "protocol_sha256", "pool", "models", "results", "data")
    found |= {name: files[name] for name in names} | {"data_sha256": files["data_sha256"]}
    found |= {name: files[name] for name in ("approved", "approved_sha256") if name in files}
    found |= {name: files[name] for name in ("findings", "findings_sha256") if name in files}
    return argparse.Namespace(**(found | more))


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def memory_part() -> SimpleNamespace:
    """Return a part that gives the outcome of each training row that it saw, and one half for
    a row that it did not see. With no leak it has no signal on the rows that it scores."""
    part = make_part("memory", ("x1",))

    def fit(rows: list[dict]) -> dict:
        own = part.asked(rows, "0")
        seen = {_key_text(row): float(row["size_ha"] >= 10) for row in own}
        rate = float(np.mean(list(seen.values()))) if seen else 0.0
        return {"models": {"0": {"inputs": ["x1"], "base_rate": rate, "trees": None, "seen": seen}}}

    def values(fitted: dict, rows: list[dict], key: str) -> np.ndarray:
        seen = fitted["models"]["0"]["seen"]
        return np.array([seen.get(_key_text(row), 0.5) for row in rows])

    part.fit, part.values = fit, values
    return part


def memory_protocol() -> dict:
    """Return the protocol of the part `memory`: no second fit applies to it."""
    found = protocol("memory")
    task = found["tasks"]["memory"]
    task |= {"kind": "trees", "not_applicable": {"M7": "the model is not a logistic regression"}}
    return found


def leaky_folds(part: object, rows_of: dict) -> dict:
    """A defect for the tests: each fold fits on each fit year, also the year that it scores."""
    every = [row for year in config.POOL_FIT_YEARS for row in rows_of[year]]
    found = part.fit(every)
    return dict.fromkeys(rows_of, found)


def edit_csv(path: Path, change) -> None:
    """Change the rows of a CSV file with a function of the header and the rows."""
    lines = path.read_text().splitlines()
    header, rows = lines[0], [line.split(",") for line in lines[1:]]
    path.write_text("\n".join([header, *(",".join(row) for row in change(header, rows))]) + "\n")


def edit_json(path: Path, change) -> str:
    """Change a JSON file with a function, and return its new SHA-256."""
    body = json.loads(path.read_text())
    change(body)
    return write_json(path, body)


def _key_text(row: dict) -> str:
    return f"{row['year']}/{row['alert']}/{row['moment_h']}"
