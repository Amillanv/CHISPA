"""The seal of the reference folder: the check that the owner approved its files.

zerotrust is a separate program. The owner signs the hashes of the files of the reference folder
with a key, and the result is a seal in an anchor: a folder outside the reference. The command
`zerotrust verify` compares the reference folder with the newest seal of the anchor. This module
starts that one command and reads its verdict from its exit status. It is the one child process
that CHISPA starts (owner, 2026-12-14). The fingerprint of the key of the owner and the lowest
number of the newest seal come from `config.py`, not from the anchor: thus a copy of the anchor
from a bucket, or an older copy, cannot approve itself. A reference with no verdict PASS is not
approved, and `chispa verify` reads no file of it.
"""

import shutil
import subprocess
from pathlib import Path

from chispa import config

PASS, FAIL, NOT_DONE = "PASS", "FAIL", "NOT DONE"
VERDICTS = {0: PASS, 1: FAIL}  # The exit status of zerotrust. Each other status is no verdict.
CODES = {PASS: 0, NOT_DONE: 3, FAIL: 4}  # The exit code that a verdict gives to `chispa verify`.
LINES = 20  # The report keeps this many lines of zerotrust: a failure has one for each file.
AFTER = "the seal after the checks"  # The name of the second examination, if it gave no verdict.


def examine(folder: Path, anchor: Path) -> dict:
    """Return the verdict of zerotrust for the reference folder: PASS, FAIL or NOT DONE, with
    the lines of the program. NOT DONE: no check ran, and its first line says what to do."""
    key, lowest = config.REFERENCE_KEY, config.REFERENCE_SEAL
    if key is None:
        text = "`config.REFERENCE_KEY` has no fingerprint of the key of the owner: no release"
        return _found(NOT_DONE, [f"{text} is sealed yet"])
    named = shutil.which(config.ZEROTRUST)
    if named is None:
        text = f"the program `{config.ZEROTRUST}` is not in the PATH: install zerotrust"
        return _found(NOT_DONE, [text])
    # The full path, found before the child starts in the reference folder: a name of the PATH
    # with no full path must not become a file of that folder. An agent can write that folder.
    program = str(Path(named).resolve())
    if folder.resolve() in Path(program).parents:
        text = f"the program {program} is in the reference folder: zerotrust must be outside it"
        return _found(NOT_DONE, [text])
    command = [program, "verify", "--anchor", str(anchor.resolve()), "--fingerprint", key]
    command += ["--seal-at-least", str(lowest)]
    try:  # An empty environment: no variable of the shell changes what the program does.
        done = subprocess.run(
            command,
            cwd=folder,
            env={},
            capture_output=True,
            text=True,
            timeout=config.ZEROTRUST_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return _found(NOT_DONE, [f"zerotrust gave no verdict: {error}"])
    lines = (done.stdout + done.stderr).splitlines() or ["zerotrust gave no line"]
    found = _found(VERDICTS.get(done.returncode, NOT_DONE), lines)
    return found | {"program": program, "status": done.returncode}


def again(folder: Path, anchor: Path, first: dict) -> dict:
    """Return the verdict of a second examination, after the checks read the reference. A PASS
    for a different seal is a FAIL: the checks did not read one approved reference. NOT DONE
    stays NOT DONE: no verdict is not a sign that a file changed."""
    found = examine(folder, anchor)
    verdict, lines = found["verdict"], found["lines"]
    if verdict == PASS and lines != first["lines"]:
        text = f"a different seal: {first['lines'][0]} before the checks, {lines[0]} after them"
        verdict, lines = FAIL, [text]
    return {"verdict": verdict, "lines": lines}


def _found(verdict: str, lines: list[str]) -> dict:
    found = {"verdict": verdict, "lines": lines[:LINES], "more_lines": max(0, len(lines) - LINES)}
    found |= {"key": config.REFERENCE_KEY, "seal_at_least": config.REFERENCE_SEAL}
    return found | {"program": None, "status": None}
