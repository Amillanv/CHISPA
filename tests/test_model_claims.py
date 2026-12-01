"""Tests of the claim check M9 of `chispa model-check`: each published number against its table cell
and against the second value of the run."""

from chispa.trust import model_claims
from chispa.trust.model_protocol import FAIL, NOT_CHECKED, PASS

TEXT = """In one year, that ratio is from 0.70 to 1.32. The merge found
13 744 of 60 952 detections. The level had 0.5851."""


def cell(number: str, column: str) -> dict:
    return {"number": number, "table": "2024/t.csv", "key": {"name": "a"}, "column": column}


def run(tmp_path, claims: list[dict], second: dict) -> dict:
    (tmp_path / "docs").mkdir(exist_ok=True)
    (tmp_path / "docs" / "method.md").write_text(TEXT)
    (tmp_path / "2024").mkdir(exist_ok=True)
    (tmp_path / "2024" / "t.csv").write_text(
        "name,low,high,count,level\na,0.6999,1.3201,13744,0.5852\n"
    )
    return model_claims.check(claims, tmp_path, tmp_path, second)


def key(column: str) -> tuple:
    return ("2024/t.csv", (("name", "a"),), column)


def test_each_outcome_of_a_claim(tmp_path):
    ratio = {"id": "ratio", "document": "docs/method.md", "text": "that ratio is from 0.70 to 1.32"}
    ratio["cells"] = [cell("0.70", "low"), cell("1.32", "high")]
    count = {"id": "count", "document": "docs/method.md", "text": "found 13 744 of 60 952"}
    count["cells"] = [cell("13 744", "count")]
    level = {"id": "level", "document": "docs/method.md", "text": "The level had 0.5851."}
    level["cells"] = [cell("0.5851", "level")]
    old = {
        "id": "old",
        "document": "docs/method.md",
        "text": "a sentence that is gone",
        "cells": [],
    }
    second = {key("low"): 0.69994, key("high"): 1.3201}  # No second value of the count.
    found = run(tmp_path, [ratio, count, level, old], second)
    # 0.6999 at two decimals is 0.70: the cell and the second value give the claim.
    assert (found["ratio"]["claim"], found["ratio"]["outcome"]) == ("AGREES", PASS)
    assert (found["count"]["claim"], found["count"]["outcome"]) == ("NO SECOND VALUE", NOT_CHECKED)
    assert (found["level"]["claim"], found["level"]["outcome"]) == ("DIFFERS", FAIL)
    assert found["level"]["failures"] == [
        "2024/t.csv level: the table has 0.5852, the claim 0.5851"
    ]
    assert (found["old"]["claim"], found["old"]["outcome"]) == ("NOT IN THE DOCUMENT", FAIL)


def test_a_second_value_that_differs_is_a_failure(tmp_path):
    ratio = {"id": "ratio", "document": "docs/method.md", "text": "that ratio is from 0.70 to 1.32"}
    ratio["cells"] = [cell("0.70", "low")]
    found = run(tmp_path, [ratio], {key("low"): 0.71})
    assert found["ratio"]["claim"] == "DIFFERS"
    assert found["ratio"]["failures"] == [
        "2024/t.csv low: the second value is 0.71, the claim 0.70"
    ]


def test_a_claim_with_no_cell_is_not_checked(tmp_path):
    claim = {"id": "level", "document": "docs/method.md", "text": "The level had 0.5851."}
    found = run(tmp_path, [claim | {"cells": []}], {})
    assert (found["level"]["claim"], found["level"]["outcome"]) == ("NO SECOND VALUE", NOT_CHECKED)
