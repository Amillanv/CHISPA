"""Severity: one number for an event, from its facts.

A brigade with few people must know which alert to go to first. The severity puts together
what the fire does (power, extent, advance), what it burns (land cover) and what is near it
(people, protected land, indigenous land). `alert_inputs.facts` gives those facts. The
severity is a sum of points with fixed rules, thus a person can calculate it again from the
facts. It is a heuristic, not a measure of damage: it has no fit and no question with an
outcome, and the owner keeps it as it is (2026-11-29). The event record gives it for an event
as it is now, and the answer file of an alert has it for each of the two moments.
"""

from chispa import config

NAME = "severity"


def step_points(value: float | None, steps: tuple | None, points: float) -> float:
    """Return the points of a value: an equal part of the points for each step that it reaches."""
    if value is None or steps is None:
        return 0.0
    return points * sum(value >= step for step in steps) / len(steps)


def score(found: dict) -> tuple[float, dict[str, float]]:
    """Return the severity of an event from its facts, and the points of each part."""
    land_km = min(found["indigenous_km"], found["protected_km"])
    if land_km == 0:
        land = config.SEVERITY_LAND_POINTS
    else:
        land = config.SEVERITY_LAND_NEAR_POINTS if land_km <= config.SEVERITY_NEAR_KM else 0
    parts = {
        "power": step_points(
            found["max_frp_mw"], config.SEVERITY_POWER_STEPS_MW, config.SEVERITY_POWER_POINTS
        ),
        "extent": step_points(
            found["extent_km"], config.SEVERITY_EXTENT_STEPS_KM, config.SEVERITY_EXTENT_POINTS
        ),
        "advance": step_points(
            found["advance_m"], config.SEVERITY_ADVANCE_STEPS_M, config.SEVERITY_ADVANCE_POINTS
        ),
        "cover": float(config.SEVERITY_COVER_POINTS.get(found["cover"], 0)),
        "people": step_points(
            found["people_near"], config.SEVERITY_PEOPLE_STEPS, config.SEVERITY_PEOPLE_POINTS
        ),
        "land": float(land),
    }
    return sum(parts.values()), parts


def answer(row: dict) -> dict:
    """Return the severity of one alert at one moment, from the facts of its row."""
    value, parts = score(row["facts"])
    points = {name: round(found, 1) for name, found in parts.items()}
    return {"value": round(value, 1), "points": points}
