"""The stage of the models of `chispa verify`: the runs of the model check of each unit.

A unit is one model protocol of the release: the parts of the pool, and the growth forecast. Each
unit has two runs of `model_check`: its evidence, and its negative control. Each run has its own
approved files and its own evidence: a run that cannot start does not stop a different run. The
evidence exists only for the check. This module names the evidence that a run reads, and the
command line makes what is absent: thus this layer writes no file and imports no evaluation. The
run of the evidence of the pool also has the result tables, the severity, the recount, the claims
and the live answers. With one chosen model, a run has only the checks M1 to M8 of that model.
"""

import json
from pathlib import Path
from types import SimpleNamespace

from chispa import config
from chispa.trust import reference
from chispa.trust.model_check import model_commands
from chispa.trust.model_check.model_protocol import ProtocolError
from chispa.trust.raw_manifest import ManifestError, read_bytes

RUNS = ("evidence", "control")
# The options of `model_check` that only the run of the evidence of the pool has.
ONLY_POOL = ("store", "claims", "claims_sha256", "documents", "answers", "severity", "recount")
# One item of evidence: the name of its writer of the command line, the arguments of the writer,
# and the folder or the file that the writer makes.
Evidence = tuple[str, tuple, Path]


def names() -> list[str]:
    """Return the name of each run of the stage, in the sequence of the report."""
    return [f"models {unit} {run}" for unit in reference.UNITS for run in RUNS]


def needs(of_release: Path, unit: str, run: str, model: str | None) -> dict[str, Path]:
    """Return the approved files that one run of one unit reads, by their role. `model` is one
    chosen model, or None: only the full run of the evidence of the pool reads the claims."""
    files = reference.unit_files(of_release, unit)
    roles = ["protocol", "data", "findings", "report" if run == "evidence" else "control"]
    roles += ["claims"] if (unit, run, model) == ("pool", "evidence", None) else []
    return {role: files[role] for role in roles}


def protocol_of(files: dict[str, Path]) -> dict:
    """Return the protocol of one unit, with the three fields that this stage reads: the tasks,
    the seed of the control and the years of the severity. Raise `ProtocolError` if the file is
    not JSON or a field is not valid. `model_check` does the check of the full form."""
    path = files["protocol"]
    try:
        found = json.loads(read_bytes(path))
        years = found.get("severity", {}).get("years", [])
        fields = (found["tasks"], found["control"]["seed"], years)
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise ProtocolError(f"The protocol {path} is not valid: {error!r}") from None
    valid = isinstance(fields[0], dict) and type(fields[1]) is int and isinstance(years, list)
    if not valid or not all(type(year) is int for year in years):
        raise ProtocolError(f"The protocol {path} has no valid tasks, control seed or years.")
    return found


def tasks(files: dict[str, Path]) -> list[str]:
    """Return the name of each model of the protocol of one unit."""
    return sorted(protocol_of(files)["tasks"])


def evidence(files: dict[str, Path], unit: str, run: str, chosen: SimpleNamespace) -> list:
    """Return each item of evidence that one run reads. The forecast has its own pool, the
    fronts, in its evidence folder: its control reads that folder also. The full run of the
    evidence of the pool reads the rows of the severity of each year of the protocol."""
    protocol, work = protocol_of(files), chosen.work
    found: list[Evidence] = []
    if run == "evidence" or unit == "forecast":
        found.append((unit, (work / f"{unit}-evidence", None), work / f"{unit}-evidence"))
    if run == "control":
        seed = protocol["control"]["seed"]
        found.append((unit, (work / f"{unit}-control", seed), work / f"{unit}-control"))
    if (unit, run, chosen.model) == ("pool", "evidence", None):
        for year in protocol.get("severity", {}).get("years", []):
            rows = work / "severity" / f"{year}.csv"
            found.append(("severity", (year, work / "severity"), rows))
    return found


def options(
    files: dict[str, Path], unit: str, run: str, chosen: SimpleNamespace
) -> SimpleNamespace:
    """Return the options of `model_check` for one run of one unit, from the release, the work
    folder and the folders of the copy. The control reads the approved report of the control."""
    work = chosen.work
    found = {"evidence": work / f"{unit}-{run}", "only": chosen.model}
    found["approved"] = files["report" if run == "evidence" else "control"]
    found |= {name: files[name] for name in ("protocol", "data", "findings")}
    found |= {"pool": config.POOL_DIR, "models": config.MODELS_DIR, "results": config.RESULTS_DIR}
    found |= {"candidate": None, "candidate_sha256": None, "test_run": None}
    found |= dict.fromkeys(ONLY_POOL)
    if unit == "forecast":
        found["pool"] = work / "forecast-evidence" / "fronts"
    elif run == "evidence" and chosen.model is None:
        found |= {"store": config.STORE_PATH, "claims": files["claims"], "documents": Path(".")}
        found |= {"answers": config.ANSWERS_DIR, "recount": config.RESULTS_DIR}
        found["severity"] = work / "severity"
    for name in ("protocol", "data", "approved", "findings", "claims"):
        path = found.get(name)
        found[f"{name}_sha256"] = None if path is None else reference.sha256(path)
    return SimpleNamespace(**found)


def run_one(files: dict[str, Path], unit: str, run: str, chosen: SimpleNamespace) -> dict:
    """Return the report of `model_check` for one run of one unit. `chosen` has the work folder,
    one chosen model or None, and the error of each writer that failed, by its path. Raise
    `ManifestError` if an item of the evidence of the run is absent."""
    for _, _, path in evidence(files, unit, run, chosen):
        if not path.exists():
            cause = getattr(chosen, "failed", {}).get(str(path))
            raise ManifestError(f"the evidence {path} is absent" + (f": {cause}" if cause else ""))
    return model_commands.check(options(files, unit, run, chosen))
