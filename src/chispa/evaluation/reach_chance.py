"""The candidates of the chance that a fire comes to an asset, and their values for one year.

For each group of assets and each number of hours, three candidates give a chance and two
baselines give a value. The values of a year come from models of other years: the training
rows. `reach_choice.py` scores them and chooses one candidate for each question.
`docs/method.md` section 11.37 gives the rules.
"""

import numpy as np

from chispa import confidence, config
from chispa.evaluation.confidence import as_table
from chispa.evaluation.reach_rows import FIRST
from chispa.evaluation.risk import model_names
from chispa.forecast_model import fit_trees

CANDIDATES = ("composed", "regression", "trees")  # From the simplest to explain.
BASELINES = ("distance", "growth_risk")
Question = tuple[str, int]  # A group of assets and a number of hours.


def group_names(group: str) -> tuple[str, ...]:
    """Return the inputs of the regression and of the trees for one group."""
    return model_names(FIRST) + (f"{group}_km_log", f"{group}_cells_log")


def year_values(training: list[dict], scored: list[dict]) -> dict[Question, dict]:
    """Return, for each question, the answers of the scored rows and the value of each model.

    The models learn from the training rows. A row at a group is not a row of its questions.
    """
    sizes = size_chances(training, scored)
    found = {}
    for group in config.REACH_GROUPS:
        keep = np.array([not row["at_group"][group] for row in scored], dtype=bool)
        rows = [row for row, kept in zip(scored, keep, strict=True) if kept]
        learn = [row for row in training if not row["at_group"][group]]
        of_rows = {limit: chance[keep] for limit, chance in sizes.items()}
        found |= group_values(group, learn, rows, of_rows)
    return found


def size_chances(training: list[dict], scored: list[dict]) -> dict[float, np.ndarray]:
    """Return the growth risk of each limit of the size classes for the scored rows.

    The logistic regression of the growth risk learns from the training rows. A larger limit
    cannot have a larger chance: it gets the chance of the smaller limit if that is smaller.
    """
    names = model_names(FIRST)
    table, _ = as_table(training, names)
    size = np.array([row["size_ha"] for row in training])
    values, _ = as_table(scored, names)
    chances, smaller = {}, np.ones(len(scored))
    for limit in sorted({*config.RISK_CLASS_LIMITS_HA, config.REACH_BASELINE_HA}):
        model = confidence.fit(table, (size >= limit) * 1.0, names)
        smaller = chances[limit] = np.minimum(smaller, confidence.probability(model, values))
    return chances


def group_values(group: str, learn: list[dict], rows: list[dict], sizes: dict) -> dict:
    """Return the answers and the values of each question of one group.

    A chance for more hours is not smaller than the chance for fewer hours (rule 9).
    """
    names = group_names(group)
    (table, _), (scored, _) = as_table(learn, names), as_table(rows, names)
    scored = scored.reshape(len(rows), len(names))  # A group with no scored row has no row here.
    learned = {name: np.array([row[name][group] for row in learn]) for name in ("hours", "km")}
    learned["size_ha"] = np.array([row["size_ha"] for row in learn])
    hours = np.array([row["hours"][group] for row in rows])
    km = np.array([row["km"][group] for row in rows])
    years = np.array([row["year"] for row in learn])
    found, larger = {}, dict.fromkeys(CANDIDATES, np.zeros(len(rows)))
    for limit_h in config.REACH_HOURS:
        label = (learned["hours"] <= limit_h) * 1.0
        chances = {"composed": composed(sizes, km, learned, label)}
        if 0 < label.sum() < len(label):
            chances["regression"] = confidence.probability(
                confidence.fit(table, label, names), scored
            )
            trees = fit_trees(table, label, years)
            chances["trees"] = trees.predict_proba(scored)[:, 1] if len(rows) else np.zeros(0)
        else:  # With one answer in the training rows, a model can only give that answer.
            chances |= dict.fromkeys(("regression", "trees"), np.full(len(rows), label.mean()))
        larger = {name: np.maximum(larger[name], chances[name]) for name in CANDIDATES}
        baselines = {"distance": -km, "growth_risk": sizes[config.REACH_BASELINE_HA]}
        found[(group, limit_h)] = {
            "at": np.array([row["at"] for row in rows], dtype=float),
            "hours": hours,
            "yes": hours <= limit_h,
            "base_rate": float(label.mean()) if len(label) else 0.0,
            "fire": np.array([row["size_ha"] > 0 for row in rows], dtype=bool),
            "values": larger | baselines,
        }
    return found


def composed(sizes: dict, km: np.ndarray, learned: dict, label: np.ndarray) -> np.ndarray:
    """Return the chance of the composed candidate for the scored rows.

    It is the chance of each size class, multiplied by the share with the answer yes of the
    training rows of that class and of the band of distance of the row, summed for the classes.
    `sizes` has the growth risk of each limit, and `learned` the size and the distance in km of
    each training row. A class and band with no training row gets the share of the class.
    """
    limits, near = config.RISK_CLASS_LIMITS_HA, config.REACH_NEAR_KM
    of_class = np.searchsorted(limits, learned["size_ha"], side="right")
    of_band = np.searchsorted(near, learned["km"], side="right")
    shares = np.zeros((len(limits) + 1, len(near) + 1))
    for size_class in range(len(limits) + 1):
        chosen = of_class == size_class
        of_all = float(label[chosen].mean()) if chosen.any() else 0.0
        for band in range(len(near) + 1):
            both = chosen & (of_band == band)
            shares[size_class, band] = float(label[both].mean()) if both.any() else of_all
    above = [np.ones(len(km)), *(sizes[limit] for limit in limits), np.zeros(len(km))]
    band = np.searchsorted(near, km, side="right")
    return sum((above[c] - above[c + 1]) * shares[c, band] for c in range(len(limits) + 1))
