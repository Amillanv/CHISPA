"""The command `chispa verify`: each check of a copy of CHISPA in one run, with one report.

The seal of zerotrust comes first (`seal.py`): only a reference that the owner approved is read,
and a seal that fails gives the exit code 4. The seal is examined again after the checks. Then
the identity of the copy (`identity.py`), and the stages: the raw files, the store, the fusion
and the models. Each stage does the check of its own command (`raw-check`, `store-check`,
`fusion-check`, `model-check`) on the copy in the current folder, against the approved files of
one release of the reference folder (`reference.py`). A finding is established if the approved
files of its stage give it, else it is new. A check that cannot run is "did not run": it is never
a pass, and it does not stop the other checks. The exit code is 0 if each check of the run
passed, 3 if a check did not run or a finding needs a person, and 4 for a failure
(`verify_report.py` has the report). The command opens each file of the copy for a read only.
`plan` names the evidence of the models that is absent, and the command line makes it: the work
folder must be outside the copy and outside the reference. Two comparisons need the diagnostic
command of their stage, and the report names them: a provider copy of the raw files, and a store
made again.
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
from chispa.trust import (
    fusion_commands,
    identity,
    known,
    raw_check,
    reference,
    seal,
    store_commands,
    verify_models,
)
from chispa.trust.model_check.model_protocol import ProtocolError
from chispa.trust.raw_manifest import ManifestError
from chispa.trust.verify_report import NOT_IN_MODE, NOT_RUN, NOT_SELECTED, RAN, summary, to_text

KIND = "chispa verify report"
STAGES = ("raw", "store", "fusion", "models")
QUICK = ("raw",)  # The stages of the quick mode. It does no check of the bucket.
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
    anchor = "The anchor of zerotrust with the seals. Default: ZEROTRUST_ANCHOR, then the config."
    check.add_argument("--anchor", type=Path, help=anchor)
    work = "A folder for the evidence of the models. An evidence folder that is there is used."
    check.add_argument("--work", type=Path, help=work)
    check.add_argument("--json", action="store_true", help="Give the report as JSON.")


def run(chosen: argparse.Namespace) -> None:
    """Do the checks, give the report, and stop with its exit code: 0, 3 or 4."""
    _set_work(chosen)
    found = check(chosen)
    print(json.dumps(found, indent=1, sort_keys=True) if chosen.json else to_text(found))
    raise SystemExit(found["code"])


def plan(chosen: argparse.Namespace) -> list[verify_models.Evidence]:
    """Return each item of evidence of the models that the run reads and the work folder does
    not have. The command line makes them before the checks: this layer writes no file. A run
    that cannot start gives no item here: its check says the cause in the report."""
    _set_work(chosen)
    if chosen.quick or "models" not in _selected(chosen):
        return []
    of_release = _approved(chosen)[1]
    if of_release is None:
        return []
    if chosen.model:
        _need_model(of_release, chosen.model)
    found: list[verify_models.Evidence] = []
    for unit in reference.UNITS:
        for one in verify_models.RUNS:
            try:
                files = _need(verify_models.needs(of_release, unit, one, chosen.model))
                if chosen.model and chosen.model not in verify_models.tasks(files):
                    continue
                items = verify_models.evidence(files, unit, one, chosen)
            except FAILED:
                continue
            found += [item for item in items if item not in found and not item[2].exists()]
    return found


def _approved(chosen: argparse.Namespace) -> tuple[dict, Path | None]:
    """Return the verdict of the seal of the reference folder, and the folder of the release.
    None: the seal gives no PASS, or the folder has no such release. Only an approved reference
    is read."""
    sealed = seal.examine(chosen.reference, chosen.anchor)
    if sealed["verdict"] != seal.PASS:
        return sealed, None
    return sealed, reference.release(chosen.reference, chosen.release)


def _sealed_after(chosen: argparse.Namespace, sealed: dict) -> tuple[int, list[str]]:
    """Return the code of the seal, and the name of its second examination if that gave no
    verdict. After a PASS, the seal is examined again when the checks are complete: a FAIL then
    is a failure, because a check can have read bytes that the owner did not approve."""
    if sealed["verdict"] != seal.PASS:
        return seal.CODES[sealed["verdict"]], []
    sealed["after"] = seal.again(chosen.reference, chosen.anchor, sealed)
    verdict = sealed["after"]["verdict"]
    return seal.CODES[verdict], [seal.AFTER] if verdict == seal.NOT_DONE else []


def _set_work(chosen: argparse.Namespace) -> None:
    """Give the work folder and the anchor their default places, and stop if the work folder is
    in the copy or in the reference."""
    if chosen.anchor is None:
        named = os.environ.get("ZEROTRUST_ANCHOR")
        chosen.anchor = Path(named) if named else config.REFERENCE_ANCHOR_DIR
    if chosen.work is None:
        chosen.work = Path(tempfile.gettempdir()) / f"chispa-verify-{os.getpid()}"
    work = chosen.work.resolve()
    for folder in (Path.cwd(), config.DATA_DIR, config.RESULTS_DIR, chosen.reference):
        if folder.resolve() in (work, *work.parents):
            text = f"The work folder {work} is in {folder.resolve()}. Give a folder outside the"
            raise SystemExit(f"{text} copy and outside the reference: the command changes neither.")


def _selected(chosen: argparse.Namespace) -> list[str]:
    """Return the stages of the run: each stage with a flag, and the models for one chosen
    model. With no flag and no model, each stage."""
    asked = [one for one in STAGES if getattr(chosen, one) or (one == "models" and chosen.model)]
    return asked or list(STAGES)


def check(chosen: argparse.Namespace) -> dict:
    """Return the report: each check of each stage with its status, and the summary."""
    selected = _selected(chosen)
    sealed, of_release = _approved(chosen)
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
            if sealed["verdict"] != seal.PASS:
                reason = f"the reference is not approved: {sealed['lines'][0]}"
            checks |= dict.fromkeys(names, _status(NOT_RUN, reason))
        elif stage == "models":
            checks |= models_stage(of_release, chosen)
        else:
            checks[stage] = _attempt(partial(STAGE[stage], of_release, chosen))
    mode = "quick" if chosen.quick else "offline" if chosen.offline else "full"
    used = {"path": str(chosen.reference), "anchor": str(chosen.anchor), "seal": sealed}
    used["release"] = None if of_release is None else int(of_release.name)
    report = {"kind": KIND, "version": 2, "mode": mode, "reference": used, "checks": checks}
    report["identity"] = None
    if of_release is not None:  # The files of the copy against the names of the release.
        reads = [one for one in selected if one in QUICK or not chosen.quick]
        files = identity.data(of_release, reads)
        report["identity"] = {"source": identity.source(of_release), "data": files}
    report["not in this command"] = [DIAGNOSTICS[one] for one in selected if one in DIAGNOSTICS]
    omitted = [BUCKET] if "raw" in selected and mode != "full" else []
    return report | summary(checks, omitted, *_sealed_after(chosen, sealed))


def raw_stage(of_release: Path, chosen: argparse.Namespace) -> dict:
    """The raw files against the manifest of the release, with its file of known findings. The
    seal approved the manifest before this check: thus its SHA-256 is that of the approval."""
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


def models_stage(of_release: Path, chosen: argparse.Namespace) -> dict[str, dict]:
    """Return the status of each run of the model check, by its name. Each run has its own
    approved files, its own evidence and its own result."""
    found = {}
    for unit in reference.UNITS:
        for one in verify_models.RUNS:
            files = verify_models.needs(of_release, unit, one, chosen.model)
            found[f"models {unit} {one}"] = _attempt(partial(model_run, files, unit, one, chosen))
    return found


def model_run(
    files: dict[str, Path], unit: str, run: str, chosen: argparse.Namespace
) -> dict | None:
    """One run of the model check of one unit, with the findings of its approved report. None:
    the protocol of the unit does not have the chosen model. Only the protocol is necessary for
    that answer. A known finding of a different model does not apply to one chosen model."""
    if chosen.model and chosen.model not in verify_models.tasks(files):
        return None
    listed = known.of_report(_need(files)["report" if run == "evidence" else "control"])
    if chosen.model:
        listed["known"] = [one for one in listed["known"] if one["area"] == chosen.model]
    return known.mark(verify_models.run_one(files, unit, run, chosen), listed)


def _need_model(of_release: Path, name: str) -> None:
    """Stop if no protocol of the release has the chosen model. A protocol that cannot be read
    gives no answer here: its unit says the cause in the report."""
    found = []
    for unit in reference.UNITS:
        try:
            found += verify_models.tasks(verify_models.needs(of_release, unit, "control", name))
        except FAILED:
            return
    if name not in found:
        models = ", ".join(sorted(found))
        raise SystemExit(f"The release has no model {name}. Its models: {models}.")


def _need(files: dict[str, Path]) -> dict[str, Path]:
    if missing := reference.absent(files):
        raise ManifestError(f"the release has no {', '.join(missing)}")
    return files


def _attempt(stage: Callable[[], dict | None]) -> dict:
    try:
        report = stage()
    except FAILED as error:
        return _status(NOT_RUN, str(error))
    return _status(NOT_SELECTED) if report is None else _ran(report)


def _ran(report: dict) -> dict:
    return _status(RAN) | {"code": report["code"], "known": report["known"], "report": report}


def _status(status: str, reason: str | None = None) -> dict:
    return {"status": status, "reason": reason, "code": None, "known": None, "report": None}
