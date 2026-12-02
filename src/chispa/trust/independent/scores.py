"""A second implementation of the scores of a model, from the words of `docs/method.md` 11.21.

It imports no CHISPA code. Each function reads plain arrays: the values of a model for some units,
and 1 for each unit with the outcome.

- Base rate: the share of the units with the outcome.
- AUC: the probability that a unit with the outcome has a larger value than a unit without it.
  Two equal values count one half.
- Observed to expected: the units with the outcome, divided by the sum of the values.
- Brier skill score: 1 minus the mean square error of the values, divided by that of one constant.
- Rank correlation (method 11.14): the correlation of the mid-ranks of two sets of numbers.

A negative control needs the permutation distribution of the AUC. `null_aucs` gives a Monte Carlo
sample of it: the AUC of the same values against the outcomes in seeded random sequences.
"""

import numpy as np

BATCH = 200  # The random sequences of one step: the memory of a step is BATCH times the units.


def mid_ranks(values: np.ndarray) -> np.ndarray:
    """Return the rank of each value from 1, with the mean rank for equal values."""
    _, at, count = np.unique(values, return_inverse=True, return_counts=True)
    last = np.cumsum(count)
    return (last - (count - 1) / 2.0)[at]


def auc(values: np.ndarray, yes: np.ndarray) -> float | None:
    """Return the AUC, or None if the units have one outcome only."""
    positive = np.asarray(yes) > 0
    with_outcome, without = int(positive.sum()), int((~positive).sum())
    if not with_outcome or not without:
        return None
    higher = mid_ranks(np.asarray(values, dtype=float))[positive].sum()
    higher -= with_outcome * (with_outcome + 1) / 2
    return float(higher / (with_outcome * without))


def rank_correlation(values: np.ndarray, amounts: np.ndarray) -> float | None:
    """Return the rank correlation of two sets of numbers (Spearman): the correlation of their
    mid-ranks. None with fewer than two units, or if one set has one value only."""
    first = mid_ranks(np.asarray(values, dtype=float))
    second = mid_ranks(np.asarray(amounts, dtype=float))
    first, second = first - first.mean(), second - second.mean()
    spread = float(np.sqrt((first**2).sum() * (second**2).sum()))
    return float((first * second).sum() / spread) if spread else None


def average_precision(values: np.ndarray, yes: np.ndarray) -> float | None:
    """Return the area below the curve of precision against recall, with the units in the
    sequence of their values (the largest first). Units with equal values are one step of the
    curve. None if no unit has the outcome."""
    positive = np.asarray(yes) > 0
    if not positive.any():
        return None
    steps, at = np.unique(-np.asarray(values, dtype=float), return_inverse=True)
    units = np.bincount(at, minlength=len(steps)).cumsum()
    found = np.bincount(at, weights=positive, minlength=len(steps)).cumsum()
    gained = np.diff(np.concatenate([[0.0], found]))
    return float((gained * found / units).sum() / positive.sum())


def observed_to_expected(values: np.ndarray, yes: np.ndarray) -> float | None:
    """Return the units with the outcome divided by the sum of the values."""
    expected = float(np.sum(values))
    return float(np.sum(yes)) / expected if expected else None


def brier_skill(values: np.ndarray, yes: np.ndarray, constant: float) -> float | None:
    """Return the Brier skill score against one constant, or None if the constant has no error."""
    error = float(np.mean((constant - np.asarray(yes, dtype=float)) ** 2))
    if not error:
        return None
    return 1.0 - float(np.mean((np.asarray(values) - yes) ** 2)) / error


def is_percentage(levels: list[float], together: float, skills: list[float], limits: dict) -> bool:
    """Return True if values can be a percentage: the three conditions of method 11.21.

    `levels` and `skills` have observed to expected and the Brier skill score of each scored year,
    and `together` has observed to expected of the years together. `limits` has the range of the
    years together and the range of one year."""
    (low, high), (least, most) = limits["together"], limits["year"]
    in_each_year = all(least <= one <= most for one in levels)
    return all(one > 0 for one in skills) and low <= together <= high and in_each_year


def null_aucs(values: np.ndarray, yes: np.ndarray, count: int, seed: list[int]) -> np.ndarray:
    """Return `count` AUC values of chance: the same values, and the same number of units with the
    outcome at random places. The seed makes the same sequences again."""
    positive = int((np.asarray(yes) > 0).sum())
    units = len(values)
    if not positive or positive == units:
        return np.full(count, np.nan)
    ranks, generator = mid_ranks(np.asarray(values, dtype=float)), np.random.default_rng(seed)
    found = []
    for start in range(0, count, BATCH):
        keys = generator.random((min(BATCH, count - start), units))
        chosen = np.argpartition(keys, positive - 1, axis=1)[:, :positive]
        found.append(ranks[chosen].sum(axis=1))
    higher = np.concatenate(found) - positive * (positive + 1) / 2
    return higher / (positive * (units - positive))
