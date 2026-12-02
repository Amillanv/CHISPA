"""Tests of the evidence of the growth forecast: the pool of fronts that it writes, its digest of
the training rows and its negative control agree with what `chispa model-check` reads and makes."""

import numpy as np

from chispa.evaluation.forecast import forecast_evidence
from chispa.trust import model_rows

NAN = float("nan")


def case(seed: int, rows: int, wind: bool = False) -> dict:
    random = np.random.default_rng(seed)
    found = {"x": random.random((rows, 2)), "y": (random.random(rows) < 0.5).astype(float)}
    found["x"][0, 1] = NAN  # The trees read a missing input.
    found |= {"names": ["a", "b_s" if wind else "b"], "small": random.random(rows) < 0.3}
    found["persistence"] = random.random(rows)
    return found | ({"wind": random.random(rows)} if wind else {})


def cases() -> dict:
    return {
        year: {("new_ground", 12): case(year, 5), ("sector", 12): case(year + 1, 8, wind=True)}
        for year in (2019, 2020, 2021)
    }


def test_the_pool_of_fronts_gives_the_digest_of_the_training_rows(tmp_path):
    found = cases()
    digests = forecast_evidence.write_pool(tmp_path / "fronts", found)
    assert sorted(digests) == ["2019.csv", "2020.csv", "2021.csv"]
    pool, read = model_rows.read_pool(tmp_path / "fronts", [2019, 2020, 2021])
    assert read == digests
    # The training rows of the fold of 2021: each row of 2019 and 2020.
    mask = model_rows.of_years(pool, [2019, 2020])
    keys = model_rows.keys(pool, mask, list(forecast_evidence.KEY))
    record = forecast_evidence.training_rows(found, (2019, 2020))
    assert (record["rows"], record["sha256"]) == (26, model_rows.digest(keys))
    # A missing input stays missing; a column of a different question is empty.
    first = np.flatnonzero((pool["year"] == 2019) & (pool["question"] == 0))[0]
    assert np.isnan(pool["b"][first]) and np.isnan(pool["b_s"][first])


def test_the_control_of_the_forecast_is_the_control_that_the_check_makes(tmp_path):
    found = cases()
    forecast_evidence.write_pool(tmp_path / "fronts", found)
    pool, _ = model_rows.read_pool(tmp_path / "fronts", [2019, 2020, 2021])
    mine = forecast_evidence.controlled(found, 7)
    theirs = model_rows.controlled(pool, 7, ["y"], ["year", "question", "hours"])
    for year, of_year in mine.items():
        for (question, hours), one in of_year.items():
            code = 0 if question == "new_ground" else 2
            at = (pool["year"] == year) & (pool["question"] == code) & (pool["hours"] == hours)
            assert np.array_equal(theirs["y"][at], one["y"])
