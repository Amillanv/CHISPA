"""The command `chispa model-check`: the check of the models, their predictions and their scores.

`chispa scores --evidence DIR` writes the evidence of a run (`evaluation/evidence.py`). This command
reads it with the pool, the model files and the tables `scores`, against an approved protocol and
the approved baselines (`docs/method.md` 11.47). Each check of each task gets one outcome: PASS,
FAIL, NOT CHECKED or NOT APPLICABLE. The protocol says which checks apply. A check that could not
run is NOT CHECKED, and it is never a pass.

An approved model must have the approved SHA-256. A candidate (`--candidate TASK`) must have the
SHA-256 that its own evidence names, and the approved data and protocol. The comparison with the
approved performance is a separate part of the report: it does not change the outcome of a check,
and no command approves a baseline. The command runs in one process. It opens each file for a read
only and writes no file: the report goes to the screen, and `--json` gives the form that the owner
can approve as the performance baseline.
"""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from chispa.trust.model_check import (
    model_areas,
    model_checks,
    model_fits,
    model_provenance,
    model_rows,
    model_scores,
)
from chispa.trust.model_check.model_case import Case, not_checked
from chispa.trust.model_check.model_evidence import missing, read_evidence
from chispa.trust.model_check.model_protocol import (
    CHECKS,
    FAIL,
    NOT_APPLICABLE,
    NOT_CHECKED,
    ProtocolError,
    read_fixed,
    read_protocol,
)
from chispa.trust.raw_check import CODES
from chispa.trust.raw_manifest import REVIEW, Finding, ManifestError, read_bytes
from chispa.trust.store_commands import RESULTS

KIND = "chispa model-check report"
NOT_DONE = "The check of the models cannot run."
CONTROL = "a negative control: its outcomes are in a random sequence"
AREAS = ("results", "severity", "recount", "inputs", "outcomes", "claims", "answers")
SECTIONS = ("severity",)  # A part with no fit: a section of the protocol is its protocol.


def add_command(commands: argparse._SubParsersAction) -> None:
    """Add the command model-check to the command line."""
    check = commands.add_parser("model-check", help="Do a check of the models and their scores.")
    check.add_argument("evidence", type=Path, help="A folder of `chispa scores --evidence`.")
    for name, text in (("protocol", "approved protocol"), ("data", "approved data baseline")):
        check.add_argument(f"--{name}", type=Path, required=name == "protocol", help=f"The {text}.")
        check.add_argument(f"--{name}-sha256", required=name == "protocol", help="Its SHA-256.")
    approved = "An approved report of model-check: the approved models and their performance."
    check.add_argument("--approved", type=Path, help=approved)
    check.add_argument("--approved-sha256", help="Its SHA-256.")
    for name in ("pool", "models", "results"):
        check.add_argument(f"--{name}", type=Path, required=True, help=f"The folder of the {name}.")
    candidate = "Check one task as a candidate: its model file is that of its own evidence."
    check.add_argument("--candidate", metavar="TASK", help=candidate)
    person = "The SHA-256 of a candidate pickle file that a person approved: then it is opened."
    check.add_argument("--candidate-sha256", help=person)
    test = "A frozen hypothesis: permit the outcomes of the test years."
    check.add_argument("--test-run", type=Path, metavar="HYPOTHESIS", help=test)
    copy = "A copy of the store, with fires/ and raw/ beside it: check the result tables also."
    check.add_argument("--store", type=Path, help=copy)
    check.add_argument("--claims", type=Path, help="An approved claim register: check M9.")
    check.add_argument("--claims-sha256", help="Its SHA-256.")
    check.add_argument("--documents", type=Path, help="The folder of the documents of the claims.")
    check.add_argument("--answers", type=Path, help="The folder of the saved live answers (T7).")
    rows = "A folder of `chispa severity --evidence`: check the severity (T4)."
    check.add_argument("--severity", type=Path, help=rows)
    saved = "A results folder with the saved rows of the checks with images: recount them (T6)."
    check.add_argument("--recount", type=Path, help=saved)
    check.add_argument("--json", action="store_true", help="Give the report as JSON.")


def run(chosen: argparse.Namespace) -> None:
    """Do the check, give the report, and stop with its exit code: 0, 3 or 4, and 1 if it cannot
    run."""
    try:
        found = check(chosen)
    except (ProtocolError, ManifestError, OSError) as error:
        raise SystemExit(f"{NOT_DONE} {error}") from None
    print(json.dumps(found, indent=1, sort_keys=True) if chosen.json else to_text(found))
    raise SystemExit(found["code"])


def _approved_file(chosen: argparse.Namespace, name: str, kind: str) -> dict | None:
    path, digest = getattr(chosen, name), getattr(chosen, f"{name}_sha256")
    if (path is None) != (digest is None):
        raise ProtocolError(f"Give --{name} and --{name}-sha256 together.")
    return None if path is None else read_fixed(path, digest, kind)


def check(chosen: argparse.Namespace) -> dict:
    """Return the report of each task in scope."""
    protocol = read_protocol(chosen.protocol, chosen.protocol_sha256)
    data, approved = (
        _approved_file(chosen, "data", "data"),
        _approved_file(chosen, "approved", "approved"),
    )
    head, values, identities = read_evidence(chosen.evidence)
    years = [*protocol["years"]["fit"], *protocol["years"]["comparison"]]
    pool, digests = model_rows.read_pool(chosen.pool, years)
    if head["control"] is not None:
        if head["control"] != protocol["control"]["seed"]:
            seed = protocol["control"]["seed"]
            raise ProtocolError(f"The control used the seed {head['control']}, not {seed}.")
        spec = protocol["control"]
        groups = spec.get("groups", ["year", "moment_h"])
        pool = model_rows.controlled(pool, head["control"], spec["columns"], groups)
    names = [chosen.candidate] if chosen.candidate else sorted(protocol["tasks"])
    if chosen.candidate and chosen.candidate not in protocol["tasks"]:
        raise ProtocolError(f"The protocol has no task {chosen.candidate}: a task needs one first.")
    files = {"pool": digests, "used": head["provenance"]["pool"], "data": data}
    files |= {"models": chosen.models, "results": chosen.results}
    files["control"] = head["control"] is not None
    files["person"] = chosen.candidate_sha256
    per_model = len(protocol["years"]["fit"])  # The control tests each model in each fit year.
    tests = sum(len(protocol["tasks"][name]["models"]) for name in names) * per_model
    tasks = {}
    for number, name in enumerate(names):
        case = Case(protocol, pool, values, name, head["tasks"].get(name))
        tasks[name] = task_report(case, files, approved, chosen, (number, tests))
    report = _head(protocol, head, identities, chosen) | {"tasks": tasks}
    covered = {*protocol["tasks"], *(name for name in SECTIONS if name in protocol)}
    report["unregistered"] = sorted(set(head["registered"]) - covered)
    report["performance"] = performance(tasks, approved)
    report["results"] = model_areas.results_area(protocol, chosen)
    report["severity"] = model_areas.severity_area(protocol, chosen, data)
    report["recount"] = model_areas.recount_area(protocol, chosen)
    report["inputs"] = model_areas.inputs_area(protocol, chosen)
    report["outcomes"] = model_areas.outcomes_area(protocol, chosen)
    report["claims"] = model_areas.claims_area(chosen, report, protocol)
    report["answers"] = model_areas.answers_area(protocol, chosen, report)
    return report | _outcome(report, bool(chosen.candidate))


def _head(protocol: dict, head: dict, identities: dict, chosen: argparse.Namespace) -> dict:
    found = {"kind": KIND, "version": 1, "candidate": chosen.candidate}
    found["protocol"] = {"path": protocol["path"], "sha256": protocol["sha256"]}
    found["evidence"] = {
        "path": str(chosen.evidence),
        "files": identities,
        "control": head["control"],
    }
    found["reproduced"] = head["provenance"]
    if chosen.test_run is not None:
        digest = hashlib.sha256(read_bytes(chosen.test_run)).hexdigest()
        found["test_run"] = {"hypothesis": str(chosen.test_run), "sha256": digest}
    return found


def task_report(
    case: Case, files: dict, approved: dict | None, chosen: argparse.Namespace, place: tuple
) -> dict:
    """Return the outcome of each check of one task, its model file and its second scores."""
    skip = case.task.get("not_applicable", {})
    found = {"checks": {}, "scores": [], "artifact": None}
    absent = missing(case.found, case.task, case.years)
    if absent:
        found["checks"] = {
            name: not_checked(f"the evidence has no {', '.join(absent)}") for name in CHECKS
        }
        return _skipped(found, skip)
    checks = found["checks"]
    checks["M1"], saved = model_provenance.provenance(case, files, approved, bool(chosen.candidate))
    found["artifact"] = {"file": case.task["artifact"]}
    found["artifact"] |= {name: case.found["artifact"].get(name) for name in ("sha256", "mark")}
    checks["M2"] = model_checks.inputs(case, saved)
    checks["M3"] = model_checks.separation(case, chosen.test_run is not None)
    rows, kinds, failures = model_scores.second_scores(case)
    found["scores"] = rows
    control = files["control"]
    if control:
        checks["M5"] = checks["M6"] = _not_applicable(CONTROL)
        kinds = None
    else:
        checks["M5"] = model_fits.artifact_values(case, saved)
        checks["M6"] = model_scores.tables(case, rows, files["results"])
        checks["M6"]["failures"] += failures
        checks["M6"]["outcome"] = FAIL if checks["M6"]["failures"] else checks["M6"]["outcome"]
    checks["M4"] = model_fits.preprocessing(case, saved, kinds)
    if "M7" not in skip:
        checks["M7"] = model_fits.second_fit(case)
    checks["M8"] = (
        model_scores.control(case, *place) if control else model_scores.references(case, rows)
    )
    return _skipped(found, skip)


def _not_applicable(reason: str) -> dict:
    return {"outcome": NOT_APPLICABLE, "failures": [], "notes": [reason], "agreement": None}


def _skipped(found: dict, skip: dict) -> dict:
    """Put the checks that the protocol says do not apply, with the reason of the protocol."""
    for name, reason in skip.items():
        found["checks"][name] = _not_applicable(reason)
    found["checks"] = {name: found["checks"][name] for name in CHECKS if name in found["checks"]}
    return found


def performance(tasks: dict, approved: dict | None) -> list[dict]:
    """Return each AUC that differs from the approved performance, and each approved AUC with no
    value now ("now": None): a fact for the owner, not an outcome of a check."""
    if approved is None:
        return []
    found = []
    for name, task in tasks.items():
        before = dict(_aucs(approved.get("tasks", {}).get(name, {}).get("scores", [])))
        now = dict(_aucs(task["scores"]))
        for key in [*now, *(key for key in before if key not in now)]:
            if key in before and before[key] != now.get(key):
                row = {"task": name, "row": list(key), "approved": before[key], "now": now.get(key)}
                found.append(row)
    return found


def _aucs(rows: list[dict]) -> list[tuple]:
    """Return (key, AUC) for each AUC of some rows: a row of the table `scores` by its key, and
    each AUC column of a row of a wide table (`model_wide.py`) by its year, model and column."""
    found = []
    for row in rows:
        if "part" in row:
            found.append((tuple(row[name] for name in model_scores.TABLE_KEY), row["auc"]))
        elif "year" in row and "model" in row:
            found += [
                ((row["year"], row["model"], column), value)
                for column, value in row.items()
                if column.startswith("auc_")
            ]
    return found


def _outcome(report: dict, candidate: bool) -> dict:
    """Return the findings, the coverage, the exit code and its text."""
    found = []
    areas = {name: task["checks"] for name, task in report["tasks"].items()}
    areas |= {name: report[name] for name in AREAS if report[name]}
    for name, checks in areas.items():
        for check, one in checks.items():
            found += [Finding(name, check, "fail", text) for text in one["failures"]]
            if one["outcome"] == NOT_CHECKED:
                found += [Finding(name, check, REVIEW, text) for text in one["notes"]]
            found += [
                Finding(name, check, REVIEW, text)
                for text in one["notes"]
                if text.startswith(("diagnostic", "not checked"))
            ]
    if not candidate:
        found += [
            Finding(name, "registered", REVIEW, "no approved protocol for this task")
            for name in report["unregistered"]
        ]
    coverage = Counter(
        one["outcome"] for task in report["tasks"].values() for one in task["checks"].values()
    )
    code = max((CODES[one.level] for one in found), default=0)
    findings = [one.__dict__ for one in sorted(set(found))]
    return {
        "findings": findings,
        "coverage": dict(sorted(coverage.items())),
        "code": code,
        "result": RESULTS[code],
    }


def to_text(report: dict) -> str:
    """Return the report as lines for a person."""
    lines = [f"chispa model-check {report['evidence']['path']}"]
    lines.append(f"  protocol {report['protocol']['path']} ({report['protocol']['sha256'][:12]})")
    if report["evidence"]["control"] is not None:
        lines.append(f"  {CONTROL}: seed {report['evidence']['control']}")
    for name, task in report["tasks"].items():
        lines.append(f"{name}:")
        for check, one in task["checks"].items():
            agreement = f" ({one['agreement']})" if one.get("agreement") else ""
            lines.append(f"  {check} {one['outcome']}{agreement}")
            lines += [f"    {text}" for text in [*one["failures"], *one["notes"]]]
    for area in AREAS[:5]:  # The areas with one outcome for each year.
        for year, one in report[area].items():
            lines.append(f"{area} {year}: {one['outcome']}")
            lines += [f"    {text}" for text in [*one["failures"], *one["notes"]]]
    lines.append("Coverage: " + ", ".join(f"{n} {o}" for o, n in report["coverage"].items()))
    differ = f"{len(report['performance'])} AUC values differ or are absent"
    lines.append(f"Performance against the approved: {differ}")
    lines.append(f"Findings: {len(report['findings'])}")
    lines += [
        f"  {one['level']} {one['area']} {one['path']}: {one['text']}" for one in report["findings"]
    ]
    return "\n".join([*lines, f"Result: {report['result']}"])
