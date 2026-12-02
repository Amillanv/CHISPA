"""The scientific acceptance of each task and each claim of a run, from the register of findings.

A check passes or fails within its declared scope. A scientific finding can be outside that scope:
the indirect dependency F1 of the confidence (Phase 4) passes M3 and M4. The owner approves a
register of the findings: a JSON file with its SHA-256. A finding that the register marks as an
established violation blocks the scientific acceptance of each task and claim that it names, and it
is a failure of the run (exit code 4). Each other finding of the register that names a task or a
claim of the run is a review (3). With no register, the acceptance is NOT CHECKED: a review. The
verifier never accepts: the owner does. An approved reference baseline is not a scientific
acceptance (`docs/method.md` 11.47).
"""

from pathlib import Path

from chispa.trust.model_check.model_protocol import FAIL, NOT_CHECKED, ProtocolError, read_fixed
from chispa.trust.raw_manifest import REVIEW, Finding

KINDS = ("SCIENTIFIC", "RULE", "MISSING", "UNSUPPORTED")
SECTIONS = ("severity",)  # A part with no fit: its year outcomes are its checks.
DATA_AREAS = ("outcomes", "inputs")  # The labels and the inputs of each task of the pool protocol.
BLOCKED, NOT_BLOCKED = "BLOCKED", "NOT BLOCKED"
NO_REGISTER = "not checked: no approved findings register: the scientific acceptance is not known"


def read_register(path: Path | None, sha256: str | None) -> dict | None:
    """Return the approved register of findings after a check of its form, or None with no file."""
    if (path is None) != (sha256 is None):
        raise ProtocolError("Give --findings and --findings-sha256 together.")
    if path is None:
        return None
    found = read_fixed(path, sha256, "findings")
    entries = found.get("findings")
    _need(found.get("version") == 1 and isinstance(entries, list), "give version 1 and findings.")
    named = all(isinstance(one, dict) and isinstance(one.get("id"), str) for one in entries)
    _need(named and all(one["id"] for one in entries), "each finding needs an id.")
    ids = [one["id"] for one in entries]
    _need(len(ids) == len(set(ids)), "each finding needs its own id.")
    for one in entries:
        where = one.get("id")
        _need(one.get("kind") in KINDS, f"{where}: the kind is one of {KINDS}.")
        _need(
            isinstance(one.get("established"), bool), f"{where}: give established: true or false."
        )
        scientific = not one["established"] or one["kind"] == "SCIENTIFIC"
        _need(scientific, f"{where}: only a scientific finding is an established violation.")
        for name in ("tasks", "claims"):
            names = one.get(name)
            listed = isinstance(names, list) and all(isinstance(item, str) for item in names)
            _need(listed, f"{where}: give the {name} as a list of names.")
        _need(bool(one.get("text")), f"{where}: give the text.")
    return found


def _need(condition: bool, message: str) -> None:
    if not condition:
        raise ProtocolError(f"The findings register is not valid: {message}")


def acceptance(report: dict, register: dict | None) -> dict:
    """Return the scientific acceptance of each task and each claim of a run. The outcomes and the
    inputs of the pool (T1, T2) are checks of each task of the run. A part with no fit (`SECTIONS`,
    the severity) is a task with its year outcomes. A negative control is not an evaluation: it gets
    no acceptance. With no register, each task and claim is NOT CHECKED. Each finding that names
    nothing of the run is listed."""
    found = {"register": None, "control": report["evidence"]["control"] is not None}
    found |= {"tasks": {}, "claims": {}, "violations": [], "open": [], "not_in_run": []}
    if found["control"]:
        return found
    data = {
        f"{area} {key}": one for area in DATA_AREAS for key, one in report.get(area, {}).items()
    }
    items = {"tasks": {name: task["checks"] | data for name, task in report["tasks"].items()}}
    items["tasks"] |= {name: report[name] for name in SECTIONS if report.get(name)}
    items["claims"] = {name: {"M9": one} for name, one in report["claims"].items()}
    if register is None:
        unknown = {"status": NOT_CHECKED, "reasons": [NO_REGISTER]}
        return found | {kind: dict.fromkeys(names, unknown) for kind, names in items.items()}
    found["register"] = {"path": register["path"], "sha256": register["sha256"]}
    for kind, outcomes in items.items():
        for name, checks in outcomes.items():
            found[kind][name] = _status(name, kind, checks, register["findings"])
    for one in register["findings"]:
        names = [name for kind in items for name in one[kind] if name in items[kind]]
        entry = {"id": one["id"], "kind": one["kind"], "names": names, "text": one["text"]}
        place = "violations" if one["established"] else "open"
        found[place if names else "not_in_run"].append(entry)
    return found


def _status(name: str, kind: str, checks: dict, findings: list[dict]) -> dict:
    """Return BLOCKED (a check fails, or an established violation names it), NOT CHECKED (a check
    did not run) or NOT BLOCKED, with the reasons."""
    named = [one for one in findings if name in one[kind]]
    blocking = [f"{one['id']}: an established violation" for one in named if one["established"]]
    failed = [f"{check} {FAIL}" for check, one in checks.items() if one["outcome"] == FAIL]
    missing = [
        f"{check} {NOT_CHECKED}" for check, one in checks.items() if one["outcome"] == NOT_CHECKED
    ]
    status = BLOCKED if blocking or failed else NOT_CHECKED if missing else NOT_BLOCKED
    others = [_open(one) for one in named if not one["established"]]
    return {"status": status, "reasons": blocking + failed + missing + others}


def _open(one: dict) -> str:
    return f"{one['id']}: an open {one['kind'].lower()} finding"


def findings(found: dict) -> list[Finding]:
    """Return a failure for each established violation of the run, a review for each other finding
    of the run, and a review with no register."""
    if found["control"]:
        return []
    if found["register"] is None:
        return [Finding("acceptance", "register", REVIEW, NO_REGISTER)]
    failures = [
        Finding("acceptance", one["id"], "fail", f"an established violation: {one['text']}")
        for one in found["violations"]
    ]
    reviews = [
        Finding("acceptance", one["id"], REVIEW, f"{_open(one)} of {', '.join(one['names'])}")
        for one in found["open"]
    ]
    return failures + reviews


def lines(found: dict) -> list[str]:
    """Return the acceptance as lines for a person."""
    if found["control"]:
        return ["Scientific acceptance: not applicable: a negative control is not an evaluation"]
    if found["register"] is None:
        return [f"Scientific acceptance: {NO_REGISTER}"]
    text = [
        f"Scientific acceptance (register {found['register']['sha256'][:12]}; the owner decides)"
    ]
    absent = ", ".join(one["id"] for one in found["not_in_run"])
    text += [f"  findings that name no task and no claim of this run: {absent}"] if absent else []
    for kind in ("tasks", "claims"):
        statuses = [one["status"] for one in found[kind].values()]
        counts = ", ".join(f"{statuses.count(one)} {one}" for one in sorted(set(statuses)))
        text.append(f"  {kind}: {counts}")
        text += [
            f"    {name}: {one['status']}: {'; '.join(one['reasons'])}"
            for name, one in found[kind].items()
            if one["reasons"]
        ]
    return text
