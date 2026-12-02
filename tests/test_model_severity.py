"""Tests of the check T4 of `chispa model-check`: the points of the severity again from the facts,
and the tables `severity`, `severity_rank` and `severity_inputs` again (`docs/method.md` 11.14 and
11.47). The rows of the alerts are synthetic: a unit test only."""

import argparse
import csv
import hashlib
import json

import numpy as np
import pytest
from scipy import stats

from chispa import config
from chispa.evaluation.checks import severity as severity_check
from chispa.evaluation.checks import severity_evidence
from chispa.evaluation.report import write_tables
from chispa.parts import severity
from chispa.trust.independent import scores
from chispa.trust.independent.severity import points
from chispa.trust.model_check import model_areas, model_severity
from chispa.trust.model_check.model_protocol import EXACT, FAIL, NOT_CHECKED, PASS

STEPS = ("SEVERITY_POWER_STEPS_MW", "SEVERITY_EXTENT_STEPS_KM", "SEVERITY_ADVANCE_STEPS_M")
RULES = {
    "parts": ["power", "extent", "advance", "cover", "people", "land"],
    "steps": {
        name: {"fact": name, "steps": [10.0, 20.0, 30.0], "points": 15}
        for name in ("power", "extent", "advance", "people")
    },
    "cover": {"forest": 20, "water": 0},
    "land": {"facts": ["a_km", "b_km"], "inside": 15, "near": 8, "near_km": 5.0},
}


def section(years: tuple = (2023, 2024)) -> dict:
    """Return a section `severity` with the values of `config.py`, as the frozen protocol has it."""
    facts = {"power": "max_frp_mw", "extent": "extent_km", "advance": "advance_m"}
    labels = {"power": "fire power, MW", "extent": "extent, km", "advance": "advance, m"}
    steps = {
        part: {"fact": facts[part], "steps": list(getattr(config, name)), "input": labels[part]}
        | {"points": getattr(config, f"SEVERITY_{part.upper()}_POINTS")}
        for part, name in zip(facts, STEPS, strict=True)
    }
    steps["people"] = {"fact": "people_near", "steps": list(config.SEVERITY_PEOPLE_STEPS)}
    steps["people"]["points"] = config.SEVERITY_PEOPLE_POINTS
    land = {"facts": ["protected_km", "indigenous_km"], "near_km": config.SEVERITY_NEAR_KM}
    land |= {"inside": config.SEVERITY_LAND_POINTS, "near": config.SEVERITY_LAND_NEAR_POINTS}
    limits = config.SEVERITY_SCORE_CLASSES
    classes = [
        [low, high, f"{low:g} to {min(high, 100):g}"]
        for low, high in zip(limits[:-1], limits[1:], strict=True)
    ]
    tables = {
        "severity": ["alerts", "alerts_matched", "matched_share", "area_ha_median", "area_ha_p90"],
        "severity_rank": ["alerts", "rank_correlation", "alerts_matched", "match_separation"],
        "severity_inputs": ["alerts", "alerts_with_a_value", "p50", "p75", "p90"],
    }
    tables["severity"] += ["detected_after", "days_after_median", "days_after_p90"]
    tables["severity_rank"].append("rank_correlation_matched")
    keys = {"severity": ["severity"], "severity_rank": ["measure"], "severity_inputs": ["input"]}
    found = {"years": list(years), "development_year": years[0], "parts": RULES["parts"]}
    found |= {"steps": steps, "measured": list(facts), "cover": config.SEVERITY_COVER_POINTS}
    found |= {"land": land, "classes": classes, "measures": list(severity_check.BASELINES)}
    found |= {"outcome": "area_ha", "after": "days_after", "percentiles": [50, 75, 90]}
    found |= {"decimals": {"share": 4, "percentile": 2, "rank": 4}, "tolerance": 1e-9}
    found["tables"] = {name: {"key": keys[name], "columns": tables[name]} for name in tables}
    return found


def alerts(seed: int, count: int) -> list[dict]:
    """Return the facts and the outcome of some synthetic alerts."""
    random, groups = np.random.default_rng(seed), [*config.SEVERITY_COVER_POINTS, None]
    rows = []
    for at in range(count):
        row = {"alert": 1000 + at, "detections": int(random.integers(1, 60))}
        row["max_frp_mw"] = None if random.random() < 0.05 else float(random.gamma(2, 40))
        row["extent_km"] = 0.0 if random.random() < 0.3 else float(random.gamma(2, 3))
        row["advance_m"] = float(random.gamma(3, 700)) if random.random() < 0.2 else None
        row["cover"] = groups[int(random.integers(len(groups)))]
        row["people_near"] = float(random.choice([0, 5, 10, 50, 100, 500, 1000, 3000]))
        row["protected_km"] = float(random.choice([0.0, 2.0, 5.5, 40.0, 80.0]))
        row["indigenous_km"] = float(random.choice([4.9, 5.0, 30.0, 60.0]))
        row["area_ha"] = float(random.gamma(1, 500) + 1) if random.random() < 0.4 else 0.0
        row["days_after"] = float(random.normal(1, 2))
        rows.append(row)
    return rows


@pytest.fixture
def world(tmp_path, monkeypatch) -> dict:
    """Make the published tables with the code of CHISPA, and the evidence of each year."""
    rows = {2023: alerts(1, 300), 2024: alerts(2, 250)}
    inputs = severity_check.inputs_table(rows[2023])
    for name, row in zip(STEPS, inputs, strict=True):  # The steps of the development year.
        monkeypatch.setattr(config, name, (row["p50"], row["p75"], row["p90"]))
    store = tmp_path / "chispa.sqlite"
    store.write_bytes(b"a store")
    monkeypatch.setattr(config, "STORE_PATH", store)
    monkeypatch.setattr(severity_check, "year_rows", lambda year, *_: rows[year])
    for year, found in rows.items():
        for row in found:
            row["severity"] = severity.score(row)[0]
        tables = {"severity": severity_check.score_table(found)}
        tables["severity_rank"] = severity_check.rank_table(found)
        if year == 2023:
            tables["severity_inputs"] = inputs
        write_tables(tables, year, tmp_path / "results")
        severity_evidence.run(year, tmp_path / "severity")
    data = {"sources": {"store": hashlib.sha256(b"a store").hexdigest() + " (a copy)"}}
    return {"folder": tmp_path / "severity", "results": tmp_path / "results", "data": data}


def edit_rows(folder, year: int, change, head: bool = True) -> None:
    """Change the rows of a year, and give the head the new SHA-256 if `head`."""
    path = folder / f"{year}.csv"
    with path.open(newline="") as file:
        rows = list(csv.DictReader(file))
    change(rows)
    with path.open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    if head:
        body = json.loads((folder / f"{year}.json").read_text())
        body["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        (folder / f"{year}.json").write_text(json.dumps(body))


def test_the_points_of_a_paper_case():
    facts = {"power": 20.0, "extent": 9.99, "advance": None, "people": 30.0, "cover": "forest"}
    found = points(facts | {"a_km": 5.0, "b_km": 7.0}, RULES)
    # 20 reaches two of three steps; 9.99 reaches none; no value gets no points.
    assert found == {
        "power": 15 * 2 / 3,
        "extent": 0.0,
        "advance": 0.0,
        "cover": 20.0,
        "people": 15.0,
        "land": 8.0,
    }
    assert points(facts | {"a_km": 9.0, "b_km": 0.0}, RULES)["land"] == 15.0
    assert points(facts | {"a_km": 5.001, "b_km": 7.0}, RULES)["land"] == 0.0
    assert points(facts | {"cover": None, "a_km": 9, "b_km": 9}, RULES)["cover"] == 0.0
    assert points(facts | {"cover": "farm", "a_km": 9, "b_km": 9}, RULES)["cover"] == 0.0


def test_the_rank_correlation_of_a_paper_case():
    # Mid-ranks 1.5, 1.5, 3 and 1, 2, 3: the correlation is 1.5 / 3 ** 0.5.
    assert scores.rank_correlation(np.array([1, 1, 2]), np.array([1, 2, 3])) == pytest.approx(
        0.75**0.5
    )
    assert scores.rank_correlation(np.array([4, 4, 4]), np.array([1, 2, 3])) is None
    random = np.random.default_rng(3)
    values, amounts = random.integers(0, 9, 200), random.gamma(1, 5, 200)
    assert scores.rank_correlation(values, amounts) == pytest.approx(
        stats.spearmanr(values, amounts).statistic, abs=1e-12
    )


def test_the_second_points_and_tables_agree_with_the_code(world):
    found = model_severity.check(world["folder"], world["results"], section(), world["data"])
    for year, alerts_of_year in (("2023", 300), ("2024", 250)):
        assert found[year]["outcome"] == PASS, found[year]["failures"]
        assert found[year]["agreement"] == EXACT
        assert found[year]["notes"][0].startswith(f"{alerts_of_year} alerts; made by the code")
    assert sorted(found["2023"]["rows"]) == ["severity", "severity_inputs", "severity_rank"]
    assert sorted(found["2024"]["rows"]) == ["severity", "severity_rank"]


def test_a_changed_point_of_the_code_fails(world):
    def change(rows):
        rows[0]["points_power"] = repr(float(rows[0]["points_power"]) + 1)

    edit_rows(world["folder"], 2024, change)
    found = model_severity.check(world["folder"], world["results"], section(), world["data"])
    assert found["2024"]["outcome"] == FAIL
    assert found["2024"]["failures"][0] == "1 of 250 alerts: the second points differ"
    assert found["2023"]["outcome"] == PASS


def test_rows_that_are_not_the_file_of_their_head_fail(world):
    edit_rows(world["folder"], 2024, lambda rows: rows.pop(), head=False)
    found = model_severity.check(world["folder"], world["results"], section(), world["data"])
    assert "2024.csv is not the file that its head names" in found["2024"]["failures"]


def test_a_changed_published_cell_fails(world):
    path = world["results"] / "2024" / "severity_rank.csv"
    lines = path.read_text().splitlines()
    cells = lines[2].split(",")  # The row of the number of detections.
    cells[2] = repr(round(float(cells[2]) + 0.0001, 4))
    path.write_text("\n".join([*lines[:2], ",".join(cells), *lines[3:]]) + "\n")
    found = model_severity.check(world["folder"], world["results"], section(), world["data"])
    assert found["2024"]["outcome"] == FAIL
    assert found["2024"]["failures"][0].startswith("severity_rank ('detections',) rank_correlation")


def test_steps_that_are_not_the_percentiles_of_the_development_year_fail(world):
    rules = section()
    rules["steps"]["extent"]["steps"][0] += 0.01
    found = model_severity.check(world["folder"], world["results"], rules, world["data"])
    assert any(text.startswith("the steps of extent are") for text in found["2023"]["failures"])


def test_the_store_and_the_absent_rows(world):
    found = model_severity.check(world["folder"], world["results"], section(), None)
    assert (
        "not checked: the store of the rows needs an approved data baseline"
        in (found["2023"]["notes"])
    )
    other = {"sources": {"store": "b" * 64}}
    found = model_severity.check(world["folder"], world["results"], section(), other)
    assert found["2024"]["failures"][0].startswith("the store ")
    found = model_severity.check(
        world["folder"], world["results"], section((2023, 2024, 2025)), world["data"]
    )
    assert found["2025"]["outcome"] == NOT_CHECKED


def test_the_area_of_the_command_and_its_second_cells(world):
    protocol = {"severity": section(), "years": {"fit": [2023]}, "results": {}}
    chosen = argparse.Namespace(severity=None, results=world["results"])
    assert model_areas.severity_area(protocol, chosen, None)["all"]["outcome"] == NOT_CHECKED
    chosen.severity = world["folder"]
    report = {"tasks": {}, "results": {}, "recount": {}}
    report["severity"] = model_areas.severity_area(protocol, chosen, world["data"])
    second = model_areas.second_cells(report, protocol)
    place = ("2024/severity_rank.csv", (("measure", "detections"),), "rank_correlation")
    published = (world["results"] / "2024" / "severity_rank.csv").read_text().splitlines()[2]
    assert second[place] == float(published.split(",")[2])
