"""The comparison of the content of two copies of one raw file, after their bytes differ.

Two files with other bytes can hold the same content: another line end, another sequence of
rows, another compression. This module reads the content of the two files and gives what
differs: the rows and the number of each row, the fields of the rows with the same key, the
missing values, and the value and the place of each pixel. It reads files only.
"""

import csv
import gzip
import hashlib
import io
import json
import zipfile
from collections import Counter
from collections.abc import Iterator

from chispa.sources import raw_structures

# The fields that identify one row of a source. The first set that a header has is the key.
KEYS = (
    ("satellite", "acq_date", "acq_time", "latitude", "longitude"),  # FIRMS
    ("satelite", "data_hora_gmt", "lat", "lon"),  # INPE, a file of one month
    ("satelite", "data_pas", "latitude", "longitude"),  # INPE, a file of one year
    ("observed_at", "lat", "lon"),  # GOES fire pixels
    ("observed_at",),  # GOES mask log
)
# The time of our read of a live row: a second read has another time. It is not compared.
VOLATILE = raw_structures.VOLATILE
VERSION = "version"  # The field of the product version in a row of FIRMS.
MOST_ROWS = 200_000  # Above this many different rows, the report gives the numbers only.


def content(kind: str, ours: io.BufferedIOBase, copy: io.BufferedIOBase) -> dict:
    """Compare the content of two open files of one kind: csv, gz, zip, npz or json.

    The result has `same` (True if the content agrees), `records` (the rows or the values that
    the comparison read in our file) and the details of each difference.
    """
    if kind == "csv":
        return csv_content(lambda: _text(ours), lambda: _text(copy))
    if kind == "gz":
        first, second = gzip.decompress(ours.read()), gzip.decompress(copy.read())
        if first == second:
            return {"same": True, "records": None, "decompressed_bytes": len(first)}
        return csv_content(lambda: _text(io.BytesIO(first)), lambda: _text(io.BytesIO(second)))
    if kind == "zip":
        return zip_content(ours, copy)
    if kind == "npz":
        return raw_structures.npz_content(ours, copy)
    if kind == "json":
        return raw_structures.json_content(json.load(ours), json.load(copy))
    raise ValueError(f"no comparison of the content of a {kind or 'plain'} file")


def records(kind: str, file: io.BufferedIOBase) -> int | None:
    """Return the rows of a CSV, GZIP or ZIP file, the values of an NPZ file, or the items of a
    JSON file: what a comparison of its content reads."""
    if kind in ("csv", "gz"):
        data = gzip.decompress(file.read()) if kind == "gz" else None
        return sum(1 for _ in _rows(lambda: _text(io.BytesIO(data) if data else file))) - 1
    if kind == "zip":
        with zipfile.ZipFile(file) as archive:
            names = [name for name in archive.namelist() if name.lower().endswith(".csv")]
            return sum(sum(1 for _ in _rows(_member(archive, name))) - 1 for name in names)
    if kind == "npz":
        return raw_structures.values(file)
    return raw_structures.count(json.load(file)) if kind == "json" else None


def _text(file: io.BufferedIOBase) -> io.TextIOWrapper:
    file.seek(0)
    # surrogateescape keeps each byte that is not UTF-8: a different byte is a different value.
    return io.TextIOWrapper(file, encoding="utf-8", errors="surrogateescape", newline="")


def _rows(open_text) -> Iterator[list[str]]:
    """Give the full header, then each row with no volatile field, of a CSV text."""
    stream = open_text()
    try:
        reader = csv.reader(stream)
        header = next(reader, [])
        kept = [n for n, name in enumerate(header) if name.strip() not in VOLATILE]
        yield header
        for row in reader:
            yield [row[n] if n < len(row) else "\0absent" for n in kept] + row[len(header) :]
    finally:
        stream.detach()  # A second read uses the same file: the wrapper must not close it.


def _digest(row: list[str]) -> bytes:
    text = "\x1f".join(row).encode("utf-8", "surrogateescape")
    return hashlib.blake2b(text, digest_size=16).digest()


def csv_content(ours, copy) -> dict:
    """Compare two CSV texts as rows, with the number of each row. `ours` and `copy` open a text."""
    counts = []
    for open_text in (ours, copy):
        rows = _rows(open_text)
        counts.append((next(rows), Counter(_digest(row) for row in rows)))
    (header, mine), (other_header, theirs) = counts
    only_ours, only_copy = mine - theirs, theirs - mine
    found = {
        "same": header == other_header and not only_ours and not only_copy,
        "records": sum(mine.values()),
        "copy_records": sum(theirs.values()),
        "not_compared": sorted(VOLATILE & {name.strip() for name in header}),
    }
    if found["same"]:
        return found
    found["header"] = None if header == other_header else {"ours": header, "copy": other_header}
    found["rows_only_ours"], found["rows_only_copy"] = (
        sum(only_ours.values()),
        sum(only_copy.values()),
    )
    found["rows_sha256"] = _exact(only_ours, only_copy)  # The exact rows that differ.
    found["rows_with_another_number"] = len(
        set(only_ours) & set(theirs) | set(only_copy) & set(mine)
    )
    if header == other_header and len(only_ours) + len(only_copy) <= MOST_ROWS:
        kept = [name for name in header if name.strip() not in VOLATILE]
        found |= _fields(kept, _chosen(ours, set(only_ours)), _chosen(copy, set(only_copy)))
    return found


def _exact(only_ours: Counter, only_copy: Counter) -> str:
    """Return one SHA-256 of the rows of each side that the other side does not have."""
    text = [
        f"{side}:{row.hex()}:{n}"
        for side, rows in (("o", only_ours), ("c", only_copy))
        for row, n in rows.items()
    ]
    return hashlib.sha256("\n".join(sorted(text)).encode()).hexdigest()


def _chosen(open_text, digests: set[bytes]) -> list[list[str]]:
    rows = _rows(open_text)
    next(rows)
    return [row for row in rows if _digest(row) in digests]


def _fields(header: list[str], ours: list[list[str]], copy: list[list[str]]) -> dict:
    """Compare the rows with the same key: which fields changed, and which became missing."""
    names = [name.strip() for name in header]
    key = next((key for key in KEYS if set(key) <= set(names)), None)
    found: dict = {"key": list(key) if key else None, "versions": _versions(names, ours, copy)}
    if key is None:
        return found
    place = [names.index(name) for name in key]
    theirs = {tuple(row[n] for n in place): row for row in copy}
    mine = {tuple(row[n] for n in place): row for row in ours}
    changed, missing = Counter(), Counter()
    for item in mine.keys() & theirs.keys():
        for name, first, second in zip(names, mine[item], theirs[item], strict=False):
            if first != second:
                changed[name] += 1
                missing[name] += (first.strip() == "") != (second.strip() == "")
    found["keys_only_ours"] = len(mine.keys() - theirs.keys())
    found["keys_only_copy"] = len(theirs.keys() - mine.keys())
    found["fields_changed"] = dict(sorted(changed.items()))
    found["missing_values_changed"] = {name: n for name, n in sorted(missing.items()) if n}
    return found


def _versions(names: list[str], ours: list[list[str]], copy: list[list[str]]) -> dict | None:
    """Return the product versions of the rows that differ, if the rows have a version field."""
    if VERSION not in names:
        return None
    place = names.index(VERSION)
    return {
        "ours": sorted({row[place] for row in ours if place < len(row)}),
        "copy": sorted({row[place] for row in copy if place < len(row)}),
    }


def zip_content(ours: io.BufferedIOBase, copy: io.BufferedIOBase) -> dict:
    """Compare two ZIP archives member by member, and a CSV member as rows."""
    with zipfile.ZipFile(ours) as first, zipfile.ZipFile(copy) as second:
        names, other = sorted(first.namelist()), sorted(second.namelist())
        if names != other:
            return {"same": False, "records": None, "members": {"ours": names, "copy": other}}
        found: dict = {"same": True, "records": 0, "members": {}}
        for name in names:
            if _member_digest(first, name) == _member_digest(second, name):
                found["members"][name] = "same bytes"
                continue
            if not name.lower().endswith(".csv"):
                found["same"], found["members"][name] = False, "other bytes"
                continue
            part = csv_content(_member(first, name), _member(second, name))
            found["same"] = found["same"] and part["same"]
            found["members"][name] = part
            found["records"] += part["records"]
    return found


def _member(archive: zipfile.ZipFile, name: str):
    return lambda: io.TextIOWrapper(archive.open(name), "utf-8", "surrogateescape", newline="")


def _member_digest(archive: zipfile.ZipFile, name: str) -> bytes:
    value = hashlib.sha256()
    with archive.open(name) as stream:
        while chunk := stream.read(1 << 20):
            value.update(chunk)
    return value.digest()
