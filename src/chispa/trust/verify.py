"""The command `chispa verify`: each check of a copy of CHISPA in one run, with one report.

The stages are the raw files, the store, the fusion and the models. Each stage does the check of
its own command (`raw-check`, `store-check`, `fusion-check`, `model-check`) on the copy in the
current folder, against the approved files of one release of the reference folder
(`reference.py`). A finding is established if the approved files of its stage give it, else it is
new. A check that cannot run is "did not run": it is never a pass, and it does not stop the other
checks. The exit code is 0 if each check of the run passed, 3 if a check did not run or a finding
needs a person, and 4 for a failure. This version does not authenticate the reference: thus its
code is 3 or more. The command opens each file of the copy for a read only, and the work folder
of the evidence must be outside the copy and outside the reference. Two comparisons need the
diagnostic command of their stage, and the report names them: a provider copy of the raw files,
and a store made again.
"""

import argparse
import json
import os
import sqlite3
import tempfile
from collections.abc import Callable
from functools import partial
from pathlib import Path

from chispa import config
from chispa.trust import fusion_commands, known, raw_check, reference, store_commands, verify_models
from chispa.trust.known import ABSENT
from chispa.trust.model_check.model_protocol import ProtocolError
from chispa.trust.raw_manifest import FAIL, REVIEW, ManifestError

KIND = "chispa verify report"
STAGES = ("raw", "store", "fusion", "models")
QUICK = ("raw",)  # The stages of the quick mode. It does no check of the bucket.
RAN, NOT_RUN = "ran", "did not run"
NOT_IN_MODE, NOT_SELECTED = "not in this mode", "not selected"
NO_SEAL = "NOT DONE: this version does not examine the seal of the release"
BUCKET = "raw: the bucket objects"  # The part of the raw stage that needs the network.
# The comparisons that this command does not do: each needs more files than a copy has.
DIAGNOSTICS = {
    "raw": "raw: the comparison with a provider copy (`raw-check --copy`)",
    "store": "store: the comparison with a store made again (`store-check --rebuilt`)",
}
# What a stage raises when it cannot run: an approved file, a store or a folder is absent or bad.
FAILED = (ManifestError, ProtocolError, sqlite3.Error, OSError, RuntimeError)
HELP = {
    "raw": "The raw files against the manifest of the release.",
    "store": "The store: its tables, and each raw row against it.",
    "fusion": "The fusion, the replay and the fires, with second implementations.",
    "models": "The models, their scores and the published results.",
}


def add_command(commands: argparse._SubParsersAction) -> None:
    """Add the command verify to the command line."""
    text = "Do each check of this copy of CHISPA against a reference release."
    check = commands.add_parser("verify", help=text)
    for stage in STAGES:
        check.add_argument(f"--{stage}", action="store_true", help=f"Only: {HELP[stage]}")
    check.add_argument("--model", metavar="NAME", help="Only the checks M1 to M8 of one model.")
    mode = check.add_mutually_exclusive_group()
    quick = "Only the raw files, with no bucket. The report names each check that it omits."
    mode.add_argument("--quick", action="store_true", help=quick)
    mode.add_argument("--offline", action="store_true", help="Each check that needs no network.")
    check.add_argument("--release", type=int, help="The number of a release. Default: the newest.")
    folder = "The reference folder, with its releases."
    check.add_argument("--reference", type=Path, default=config.REFERENCE_DIR, help=folder)
    work = "A folder for the evidence of the models. An evidence folder that is there is used."
    check.add_argument("--work", type=Path, help=work)
    check.add_argument("--json", action="store_true", help="Give the report as JSON.")


def run(chosen: argparse.Namespace, writers: dict[str, Callable]) -> None:
    """Do the checks, give the report, and stop with its exit code: 0, 3 or 4. `writers` has the
    function of the evaluation that writes each kind of evidence of the models."""
    if chosen.work is None:
        chosen.work = Path(tempfile.gettempdir()) / f"chispa-verify-{os.getpid()}"
    work = chosen.work.resolve()
    for folder in (Path.cwd(), config.DATA_DIR, config.RESULTS_DIR, chosen.reference):
        if folder.resolve() in (work, *work.parents):
            text = f"The work folder {work} is in {folder.resolve()}. Give a folder outside the"
            raise SystemExit(f"{text} copy and outside the reference: the command changes neither.")
    found = check(chosen, writers)
    print(json.dumps(found, indent=1, sort_keys=True) if chosen.json else to_text(found))
    raise SystemExit(found["code"])


def check(chosen: argparse.Namespace, writers: dict[str, Callable]) -> dict:
    """Return the report: each check of each stage with its status, and the summary."""
    asked = [stage for stage in STAGES if getattr(chosen, stage)]
    selected = ["models"] if chosen.model else asked or list(STAGES)
    of_release = reference.release(chosen.reference, chosen.release)
    if chosen.model and of_release is not None:
        _need_model(of_release, chosen.model)
    checks: dict[str, dict] = {}
    for stage in STAGES:
        names = verify_models.names() if stage == "models" else [stage]
        if stage not in selected:
            checks |= dict.fromkeys(names, _status(NOT_SELECTED))
        elif chosen.quick and stage not in QUICK:
            checks |= dict.fromkeys(names, _status(NOT_IN_MODE))
        elif of_release is None:
            reason = f"the reference folder {chosen.reference} has no such release"
            checks |= dict.fromkeys(names, _status(NOT_RUN, reason))
        elif stage == "models":
            checks |= models_stage(of_release, chosen, writers)
        else:
            checks[stage] = _attempt(partial(STAGE[stage], of_release, chosen))
    mode = "quick" if chosen.quick else "offline" if chosen.offline else "full"
    seal = {"path": str(chosen.reference), "authentication": NO_SEAL}
    seal["release"] = None if of_release is None else int(of_release.name)
    report = {"kind": KIND, "version": 1, "mode": mode, "reference": seal, "checks": checks}
    report["not in this command"] = [DIAGNOSTICS[one] for one in selected if one in DIAGNOSTICS]
    return report | _summary(checks, [BUCKET] if "raw" in selected and mode != "full" else [])


def raw_stage(of_release: Path, chosen: argparse.Namespace) -> dict:
    """The raw files against the manifest of the release, with its file of known findings. The
    seal approves the manifest: its own SHA-256 is the SHA-256 of the approval here."""
    files = _need(reference.stage_files(of_release, "raw"))
    bucket = not (chosen.quick or chosen.offline)
    approved = reference.sha256(files["manifest"])
    found = raw_check.run(config.RAW_DIR, files["manifest"], approved, bucket)
    if isinstance(found, str):
        raise ManifestError(found)
    listed = known.read_known(files["known"], raw_check.AREAS)
    ran = {area for area, status in found["areas"].items() if not status.startswith("not done")}
    listed["known"] = [one for one in listed["known"] if one["area"] in ran]
    return known.mark(found, listed)


def store_stage(of_release: Path, chosen: argparse.Namespace) -> dict:
    """The tables of the store, and each raw row against it. The comparison with a store made
    again is a diagnostic (`store-check --rebuilt`): the known findings of that comparison and
    of the store made again do not apply here."""
    files = _need(reference.stage_files(of_release, "store"))
    listed = known.of_report(files["report"])
    listed["known"] = [
        one
        for one in listed["known"]
        if one["area"] != "comparison" and not one["path"].startswith("rebuilt: ")
    ]
    return known.mark(store_commands.check(config.STORE_PATH, None, config.RAW_DIR), listed)


def fusion_stage(of_release: Path, chosen: argparse.Namespace) -> dict:
    """The fusion, the replay at a time and the fires of the store."""
    files = _need(reference.stage_files(of_release, "fusion"))
    found = fusion_commands.check(config.STORE_PATH, config.RAW_DIR)
    return known.mark(found, known.of_report(files["report"]))


STAGE = {"raw": raw_stage, "store": store_stage, "fusion": fusion_stage}


def models_stage(of_release: Path, chosen: argparse.Namespace, writers: dict) -> dict[str, dict]:
    """Return the status of each run of the model check, by its name. With one chosen model,
    only the unit with that model runs, and a known finding of a different model does not apply."""
    found = {}
    for unit in reference.UNITS:
        names = [f"models {unit} {run}" for run in verify_models.RUNS]
        files = verify_models.needs(of_release, unit)
        try:  # The protocol says if the unit has the chosen model: no other file is necessary.
            if chosen.model and chosen.model not in verify_models.tasks(files):
                found |= dict.fromkeys(names, _status(NOT_SELECTED))
                continue
            verify_models.prepare(_need(files), unit, chosen.work, writers)
        except FAILED as error:
            found |= dict.fromkeys(names, _status(NOT_RUN, str(error)))
            continue
        for run, name in zip(verify_models.RUNS, names, strict=True):
            found[name] = _attempt(partial(model_run, files, unit, run, chosen))
    return found


def model_run(files: dict[str, Path], unit: str, run: str, chosen: argparse.Namespace) -> dict:
    """One run of the model check of one unit, with the findings of its approved report."""
    listed = known.of_report(files["report" if run == "evidence" else "control"])
    if chosen.model:
        listed["known"] = [one for one in listed["known"] if one["area"] == chosen.model]
    return known.mark(verify_models.run_one(files, unit, run, chosen), listed)


def _need_model(of_release: Path, name: str) -> None:
    """Stop if no protocol of the release has the chosen model. A protocol that cannot be read
    gives no answer here: its unit says the cause in the report."""
    found = []
    for unit in reference.UNITS:
        try:
            found += verify_models.tasks(verify_models.needs(of_release, unit))
        except FAILED:
            return
    if name not in found:
        models = ", ".join(sorted(found))
        raise SystemExit(f"The release has no model {name}. Its models: {models}.")


def _need(files: dict[str, Path]) -> dict[str, Path]:
    if missing := reference.absent(files):
        raise ManifestError(f"the release has no {', '.join(missing)}")
    return files


def _attempt(stage: Callable[[], dict]) -> dict:
    try:
        return _ran(stage())
    except FAILED as error:
        return _status(NOT_RUN, str(error))


def _ran(report: dict) -> dict:
    return _status(RAN) | {"code": report["code"], "known": report["known"], "report": report}


def _status(status: str, reason: str | None = None) -> dict:
    return {"status": status, "reason": reason, "code": None, "known": None, "report": None}


def _summary(checks: dict[str, dict], partial: list[str]) -> dict:
    """Return the counts of the findings, the checks of each status, the exit code and its text.
    A check that did not run, and a reference with no authentication, give 3 or more. `partial`
    has each part of a check that ran which the mode omits."""
    done = [one for one in checks.values() if one["status"] == RAN]
    names = {
        status: sorted(name for name, one in checks.items() if one["status"] == status)
        for status in (NOT_RUN, NOT_IN_MODE, NOT_SELECTED)
    }
    names[NOT_IN_MODE] = sorted([*names[NOT_IN_MODE], *partial])
    counts = {key: sum(one["known"][key] for one in done) for key in ("found", "absent")}
    # The review of an established finding that is absent is not a new finding of the copy.
    counts["new"] = sum(one["known"]["unexpected"] for one in done) - counts["absent"]
    code = max([3, *(one["code"] for one in done)])
    return {"findings": counts, "statuses": names, "code": code, "result": RESULTS[code]}


RESULTS = {
    3: "INCOMPLETE: no failure, but a check did not run or a person must examine a finding.",
    4: "FAIL: a check found a failure.",
}


def to_text(report: dict) -> str:
    """Return the report as lines for a person. The last lines have a fixed form."""
    seal, counts = report["reference"], report["findings"]
    lines = [
        f"chispa verify: {report['mode']} mode. It changes no file of the copy.",
        f"Reference: {seal['path']}, release {seal['release']}. Authentication: "
        f"{seal['authentication']}.",
    ]
    for name, one in report["checks"].items():
        if one["status"] == RAN:
            listed = one["known"]
            new = listed["unexpected"] - listed["absent"]
            text = f"exit {one['code']}: {listed['found']} of {listed['listed']} established"
            text += f" findings found, {listed['absent']} absent, {new} new"
        else:
            text = one["status"] + (f": {one['reason']}" if one["reason"] else "")
        lines.append(f"  {name:25} {text}")
    new = [
        f"  {name}: {x['level'].upper()} {x['area']} {x['path']}: {x['text']}"
        for name, one in report["checks"].items()
        if one["status"] == RAN
        for x in one["report"]["findings"]
        if x["level"] in (REVIEW, FAIL) and x.get("known") is None and ABSENT not in x["text"]
    ]
    omitted, other = report["statuses"][NOT_IN_MODE], report["not in this command"]
    lines += ["", *new] if new else []
    lines += [
        "",
        f"Established findings: {counts['found']} found, {counts['absent']} absent",
        f"New findings: {counts['new']}",
        f"Did not run: {len(report['statuses'][NOT_RUN])}",
        f"Not in this mode: {len(omitted)}" + (f" ({', '.join(omitted)})" if omitted else ""),
        f"Not in this command: {len(other)}" + (f" ({'; '.join(other)})" if other else ""),
        f"Result: {report['result']} Exit code {report['code']}.",
    ]
    return "\n".join(lines)
