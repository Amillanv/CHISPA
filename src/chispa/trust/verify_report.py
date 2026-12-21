"""The report of `chispa verify`: the summary of the checks, and the text for a person.

A check has one status: it ran, it did not run, it is not in the mode of the run, or it is not
selected. The summary counts the established findings that the run found, those that are absent,
and the new findings. The last lines of the text have a fixed form: a program can read them.
"""

from chispa.trust.known import ABSENT
from chispa.trust.raw_manifest import FAIL, REVIEW

RAN, NOT_RUN = "ran", "did not run"
NOT_IN_MODE, NOT_SELECTED = "not in this mode", "not selected"


def summary(checks: dict[str, dict], partial: list[str], sealed: int, late: list[str]) -> dict:
    """Return the counts of the findings, the checks of each status, the exit code and its text.
    A check that did not run gives 3 or more. `partial` has each part of a check that ran which
    the mode omits. `sealed` is the code of the verdict of the seal, and `late` names its second
    examination if that gave no verdict: it counts as a check that did not run."""
    done = [one for one in checks.values() if one["status"] == RAN]
    names = {
        status: sorted(name for name, one in checks.items() if one["status"] == status)
        for status in (NOT_RUN, NOT_IN_MODE, NOT_SELECTED)
    }
    names[NOT_IN_MODE] = sorted([*names[NOT_IN_MODE], *partial])
    names[NOT_RUN] = sorted([*names[NOT_RUN], *late])
    counts = {key: sum(one["known"][key] for one in done) for key in ("found", "absent")}
    # The review of an established finding that is absent is not a new finding of the copy.
    counts["new"] = sum(one["known"]["unexpected"] for one in done) - counts["absent"]
    code = max([sealed, 3 if names[NOT_RUN] else 0, *(one["code"] for one in done)])
    return {"findings": counts, "statuses": names, "code": code, "result": RESULTS[code]}


RESULTS = {
    0: "PASS: the owner approved the reference, and each check of the run passed.",
    3: "INCOMPLETE: no failure, but a check did not run or a person must examine a finding.",
    4: "FAIL: a check found a failure.",
}


def _after(sealed: dict) -> list[str]:
    """The line of the second verdict of the seal, if it is not a PASS."""
    after = sealed.get("after")
    if after is None or after["verdict"] == "PASS":
        return []
    return [f"Seal after the checks: {after['verdict']}: {after['lines'][0]}"]


def _identity(found: dict | None) -> list[str]:
    """The lines of the identity of the copy: its source files and its data files against the
    names of the release. A difference is a fact for a person, not a finding."""
    if found is None:
        return []
    lines = _source("Source", found["source"], True)
    if "subject" in found:  # The code of a subject does not run: it cannot change the verifier.
        lines += _source("Source of the subject", found["subject"], False)
    files = found["data"]
    other = [f"{name} {state}" for name, state in files.items() if state != "same"]
    same = len(files) - len(other)
    if files:
        lines.append(
            f"Data: {same} of {len(files)} files are those of the release"
            + (f"; {', '.join(other)}" if other else "")
            + "."
        )
    return lines


def _source(label: str, source: dict, runs: bool) -> list[str]:
    """The lines of one set of source files against the names of the release. `runs`: these
    are the files of the code that runs, thus a difference in the verifier has its own line."""
    if source["status"] != "read":
        lines = [f"{label}: not compared: {source['reason']}"]
        text = "  NOT AUTHORITATIVE: the files of the verifier are not compared with a release."
        return [*lines, text] if runs else lines
    counts = ", ".join(f"{len(source[kind])} {kind}" for kind in ("differs", "absent", "new"))
    text = f"{label}: {source['same']} of {source['files']} files are those of the release"
    lines = [f"{text} (commit {source['commit']}): {counts}."]
    if runs and source["verifier"]:
        names = ", ".join(source["verifier"])
        lines.append(
            f"  NOT AUTHORITATIVE: files of the verifier are not those of the release: {names}"
        )
    return lines


def to_text(report: dict) -> str:
    """Return the report as lines for a person. The last lines have a fixed form."""
    seal, counts = report["reference"], report["findings"]
    lines = [
        f"chispa verify: {report['mode']} mode. It changes no file of the copy.",
        *([f"Subject: {report['subject']}. Its code does not run."] if report["subject"] else []),
        f"Reference: {seal['path']}, release {seal['release']}. Anchor: {seal['anchor']}.",
        f"Seal: {seal['seal']['verdict']}: {seal['seal']['lines'][0]}",
        *_after(seal["seal"]),
    ]
    lines += _identity(report["identity"])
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
