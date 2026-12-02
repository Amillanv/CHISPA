"""The check T7: the saved live answers (`answers/alert_answers.py`) and whether they are held out.

An answer file has the moment of an alert, the time when CHISPA made it, and the answer of each part
with the mark of the model file that made it. This check counts the files and their answers, the
answers made late (after the moment plus the limit of the protocol: a person did not have them at
the moment), the answers after the time of the test (no fit and no comparison read them), and, for
each part, the answers whose mark is the mark of the model file of now. An answer with another mark
tests an older model file, not the file of now. With no pool file of the rows after the time of the
test, no answer has a known outcome. `docs/method.md` 11.45 and 11.47 give the rules. It reads files
only, and it scores nothing: the scores of the answers are `chispa score`.
"""

import json
from collections import Counter
from datetime import datetime
from pathlib import Path

from chispa.trust.model_check.model_case import result
from chispa.trust.raw_manifest import read_bytes


def check(folder: Path, of_now: dict[str, str], pool: Path, spec: dict) -> dict:
    """Return the counts of the answer files of a folder (one folder for each year). `of_now`
    has the mark of the model file of now of each part."""
    seen_until, late_s = datetime.fromisoformat(spec["seen_until"]), spec["late_s"]
    counts, marks = Counter(), Counter()
    for path in sorted(folder.glob("*/*.json")):
        body = json.loads(read_bytes(path))
        if "parts" not in body:
            counts["files with no answer"] += 1
            continue
        moment, made = (datetime.fromisoformat(body[name]) for name in ("moment_at", "made_at"))
        counts["files with answers"] += 1
        counts["made late"] += (made - moment).total_seconds() > late_s
        counts["after the time of the test"] += moment >= seen_until
        for part, answer in body["parts"].items():
            if isinstance(answer, dict) and "model" in answer:
                marks[(part, answer["model"])] += 1
    for (part, mark), count in sorted(marks.items()):
        which = "the model file of now" if mark == of_now.get(part) else f"an older file ({mark})"
        counts[f"{part}: answers of {which}"] += count
    counts["files of rows with a known outcome"] = len(sorted(pool.glob("*_after.csv")))
    notes = [f"{name}: {count}" for name, count in sorted(counts.items())]
    return result([], notes) | {"counts": dict(counts)}
