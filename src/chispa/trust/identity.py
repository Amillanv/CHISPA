"""The identity of the copy: which of its files are the files that the release names.

A release names the source files of CHISPA at its approval (`source.json`: the SHA-256 of each
file of `src/chispa`). It also names the data files that the checks read: the pool files of each
data baseline, the model files, and the store of the data baseline. This module compares the
files of the copy with those names. A difference is a fact, not a finding, and it does not change
the exit code: a person changes the source on purpose, and new live data changes the store. But a
difference in a file of the verifier says that this run is not the check that the owner approved.
The report says so: only a run with the verifier of the release is authoritative.
"""

import hashlib
import json
from pathlib import Path

from chispa import config
from chispa.trust import reference
from chispa.trust.raw_manifest import read_bytes

PACKAGE = Path(__file__).resolve().parents[1]  # The folder `src/chispa` of the code that runs.
SOURCE = "source.json"
# The files of the verifier: the check layer, the two things that it imports, and the file of
# the commands, which selects the evidence of the models that the check layer reads.
VERIFIER = ("trust/", "sources/", "config.py", "cli.py")
SAME, DIFFERS, ABSENT, UNKNOWN = "same", "differs", "absent", "not named by the release"


def of_run(of_release: Path, stages: list[str], subject: Path | None) -> dict:
    """Return the identity of a run: the source files of the code that runs, the data files of
    the copy, and for a subject its own source files. The code of a subject does not run."""
    files = {"source": source(of_release), "data": data(of_release, stages)}
    return files | ({} if subject is None else {"subject": source(of_release, Path("src/chispa"))})


def source(of_release: Path, package: Path | None = None) -> dict:
    """Return the source files of this run against those that the release names: the counts,
    the names that differ, are absent or are new, and the files of the verifier among them.
    `package` is the folder `src/chispa` of a subject, in the place of the code that runs."""
    try:
        named = json.loads(read_bytes(of_release / SOURCE))
        files = dict(named["files"])
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"status": UNKNOWN, "reason": f"the release has no valid {SOURCE}: {error!r}"}
    here = listed(package)
    found = {
        DIFFERS: sorted(name for name in files if name in here and here[name] != files[name]),
        ABSENT: sorted(name for name in files if name not in here),
        "new": sorted(name for name in here if name not in files),
    }
    changed = [name for names in found.values() for name in names]
    found["verifier"] = sorted(name for name in changed if name.startswith(VERIFIER))
    found |= {"commit": named.get("commit"), "files": len(files)}
    return found | {SAME: len(files) - len(found[DIFFERS]) - len(found[ABSENT]), "status": "read"}


def listed(package: Path | None = None) -> dict[str, str]:
    """Return the SHA-256 of each source file of the code that runs, by its name in the package.
    The administrator writes this list into `source.json` of a new release. A hidden file is
    not a source file: a file manager writes one into a folder, as `.DS_Store`."""
    root = package or PACKAGE
    return {
        path.relative_to(root).as_posix(): _sha256(path)
        for path in sorted(root.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts and not path.name.startswith(".")
    }


def data(of_release: Path, stages: list[str]) -> dict[str, str]:
    """Return the data files of the copy that the selected stages read, each as the same as the
    release names it, different, absent, or not named. The store is for the stages that read it:
    its SHA-256 needs some seconds."""
    found = {}
    if "models" in stages:
        for unit in reference.UNITS:
            folder = config.POOL_DIR if unit == "pool" else None
            found |= _pool(reference.unit_files(of_release, unit)["data"], folder)
        for path in sorted((of_release / "models" / "artifacts").glob("*")):
            found[f"models/{path.name}"] = _compare(config.MODELS_DIR / path.name, _sha256(path))
    if {"store", "fusion", "models"} & set(stages):
        baseline = reference.unit_files(of_release, "pool")["data"]
        found["store"] = _compare(config.STORE_PATH, _store(baseline))
    return found


def _pool(baseline: Path, folder: Path | None) -> dict[str, str]:
    """The pool files of one data baseline. The pool of the fronts is in the work folder of a
    run, not in the copy: the model check compares it (M1). A data baseline that cannot be read,
    or that has no list of pool files, gives one line that says so."""
    if folder is None:
        return {}
    try:
        named = json.loads(read_bytes(baseline)).get("pool")
    except (OSError, ValueError, AttributeError) as error:
        return {"pool": f"{UNKNOWN}: {baseline.name} cannot be read ({error!r})"}
    if not isinstance(named, dict):
        return {"pool": f"{UNKNOWN}: {baseline.name} has no list of pool files"}
    return {f"pool/{name}": _compare(folder / name, sha256) for name, sha256 in named.items()}


def _store(baseline: Path) -> str | None:
    """The SHA-256 of the store that the data baseline names, or None."""
    try:
        text = json.loads(read_bytes(baseline))["sources"]["store"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    first = str(text).split(" ")[0]
    return first if len(first) == 64 else None


def _compare(path: Path, sha256: str | None) -> str:
    if sha256 is None:
        return UNKNOWN
    try:
        return SAME if _sha256(path) == sha256 else DIFFERS
    except FileNotFoundError:
        return ABSENT
    except OSError as error:  # The file is there, but this run cannot read it.
        return f"not read ({error.strerror or type(error).__name__})"


def _sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()
