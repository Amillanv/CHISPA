"""The check M1 of a task: the provenance of the pool and of the model file.

M1 compares each pool file with the approved data baseline, and the model file with the approved
file or, for a candidate, with the file that its evidence names. A pickle file can run code when it
is opened: the check opens it only with an SHA-256 that a person approved. M1 also gives the history
that the model file records. The evidence gives the provenance of its own run only, not the history
of an older model file (`docs/method.md` 11.47).
"""

import hashlib
import json
import pickle
from pathlib import Path

from chispa.trust.model_check.model_case import Case, not_checked, result
from chispa.trust.raw_manifest import read_bytes


def provenance(case: Case, files: dict, approved: dict | None, candidate: bool) -> tuple:
    """M1. Return the outcome and the model file as data (None if it was not opened). `files` has
    the pool digests, those that the evidence used, the data baseline (or None), the folder of
    the model files, and the SHA-256 of a candidate file that a person gives (or None)."""
    failures, notes = _data(files), []
    if files["data"] is None:
        notes.append("not checked: no data baseline (give --data and --data-sha256)")
    path = files["models"] / case.task["artifact"]
    try:
        data = read_bytes(path)
    except OSError:
        return result(failures + [f"the model file {path} is absent"], notes), None
    found = hashlib.sha256(data).hexdigest()
    recorded = (case.found.get("artifact") or {}).get("sha256")
    if found != recorded:
        failures.append(f"the model file has the SHA-256 {found}; the evidence names {recorded}")
    wanted = files["person"] if candidate else _approved_file(approved, case.name)
    if not candidate and wanted is None:
        notes.append("not checked: no approved model (give --approved, or --candidate)")
    elif not candidate and found != wanted:
        failures.append(f"the model file is not the approved file {wanted}")
    saved = None if failures else _opened(path, data, found == wanted, notes)
    if saved is not None:
        failures += _marks(case, saved)
        notes.append(_history(saved))
    if not failures and any(text.startswith("not checked") for text in notes):
        return not_checked(notes[0]) | {"notes": notes}, saved
    return result(failures, notes), saved


def _approved_file(approved: dict | None, name: str) -> str | None:
    found = ((approved or {}).get("tasks", {}).get(name) or {}).get("artifact") or {}
    return found.get("sha256")


def _opened(path: Path, data: bytes, approved: bool, notes: list[str]) -> dict | None:
    """Return the model file as data. A JSON file is data only. A pickle file can run code when
    it is opened: the check opens it only if a person approved its SHA-256 (the approved model,
    or `--candidate-sha256`)."""
    if path.suffix != ".pkl":
        return json.loads(data)
    if approved:
        return pickle.loads(data)
    notes.append("not checked: a pickle file is opened only with an SHA-256 that a person gives")
    return None


def _marks(case: Case, saved: dict) -> list[str]:
    question = case.found["question"]
    mark = hashlib.sha256(json.dumps(question, sort_keys=True).encode()).hexdigest()[:12]
    if saved.get("mark") == case.found.get("mark") == mark:
        return []
    return [f"the marks of the question differ: file {saved.get('mark')}, {mark}"]


def _data(files: dict) -> list[str]:
    failures, used = [], files["used"]
    for name, digest in files["pool"].items():
        if used.get(name) != digest:
            failures.append(f"the evidence used a different {name}: {used.get(name)}")
    baseline = files["data"] or {"pool": files["pool"]}  # No baseline: M1 is not checked.
    for name, digest in files["pool"].items():
        if baseline.get("pool", {}).get(name) != digest:
            failures.append(f"{name} is not the file of the approved data baseline")
    return failures


def _history(saved: dict) -> str:
    """Return what the model file says of its own fit: its history, not that of this run. A
    text field other than the mark of the question is such a record."""
    records = {key: value for key, value in saved.items() if isinstance(value, str)}
    records.pop("mark", None)
    if records:
        return f"history: the model file records {records}"
    return "history: the model file has its question and its mark only, and no record of its fit"
