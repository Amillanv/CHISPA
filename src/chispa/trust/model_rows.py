"""The pool as the check of the models reads it: one array for each column, with its own reader.

The pool is the approved data of the models (`docs/method.md` 7.4 rule 2): one CSV file for each
year. The check gets the expected rows of each model and their outcomes from these files and the
approved protocol, not from the evidence. Each value is a number: yes is 1, no is 0, and a value
that is absent is NaN. A row has the key (year, alert, moment): the moment is text, as in the files.

A negative control gives some columns a seeded random sequence (`evaluation/evidence.py`). The
check makes the same sequence again from the seed: thus it does not take the outcomes of a control
from its evidence either.
"""

import csv
import hashlib
import io
from pathlib import Path

import numpy as np

from chispa.trust.model_protocol import ProtocolError
from chispa.trust.raw_manifest import read_bytes

Key = tuple[int, int, str]


def read_pool(folder: Path, years: list[int]) -> tuple[dict[str, np.ndarray], dict[str, str]]:
    """Return the columns of the pool files of some years, one after the other, and the SHA-256
    of each file. The digest is of the bytes that this function parses."""
    texts, header, identities = {}, None, {}
    for year in years:
        name = f"{year}.csv"
        try:
            data = read_bytes(folder / name)
        except OSError as error:
            raise ProtocolError(f"The pool file {folder / name} cannot be read: {error}") from None
        identities[name] = hashlib.sha256(data).hexdigest()
        rows = list(csv.reader(io.StringIO(data.decode())))
        if header is not None and rows[0] != header:
            raise ProtocolError(f"The pool file {name} has different columns.")
        header = rows[0]
        for at, column in enumerate(header):
            texts.setdefault(column, []).extend(row[at] for row in rows[1:])
    pool = {
        name: np.array([float(one) if one else np.nan for one in found])
        for name, found in texts.items()
    }
    return pool, identities


def keys(pool: dict[str, np.ndarray], rows: np.ndarray) -> list[Key]:
    """Return the key of some rows (a mask or the positions)."""
    years, alerts, moments = (pool[name][rows] for name in ("year", "alert", "moment_h"))
    return [(int(y), int(a), f"{m:g}") for y, a, m in zip(years, alerts, moments, strict=True)]


def digest(found: list[Key]) -> str:
    """Return the SHA-256 of some keys: one line `year,alert,moment` each, in key sequence."""
    lines = "".join(f"{year},{alert},{moment}\n" for year, alert, moment in sorted(found))
    return hashlib.sha256(lines.encode()).hexdigest()


def index(pool: dict[str, np.ndarray]) -> dict[Key, int]:
    """Return the position of each key in the pool."""
    return {key: at for at, key in enumerate(keys(pool, np.arange(len(pool["year"]))))}


def of_years(pool: dict[str, np.ndarray], years: list[int]) -> np.ndarray:
    """Return True for each row of some years."""
    return np.isin(pool["year"], years)


def controlled(pool: dict[str, np.ndarray], seed: int, columns: list[str]) -> dict:
    """Return the pool with some columns in the seeded random sequence of a negative control:
    in each year (ascending) and each moment (ascending as text), row i of the group gets the
    values of row order[i], with order from one random permutation of the group."""
    generator = np.random.default_rng(seed)
    found = {name: np.array(column) for name, column in pool.items()}
    moments = np.array([f"{one:g}" for one in pool["moment_h"]])
    for year in sorted({int(one) for one in pool["year"]}):
        for moment in sorted(set(moments[pool["year"] == year])):
            at = np.flatnonzero((pool["year"] == year) & (moments == moment))
            order = generator.permutation(len(at))
            for name in columns:
                found[name][at] = pool[name][at[order]]
    return found
