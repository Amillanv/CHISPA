"""The stage of the models of `chispa verify`: the runs of the model check of each unit.

A unit is one model protocol of the release: the parts of the pool, and the growth forecast. Each
unit has two runs of `model_check`: its evidence, and its negative control. The evidence exists
only for the check: a writer of the command line makes each folder that the work folder does not
have, thus this module writes no file and imports no evaluation. The run of the evidence of the
pool also has the result tables, the severity, the recount, the claims and the live answers. With
one chosen model, a run has only the checks M1 to M8 of that model.
"""

import json
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

from chispa import config
from chispa.trust import reference
from chispa.trust.model_check import model_commands
from chispa.trust.raw_manifest import read_bytes

RUNS = ("evidence", "control")
# The options of `model_check` that only the run of the evidence of the pool has.
ONLY_POOL = ("store", "claims", "claims_sha256", "documents", "answers", "severity", "recount")


def names() -> list[str]:
    """Return the name of each run of the stage, in the sequence of the report."""
    return [f"models {unit} {run}" for unit in reference.UNITS for run in RUNS]


def needs(of_release: Path, unit: str) -> dict[str, Path]:
    """Return the approved files that the runs of one unit read. Only the pool has claims."""
    files = reference.unit_files(of_release, unit)
    return files if unit == "pool" else {k: v for k, v in files.items() if k != "claims"}


def prepare(files: dict[str, Path], unit: str, work: Path, writers: dict[str, Callable]) -> None:
    """Make each evidence folder of one unit that the work folder does not have."""
    protocol = json.loads(read_bytes(files["protocol"]))
    for run in RUNS:
        folder = work / f"{unit}-{run}"
        if not folder.exists():
            writers[unit](folder, protocol["control"]["seed"] if run == "control" else None)
    for year in protocol.get("severity", {}).get("years", []):
        if not (work / "severity" / f"{year}.csv").exists():
            writers["severity"](year, work / "severity")


def options(files: dict[str, Path], unit: str, run: str, work: Path) -> SimpleNamespace:
    """Return the options of `model_check` for one run of one unit, from the release, the work
    folder and the folders of the copy. The control reads the approved report of the control."""
    approved = files["report" if run == "evidence" else "control"]
    chosen = {"evidence": work / f"{unit}-{run}", "approved": approved}
    chosen |= {name: files[name] for name in ("protocol", "data", "findings")}
    chosen |= {"pool": config.POOL_DIR, "models": config.MODELS_DIR, "results": config.RESULTS_DIR}
    chosen |= {"candidate": None, "candidate_sha256": None, "test_run": None, "only": None}
    chosen |= dict.fromkeys(ONLY_POOL)
    if unit == "forecast":  # The forecast has its own pool: the fronts, beside its evidence.
        chosen["pool"] = work / "forecast-evidence" / "fronts"
    elif run == "evidence":
        chosen |= {"store": config.STORE_PATH, "claims": files["claims"], "documents": Path(".")}
        chosen |= {"answers": config.ANSWERS_DIR, "recount": config.RESULTS_DIR}
        chosen["severity"] = work / "severity"
    for name in ("protocol", "data", "approved", "findings", "claims"):
        path = chosen.get(name)
        chosen[f"{name}_sha256"] = None if path is None else reference.sha256(path)
    return SimpleNamespace(**chosen)


def run_unit(files: dict[str, Path], unit: str, work: Path, only: str | None) -> dict[str, dict]:
    """Return the report of `model_check` for each run of one unit, by the name of the run.

    `only` is one chosen model: then a run has the checks of that model and no other area.
    """
    found = {}
    for run in RUNS:
        chosen = options(files, unit, run, work)
        if only is not None:
            vars(chosen).update(dict.fromkeys(ONLY_POOL), only=only)
        found[f"models {unit} {run}"] = model_commands.check(chosen)
    return found


def has_model(files: dict[str, Path], name: str) -> bool:
    """Say if the protocol of one unit has a model with this name."""
    return name in json.loads(read_bytes(files["protocol"]))["tasks"]
