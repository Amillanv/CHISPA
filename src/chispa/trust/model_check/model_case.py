"""What each check of the models reads for one task, and the form of the outcome of a check.

`Case` holds the approved protocol, the pool, the values of the evidence and the evidence of one
task, with the helpers that the checks M1 to M8 share (`docs/method.md` 11.47). `result` and
`not_checked` give the outcome of a check. `fit_digest` is the digest of what one model fit read:
`evaluation/evidence.py` records the same digest.
"""

import hashlib
from dataclasses import dataclass
from functools import cached_property

import numpy as np

from chispa.trust.independent import logistic
from chispa.trust.model_check import model_rows as rows
from chispa.trust.model_check.model_protocol import FAIL, NOT_CHECKED, PASS, selected


@dataclass
class Case:
    """What each check of one task reads."""

    protocol: dict
    pool: dict[str, np.ndarray]
    values: dict[tuple, dict]
    name: str
    found: dict  # The evidence of the task.

    @property
    def task(self) -> dict:
        return self.protocol["tasks"][self.name]

    @property
    def years(self) -> list[int]:
        return [*self.protocol["years"]["fit"], *self.protocol["years"]["comparison"]]

    def training_years(self, year: int) -> list[int]:
        """Return the years of the fit that scores a year: the other fit years, or each one."""
        fit = self.protocol["years"]["fit"]
        return [one for one in fit if one != year] if year in fit else list(fit)

    def rows(self, rules: list[dict], years: list[int]) -> np.ndarray:
        """Return True for each pool row of some years that a rule of rows selects."""
        return selected(rules, self.pool) & rows.of_years(self.pool, years)

    @cached_property
    def at(self) -> dict:
        """Return the position of each key in the pool."""
        return rows.index(self.pool, self.protocol["key"])

    def second_fit(self, names: list[str], mask: np.ndarray, yes: np.ndarray) -> dict:
        """Return a second logistic regression of some training rows, with the rules of the
        frozen protocol: the penalty, the largest number of steps and the stop rule."""
        rules = self.protocol["second_fit"]
        inputs, penalty = self.matrix(names, mask, mask), self.protocol["penalty"]
        return logistic.fit(inputs, yes[mask], penalty, rules["steps"], rules["stop"])

    def matrix(self, names: list[str], mask: np.ndarray, training: object = None) -> np.ndarray:
        """Return the inputs of some rows: one column for each name. With `training` (a mask) and
        a task that permits a missing input, a missing input gets the mean of the training rows:
        the regression of the growth forecast does this (`forecast_run._models`)."""
        found = np.column_stack([self.pool[name][mask] for name in names])
        if training is None or self.task.get("missing_inputs") != "permitted":
            return found
        mean = np.nanmean(np.column_stack([self.pool[name][training] for name in names]), axis=0)
        return np.where(np.isnan(found), mean, found)

    def predicted(self, name: tuple, year: int, mask: np.ndarray) -> np.ndarray:
        """Return the values of the evidence for the rows of a mask, in pool sequence. A row
        with no value in the evidence gets NaN."""
        found = self.values.get((self.name, *name))
        if found is None:
            return np.full(int(mask.sum()), np.nan)
        keep = found["year"] == year
        of_key = dict(zip(found["keys"][keep].tolist(), found["prediction"][keep], strict=True))
        return np.array([of_key.get(key, np.nan) for key in self.keys(mask)])

    def keys(self, mask: np.ndarray) -> list[tuple]:
        """Return the key of each row of a mask: the key columns of the protocol, as text."""
        return rows.keys(self.pool, mask, self.protocol["key"])


def result(failures: list[str], notes: list[str] = (), agreement: str | None = None) -> dict:
    """Return the outcome of a check: PASS with no failure, else FAIL."""
    found = {"outcome": FAIL if failures else PASS, "failures": failures, "notes": list(notes)}
    return found | {"agreement": None if failures else agreement}


def not_checked(reason: str) -> dict:
    """Return the outcome of a check that could not run."""
    return {"outcome": NOT_CHECKED, "failures": [], "notes": [reason], "agreement": None}


def fit_digest(inputs: np.ndarray, yes: np.ndarray) -> str:
    """Return the SHA-256 of the shape (as text), the inputs and the outcomes of a fit, as
    float64: the digest that `evaluation/evidence.py` records."""
    table, outcome_of = np.ascontiguousarray(inputs, float), np.ascontiguousarray(yes, float)
    found = f"{table.shape}".encode() + table.tobytes() + outcome_of.tobytes()
    return hashlib.sha256(found).hexdigest()
