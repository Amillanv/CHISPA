"""The comparison of the content of two NPZ files or two JSON files: arrays, scans and values.

`raw_compare.py` calls it after the bytes of two copies of one raw file differ. An NPZ file of
scans is compared scan by scan. A JSON value is compared path by path. It reads files only.
"""

import hashlib
import io
import json
from collections import Counter

import numpy as np

# The time of our read of a live row or scan: a second read has another time. It is not compared.
VOLATILE = {"first_seen_at", "seen"}
MOST_PATHS = 100  # The report gives the paths of the first changed JSON values only.
# The time of a provider answer, not data: the WFS answer of IBGE and the CMR feed of NASA.
ANSWER_TIMES = (("timeStamp",), ("feed", "updated"))
ABSENT = object()  # A key that one JSON value does not have.


def npz_content(ours: io.BufferedIOBase, copy: io.BufferedIOBase) -> dict:
    """Compare two NPZ files array by array. A file with scan times is compared scan by scan.
    The arrays of one side only are listed, and the arrays of the two sides are compared."""
    with np.load(ours, allow_pickle=False) as first, np.load(copy, allow_pickle=False) as second:
        mine, theirs = dict(first.items()), dict(second.items())
    found: dict = {"not_compared": sorted(VOLATILE & set(mine))}
    only = {
        "ours": sorted(set(mine) - set(theirs) - VOLATILE),
        "copy": sorted(set(theirs) - set(mine) - VOLATILE),
    }
    shared = (set(mine) & set(theirs)) - VOLATILE
    mine, theirs = {k: mine[k] for k in shared}, {k: theirs[k] for k in shared}
    found["arrays_only"] = only if only["ours"] or only["copy"] else None
    if "times" in mine:
        part = scans(mine, theirs)
        return found | part | {"same": part["same"] and not found["arrays_only"]}
    arrays = {name: _array(mine[name], theirs[name]) for name in sorted(mine)}
    same = all(not part for part in arrays.values()) and not found["arrays_only"]
    records = sum(int(array.size) for array in mine.values())
    return found | {
        "same": same,
        "records": records,
        "arrays": {k: v for k, v in arrays.items() if v},
    }


def _array(first: np.ndarray, second: np.ndarray) -> dict:
    """Return how two arrays differ: dtype, shape, or the number and the place of the values."""
    text = first.dtype.kind in "US" and second.dtype.kind in "US"
    if first.shape != second.shape or (first.dtype != second.dtype and not text):
        return {
            "ours": [str(first.dtype), list(first.shape)],
            "copy": [str(second.dtype), list(second.shape)],
        }
    if text:  # The same texts in arrays of another text length are the same values.
        first, second = first.astype(str), second.astype(str)
    nan = first.dtype.kind in "fc"
    other = ~((first == second) | (np.isnan(first) & np.isnan(second))) if nan else first != second
    if not other.any():
        return {}
    places = np.argwhere(other)
    # The place and the two values of each difference: another place is another difference.
    exact = hashlib.sha256(places.astype(np.int64).tobytes() + b"|" + first[other].tobytes())
    exact.update(b"|" + second[other].tobytes())
    return {
        "places_values_sha256": exact.hexdigest(),
        "values_changed": int(other.sum()),
        "values": int(other.size),
        "first_places": places[:5].tolist(),
        "box": [places.min(axis=0).tolist(), places.max(axis=0).tolist()],
    }


def scans(mine: dict, theirs: dict) -> dict:
    """Compare two files of scans. The n-th scan of a time on one side goes with the n-th scan of
    that time on the other side, thus each scan of a repeated time is compared. A scan with no
    partner is listed with its time, its occurrence and the SHA-256 of its arrays."""
    first, second = _places(mine["times"]), _places(theirs["times"])
    pairs = [(n, second[key]) for key, n in first.items() if key in second]
    changed = {}
    for name in sorted(set(mine) - {"times"}):
        part = _array(mine[name][[n for n, _ in pairs]], theirs[name][[m for _, m in pairs]])
        if part:
            changed[name] = part
    only_ours, only_copy = _unpaired(mine, first, second), _unpaired(theirs, second, first)
    repeated = {
        "ours": len(first) - len({time for time, _ in first}),
        "copy": len(second) - len({time for time, _ in second}),
    }
    found = {"scans": len(first), "copy_scans": len(second), "scans_compared": len(pairs)}
    found |= {
        "scans_only_ours": only_ours,
        "scans_only_copy": only_copy,
        "repeated_scans": repeated,
    }
    same = not changed and not only_ours and not only_copy and repeated == {"ours": 0, "copy": 0}
    records = sum(int(mine[name].size) for name in mine)
    return found | {"same": same, "records": records, "arrays": changed}


def _places(times: np.ndarray) -> dict[tuple[str, int], int]:
    """Return the place of each scan by its time and its occurrence: 0 for the first."""
    seen: Counter = Counter()
    found = {}
    for n, time in enumerate(str(time) for time in times):
        found[(time, seen[time])] = n
        seen[time] += 1
    return found


def _unpaired(arrays: dict, places: dict, other: dict) -> list[dict]:
    """Return each scan of one side with no partner on the other side, with its content."""
    names = sorted(set(arrays) - {"times"})
    found = []
    for (time, occurrence), n in sorted(places.items()):
        if (time, occurrence) in other:
            continue
        digest = hashlib.sha256()
        for name in names:
            value = np.ascontiguousarray(arrays[name][n])
            digest.update(f"{name}|{value.dtype.str}|{value.shape}|".encode() + value.tobytes())
        found.append({"time": time, "occurrence": occurrence, "sha256": digest.hexdigest()})
    return found


def json_content(ours: object, copy: object) -> dict:
    """Compare two JSON values. The time of a provider answer is not compared. A difference
    gives the path of each changed value, and the ids that one list of objects has only."""
    dropped = [path for path in ANSWER_TIMES if _drop(ours, path) + _drop(copy, path)]
    found: dict = {"records": count(ours), "not_compared": ["/".join(path) for path in dropped]}
    changes: list[str] = []
    _changes(ours, copy, "", changes)
    exact = hashlib.sha256(json.dumps([ours, copy], sort_keys=True).encode()).hexdigest()
    return (
        found
        | {
            "sha256": exact,  # The exact two values.
            "same": not changes,
            "changed": changes[:MOST_PATHS],
            "changed_more": len(changes) >= MOST_PATHS,
        }
    )


def _drop(value: object, path: tuple[str, ...]) -> int:
    """Remove one path from a JSON value. Return 1 if the value had it."""
    for key in path[:-1]:
        value = value.get(key) if isinstance(value, dict) else None
    return 1 if isinstance(value, dict) and value.pop(path[-1], None) is not None else 0


def _changes(first: object, second: object, where: str, found: list[str]) -> None:
    """Add the path of each value that differs, to MOST_PATHS paths."""
    if len(found) >= MOST_PATHS or _same(first, second):
        return
    if isinstance(first, dict) and isinstance(second, dict):
        for key in sorted(set(first) | set(second), key=str):
            _changes(first.get(key, ABSENT), second.get(key, ABSENT), f"{where}/{key}", found)
    elif isinstance(first, list) and isinstance(second, list) and _by_id(first) and _by_id(second):
        mine, theirs = _by_id(first), _by_id(second)
        found += [
            f"{where}: {n} ids only in {side}"
            for n, side in (
                (len(mine.keys() - theirs.keys()), "ours"),
                (len(theirs.keys() - mine.keys()), "the copy"),
            )
            if n
        ]
        for key in sorted(mine.keys() & theirs.keys(), key=str):
            _changes(mine[key], theirs[key], f"{where}/id={key}", found)
    elif isinstance(first, list) and isinstance(second, list) and len(first) == len(second):
        for n, (one, other) in enumerate(zip(first, second, strict=True)):
            _changes(one, other, f"{where}/{n}", found)
    else:
        found.append(f"{where or '/'}: {_short(first)} to {_short(second)}")


def _same(first: object, second: object) -> bool:
    """Return True for two equal JSON values. A boolean is not a number: Python has True == 1."""
    if isinstance(first, bool) or isinstance(second, bool):
        return type(first) is type(second) and first == second
    if isinstance(first, dict) and isinstance(second, dict):
        return first.keys() == second.keys() and all(_same(first[k], second[k]) for k in first)
    if isinstance(first, list) and isinstance(second, list):
        return len(first) == len(second) and all(map(_same, first, second))
    return first == second


def _short(value: object) -> str:
    return (
        "absent"
        if value is ABSENT
        else f"a list of {len(value)}"
        if isinstance(value, list)
        else str(value)[:40]
    )


def values(file: io.BufferedIOBase) -> int:
    """Return the number of values in the arrays of one NPZ file."""
    with np.load(file, allow_pickle=False) as arrays:
        return sum(int(arrays[name].size) for name in arrays.files)


def count(value: object) -> int:
    """Return the items of a JSON value: the length of each list at its first level."""
    if isinstance(value, dict):
        return sum(len(item) if isinstance(item, list) else 1 for item in value.values())
    return len(value) if isinstance(value, list) else 1


def _by_id(items: list) -> dict[object, object]:
    """Return the items by id only if each item has an id and no id is two times. Else an
    empty record: the list is then compared item by item, or as a whole."""
    ids = [item.get("id") if isinstance(item, dict) else None for item in items]
    if None in ids or len(set(map(json.dumps, ids))) != len(ids):
        return {}
    return {
        item["id"]: item for item in items if isinstance(item, dict) and item.get("id") is not None
    }
