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

from chispa.trust.model_check.model_protocol import ProtocolError
from chispa.trust.raw_manifest import read_bytes

Key = tuple[str, ...]  # The values of the key columns of the protocol, as text.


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


def text(value: float) -> str:
    """Return a key value as text: a whole number with no decimals, else each decimal."""
    return str(int(value)) if float(value).is_integer() else repr(float(value))


def keys(pool: dict[str, np.ndarray], rows: np.ndarray, names: list[str]) -> list[Key]:
    """Return the key of some rows (a mask or the positions): one text for each key column."""
    columns = [pool[name][rows] for name in names]
    return [tuple(text(value) for value in values) for values in zip(*columns, strict=True)]


def order(key: Key) -> tuple:
    """Return the sequence of a key: by number for each value that is a number, else by text."""
    found = []
    for value in key:
        try:
            found.append((0, float(value), ""))
        except ValueError:
            found.append((1, 0.0, value))
    return tuple(found)


def digest(found: list[Key]) -> str:
    """Return the SHA-256 of some keys: one line of the key values with commas each, in key
    sequence (`order`)."""
    lines = "".join(",".join(key) + "\n" for key in sorted(found, key=order))
    return hashlib.sha256(lines.encode()).hexdigest()


def index(pool: dict[str, np.ndarray], names: list[str]) -> dict[Key, int]:
    """Return the position of each key in the pool."""
    return {key: at for at, key in enumerate(keys(pool, np.arange(len(pool["year"])), names))}


def of_years(pool: dict[str, np.ndarray], years: list[int]) -> np.ndarray:
    """Return True for each row of some years."""
    return np.isin(pool["year"], years)


def controlled(pool: dict, seed: int, columns: list[str], groups: list[str]) -> dict:
    """Return the pool with some columns in the seeded random sequence of a negative control: in
    each group of the values of `groups` (in key sequence), row i of the group gets the values of
    row order[i], with order from one random permutation of the group."""
    generator = np.random.default_rng(seed)
    found = {name: np.array(column) for name, column in pool.items()}
    of_row = keys(pool, np.arange(len(pool["year"])), groups)
    for group in sorted(set(of_row), key=order):
        at = np.array([i for i, one in enumerate(of_row) if one == group])
        permutation = generator.permutation(len(at))
        for name in columns:
            found[name][at] = pool[name][at[permutation]]
    return found
