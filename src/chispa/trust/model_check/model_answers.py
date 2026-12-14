"""The check T7: the saved live answers (`answers/alert_answers.py`) and whether they are held out.

An answer file has the moment of an alert, the time when CHISPA made it, and the answer of each part
with the mark of the model file that made it. This check counts the files and their answers, the
answers made late (after the moment plus the limit of the protocol: a person did not have them at
the moment), the answers of alerts that started after the time of the test (method 7.4 rule 2: the
alerts from that day; no fit and no comparison read them), and, for
each part, the answers whose mark is the mark of the model file of now. An answer with another mark
tests an older model file, not the file of now. With no pool file of the rows after the time of the
test, no answer has a known outcome. An answer file is held out if its alert started after the time
of the test and at or before the moment, CHISPA made it at or after its moment and in time, and each
of its answers has a value of its part and the mark of the model file of now of a known part. A part
with no answer (None) is no answer. T7
counts and classifies: it compares no value, thus its outcome is
NOT CHECKED, never a pass. The scores of the answers (`chispa score`) have no second implementation
here. `docs/method.md` 11.45 and 11.47 give the rules. It reads files only.
"""

import json
from collections import Counter
from datetime import datetime
from pathlib import Path

from chispa.trust.model_check.model_case import not_checked
from chispa.trust.raw_manifest import read_bytes

HELD_OUT = "answer files held out: alert after the time of the test, made in time, files of now"
KNOWN = "pool files with a row of a known outcome"


def check(folder: Path, of_now: dict[str, str], pool: Path, spec: dict) -> dict:
    """Return the counts of the answer files of a folder (one folder for each year). `of_now`
    has the mark of the model file of now of each part."""
    counts, marks = Counter(), Counter()
    for path in sorted(folder.glob("*/*.json")):
        body = json.loads(read_bytes(path))
        if "parts" not in body:
            counts["files with no answer"] += 1
            continue
        counts["files with answers"] += 1
        in_time = _times(body, spec, counts)
        answers = {part: one for part, one in body["parts"].items() if one is not None}
        # A valid answer is a record with a value of its part, not only the mark of a file.
        valid = all(isinstance(one, dict) and set(one) - {"model"} for one in answers.values())
        counts["files with an answer that is not valid"] += not valid
        for part, answer in answers.items():
            if isinstance(answer, dict) and "model" in answer:
                marks[(part, answer["model"])] += 1
        counts[HELD_OUT] += in_time and valid and _of_files_now(answers, of_now)
    for (part, mark), count in sorted(marks.items()):
        which = "the model file of now" if mark == of_now.get(part) else f"an older file ({mark})"
        counts[f"{part}: answers of {which}"] += count
    counts[KNOWN] = sum(_rows(path) > 0 for path in sorted(pool.glob("*_after.csv")))
    reason = f"not checked: T7 compares no value: {counts[HELD_OUT]} {HELD_OUT}, {counts[KNOWN]}"
    return not_checked(f"{reason} {KNOWN}") | {"counts": dict(counts)}


def _times(body: dict, spec: dict, counts: Counter) -> bool:
    """Count the times of an answer file, and return True if they permit a held-out answer: the
    alert started after the time of the test and at or before the moment, and CHISPA made the
    answer at or after the moment and in time."""
    moment, made = (datetime.fromisoformat(body[name]) for name in ("moment_at", "made_at"))
    started = body.get("first_available_at")
    start = datetime.fromisoformat(started) if started is not None else None
    delay = (made - moment).total_seconds()
    after = start is not None and start >= datetime.fromisoformat(spec["seen_until"])
    in_order = start is not None and start <= moment
    counts["made late"] += delay > spec["late_s"]
    counts["made before its moment"] += delay < 0
    counts["alerts that started after the time of the test"] += after
    counts["files with the start of the alert after the moment"] += (
        start is not None and not in_order
    )
    return 0 <= delay <= spec["late_s"] and after and in_order


def _rows(path: Path) -> int:
    """Return the number of rows of a CSV file after its header."""
    return max(len([line for line in read_bytes(path).splitlines() if line.strip()]) - 1, 0)


def _of_files_now(answers: dict, of_now: dict[str, str]) -> bool:
    """Return True if each answer of a file has the mark of the model file of now of its part."""
    marks = [(of_now.get(part), one.get("model")) for part, one in answers.items()]
    return bool(marks) and all(now is not None and now == mark for now, mark in marks)
