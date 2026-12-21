"""The places of a run of `chispa verify`: the subject, the reference, the anchor, the work folder.

A run examines the copy in the current folder. With `--subject DIR`, a clean copy of CHISPA
examines a different copy: the command goes into `DIR`, thus each path of `config.py` is a path
of the subject. The code that runs stays the code of the clean copy. The subject gives data only.
The command stops if the code that runs, an entry of the import path or the program zerotrust is
in the subject. A pickle file can run code when a program opens it: `unapproved` names each
pickle file of the models that is not a file of the release, and no evidence is made from them.
A path that the person gives is relative to the folder of the start. A default path is a path of
the copy under check.
"""

import os
import shutil
import sys
import tempfile
from argparse import Namespace
from pathlib import Path

from chispa import config
from chispa.trust import identity, reference

CLEAN = "Start the program `chispa` of a clean copy of `main`, which has its own environment."


def set_places(chosen: Namespace) -> None:
    """Go into the subject, give each folder with no value its default place, and stop if the
    work folder is in the copy or in the reference. A second call changes no place."""
    named = os.environ.get("ZEROTRUST_ANCHOR")
    if chosen.anchor is None and named:
        chosen.anchor = Path(named)
    _enter(chosen)
    chosen.reference = chosen.reference or config.REFERENCE_DIR
    chosen.anchor = chosen.anchor or config.REFERENCE_ANCHOR_DIR
    chosen.work = chosen.work or Path(tempfile.gettempdir()) / f"chispa-verify-{os.getpid()}"
    work = chosen.work.resolve()
    for folder in (Path.cwd(), config.DATA_DIR, config.RESULTS_DIR, chosen.reference):
        if folder.resolve() in (work, *work.parents):
            text = f"The work folder {work} is in {folder.resolve()}. Give a folder outside the"
            raise SystemExit(f"{text} copy and outside the reference: the command changes neither.")


def _enter(chosen: Namespace) -> None:
    """Go into the subject, if the run has one. Stop if the subject can give code to the run:
    the run must be the check of the clean copy, with the data of the subject."""
    if chosen.subject is None:
        return
    for name in ("subject", "reference", "anchor", "work"):
        if getattr(chosen, name) is not None:  # A path of the person, from the folder of the start.
            setattr(chosen, name, getattr(chosen, name).resolve())
    subject = chosen.subject
    if not subject.is_dir():
        raise SystemExit(f"The subject {subject} is not a folder. Give the folder of a copy.")
    relative = [entry for entry in sys.path if not os.path.isabs(entry)]
    code = [identity.PACKAGE, *(Path(entry).resolve() for entry in sys.path)]
    inside = [str(path) for path in code if subject in (path, *path.parents)]
    if relative or inside:
        text = f"The code of this run must be apart from the subject {subject}. These paths of"
        text += f" the code are relative or in the subject: {', '.join(relative + inside)}."
        raise SystemExit(f"{text} {CLEAN}")
    os.chdir(subject)
    program = shutil.which(config.ZEROTRUST)  # After the change of folder, as the seal finds it.
    if program is not None and subject in Path(program).resolve().parents:
        text = f"The program {program} is in the subject {subject}: zerotrust must be outside it."
        raise SystemExit(f"{text} Correct the PATH.")


def unapproved(of_release: Path) -> list[str]:
    """Return the name of each pickle file of the models of the copy that is not a file of the
    release. A writer of evidence opens the model files, and a pickle file can run code then."""
    named = of_release / "models" / "artifacts"
    return sorted(
        path.name
        for path in config.MODELS_DIR.glob("*.pkl")
        if not (named / path.name).is_file()
        or reference.sha256(path) != reference.sha256(named / path.name)
    )
