"""The reference folder: the approved files that `chispa verify` compares a copy with.

A release is one folder `releases/<number>/` with the approved files of each stage in fixed
places. A new release is a new folder, thus an older release stays. This module names the place
of each file and says which are absent. The owner approves a release with a seal of zerotrust:
this module does not authenticate, and it reads the bytes of a file only for its SHA-256.
"""

import hashlib
from pathlib import Path

from chispa.trust.raw_manifest import read_bytes

# The approved files of each stage, by their role. A report is an approved report of the stage:
# its findings are the established findings of the stage.
STAGES = {
    "raw": {"manifest": "raw/manifest.json", "known": "raw/known-findings.json"},
    "store": {"report": "store/report.json"},
    "fusion": {"report": "fusion/report.json"},
}
# The model check has one unit for each model protocol: the parts of the pool, and the growth
# forecast. Each unit has its protocol, its data baseline and the approved reports of its two
# runs: the evidence, and the negative control.
UNITS = ("pool", "forecast")
UNIT = {"protocol": "protocol.json", "data": "data-baseline.json"}
UNIT |= {"report": "report.json", "control": "control-report.json"}
SHARED = {"findings": "models/findings.json", "claims": "models/claims.json"}


def release(folder: Path, number: int | None) -> Path | None:
    """Return the folder of one release: the release with a number, or the newest release.
    None: the reference folder has no such release."""
    try:
        numbers = sorted(int(one.name) for one in (folder / "releases").iterdir() if _plain(one))
    except OSError:
        return None
    chosen = number if number is not None else (numbers[-1] if numbers else None)
    return folder / "releases" / str(chosen) if chosen in numbers else None


def _plain(path: Path) -> bool:
    """Say if a path is a release: a folder, not a link, with a number from 1 as its name. The
    name has only the digits 0 to 9 and no zero at its start: one number has one name."""
    name = path.name
    plain = name.isascii() and name.isdigit() and not name.startswith("0")
    return plain and path.is_dir() and not path.is_symlink()


def stage_files(of_release: Path, stage: str) -> dict[str, Path]:
    """Return the approved files of the stage raw, store or fusion, by their role."""
    return {role: of_release / name for role, name in STAGES[stage].items()}


def unit_files(of_release: Path, unit: str) -> dict[str, Path]:
    """Return the approved files of one unit of the model check, by their role."""
    found = {role: of_release / "models" / unit / name for role, name in UNIT.items()}
    return found | {role: of_release / name for role, name in SHARED.items()}


def absent(files: dict[str, Path]) -> list[str]:
    """Return the name of each of these files that the release does not have."""
    return sorted(path.name for path in files.values() if not path.is_file())


def sha256(path: Path) -> str:
    """Return the SHA-256 of the bytes of one file of a release."""
    return hashlib.sha256(read_bytes(path)).hexdigest()
