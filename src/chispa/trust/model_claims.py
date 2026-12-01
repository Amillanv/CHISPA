"""The check M9: each published claim against its table cell and against the second value.

A claim register is a JSON file that the owner approves with its SHA-256 (`docs/method.md` 11.47).
Each claim names a document, a sentence of it, and for each number of the sentence its table cell:
the table file of a year, the values of the key columns of the row, and the column. The check does a
check that the sentence is in the document (with any spaces), that the number is in the sentence,
that the cell gives the number at the decimals of the document, and that the second value of this
run gives it too.

The outcome of a claim: AGREES (each cell and each second value give each number), DIFFERS (a cell
or a second value gives another number: a failure), NOT IN THE DOCUMENT (a failure: the register is
old), or NO SECOND VALUE (the cells give the numbers, but no second implementation gives them: NOT
CHECKED).
"""

import csv
import re
from pathlib import Path

from chispa.trust.model_protocol import FAIL, NOT_CHECKED, PASS, read_fixed

AGREES, DIFFERS = "AGREES", "DIFFERS"
NOT_IN_DOCUMENT, NO_SECOND = "NOT IN THE DOCUMENT", "NO SECOND VALUE"
LEVEL = {AGREES: PASS, DIFFERS: FAIL, NOT_IN_DOCUMENT: FAIL, NO_SECOND: NOT_CHECKED}


def read_register(path: Path, sha256: str) -> list[dict]:
    """Return the claims of an approved register."""
    return read_fixed(path, sha256, "claims")["claims"]


def check(claims: list[dict], documents: Path, results: Path, second: dict) -> dict:
    """Return the outcome of each claim. `second` gives the second value of a cell by
    (table, key, column), from this run; a cell with no second implementation is absent."""
    texts, tables, found = {}, {}, {}
    for claim in claims:
        name = claim["document"]
        if name not in texts:
            texts[name] = " ".join((documents / name).read_text().split())
        found[claim["id"]] = _claim(claim, texts[name], (results, tables), second)
    return found


def _claim(claim: dict, text: str, tables: tuple, second: dict) -> dict:
    sentence = " ".join(claim["text"].split())
    if sentence not in text:
        return _outcome(NOT_IN_DOCUMENT, [f"the document has no sentence '{sentence[:60]}...'"])
    if not claim["cells"]:
        return _outcome(NO_SECOND, ["not checked: the register gives no cell of this claim"])
    problems, without = [], 0
    for cell in claim["cells"]:
        wanted = cell.get("number", cell.get("text"))
        if not re.search(rf"(?<![\w.]){re.escape(wanted)}(?![\w])", sentence):
            problems.append(f"the number {wanted} is not in the sentence")
            continue
        key = (cell["table"], tuple(sorted(cell["key"].items())), cell["column"])
        published = _cell(tables, cell)
        if not _gives(published, wanted):
            problems.append(
                f"{cell['table']} {cell['column']}: the table has {published}, the claim {wanted}"
            )
        if key not in second:
            without += 1
        elif not _gives(second[key], wanted):
            text = f"{cell['table']} {cell['column']}: the second value is {second[key]}"
            problems.append(f"{text}, the claim {wanted}")
    if problems:
        return _outcome(DIFFERS, problems)
    return _outcome(
        NO_SECOND if without else AGREES,
        [f"{without} cells have no second value"] if without else [],
    )


def _outcome(kind: str, notes: list[str]) -> dict:
    failures = notes if LEVEL[kind] == FAIL else []
    return {
        "outcome": LEVEL[kind],
        "claim": kind,
        "failures": failures,
        "notes": [] if failures else notes,
        "agreement": None,
    }


def _cell(tables: tuple, cell: dict) -> str | None:
    """Return the text of one cell of a published table, or None if the row is absent."""
    folder, cache = tables
    if cell["table"] not in cache:
        with (folder / cell["table"]).open(newline="") as file:
            cache[cell["table"]] = list(csv.DictReader(file))
    rows = [
        row for row in cache[cell["table"]] if all(row.get(k) == v for k, v in cell["key"].items())
    ]
    return rows[0].get(cell["column"]) if len(rows) == 1 else None


def _gives(value: object, wanted: str) -> bool:
    """Return True if a value, at the decimals of the claim, is the number of the claim (or the
    same text)."""
    if value is None or value == "":
        return False
    try:
        decimals = len(wanted.split(".")[1]) if "." in wanted else 0
        return round(float(value), decimals) == float("".join(wanted.split()))
    except ValueError:
        return str(value) == wanted
