"""Tests of the claim check M9 of `chispa model-check`: each published number against its table cell
and against the second value of the run."""

from chispa.trust.model_check import model_claims
from chispa.trust.model_check.model_protocol import FAIL, NOT_CHECKED, PASS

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


def test_a_number_that_is_the_sum_of_some_rows(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "method.md").write_text("Of 404 alerts, 357 matched.")
    (tmp_path / "2024").mkdir()
    (tmp_path / "2024" / "s.csv").write_text("class,alerts,matched\nb,388,342\nc,16,15\n")
    rows = [{"class": "b"}, {"class": "c"}]
    cells = [{"number": "404", "table": "2024/s.csv", "keys": rows, "column": "alerts"}]
    cells.append({"number": "357", "table": "2024/s.csv", "keys": rows, "column": "matched"})
    claim = {"id": "sum", "document": "docs/method.md", "text": "Of 404 alerts, 357 matched."}
    place = {name: ("2024/s.csv", (("class", name),), "matched") for name in ("b", "c")}
    second = {
        ("2024/s.csv", (("class", name),), "alerts"): n for name, n in (("b", 388), ("c", 16))
    }
    found = model_claims.check([claim | {"cells": cells}], tmp_path, tmp_path, second)
    # The register gives 357 = 342 + 15, but this run has no second value of `matched`.
    assert found["sum"]["claim"] == "NO SECOND VALUE"
    second |= {place["b"]: 342, place["c"]: 15}
    found = model_claims.check([claim | {"cells": cells}], tmp_path, tmp_path, second)
    assert (found["sum"]["claim"], found["sum"]["outcome"]) == ("AGREES", PASS)
    second[place["c"]] = 14
    found = model_claims.check([claim | {"cells": cells}], tmp_path, tmp_path, second)
    assert found["sum"]["failures"] == [
        "2024/s.csv matched: the second value is 356.0, the claim 357"
    ]
    cells[1]["keys"] = [*rows, {"class": "d"}]  # A row that the table does not have.
    found = model_claims.check([claim | {"cells": cells}], tmp_path, tmp_path, second)
    assert found["sum"]["failures"][0] == "2024/s.csv matched: the table has None, the claim 357"


def test_a_number_that_is_the_sum_of_some_columns(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "method.md").write_text("A person said burned for 22 of 50.")
    (tmp_path / "2024").mkdir()
    (tmp_path / "2024" / "s.csv").write_text("group,burned,not_burned,cannot_tell\nu,22,28,9\n")
    both = {"number": "50", "table": "2024/s.csv", "key": {"group": "u"}}
    cells = [both | {"columns": ["burned", "not_burned"]}]
    cells.append({"number": "22", "table": "2024/s.csv", "key": {"group": "u"}, "column": "burned"})
    claim = {"id": "person", "document": "docs/method.md", "text": "burned for 22 of 50."}
    second = {
        ("2024/s.csv", (("group", "u"),), name): n
        for name, n in (("burned", 22), ("not_burned", 28))
    }
    found = model_claims.check([claim | {"cells": cells}], tmp_path, tmp_path, second)
    assert (found["person"]["claim"], found["person"]["outcome"]) == ("AGREES", PASS)
    cells[0]["columns"].append("cannot_tell")  # 59: not the number of the claim.
    found = model_claims.check([claim | {"cells": cells}], tmp_path, tmp_path, second)
    assert found["person"]["failures"][0] == (
        "2024/s.csv burned+not_burned+cannot_tell: the table has 59.0, the claim 50"
    )
