"""The tally of a comparison of two tables: the rows with the same content, and each difference.

Both sides give their rows in the sequence of a natural key. `merged` pairs the rows of one key,
and `pair` compares them: the rows with the same content pair first, and each other row is a
difference. A repeated key keeps its count. The tally keeps the count of each kind, the first
examples, and a SHA-256 of each kind: two runs with the same differences give the same digests.
"""

import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Iterator
from itertools import groupby

import numpy as np

from chispa.trust.raw_scope import EXACT, LOGICAL, UNEXPLAINED

SIDES = ("in use", "rebuilt")
ONLY = {0: "only in the store in use", 1: "only in the rebuilt store"}
SAME, ANOTHER_ID = "the same content", "the same content with another id"
REPEATED = "a key with more than one row"
EXAMPLES = 10  # The report gives the first examples of each kind, in key sequence.


class Tally:
    """The result of one table: the count of each kind of row, the first examples of each kind of
    difference, and a SHA-256 of all differences of each kind in key sequence."""

    def __init__(self) -> None:
        self.counts: Counter = Counter()
        self.examples: dict[str, list] = {}
        self.hashes: dict[str, hashlib._Hash] = {}

    def same(self, another_id: bool = False) -> None:
        self.counts[SAME] += 1
        self.counts[ANOTHER_ID] += another_id

    def add(self, kind: str, item: object) -> None:
        """Count one difference of a kind, and keep it in the digest of the kind."""
        self.counts[kind] += 1
        line = json.dumps(item, sort_keys=True, ensure_ascii=False) + "\n"
        self.hashes.setdefault(kind, hashlib.sha256()).update(line.encode())
        if len(examples := self.examples.setdefault(kind, [])) < EXAMPLES:
            examples.append(item)

    def result(self, rows: tuple[int, int]) -> dict:
        """Return the outcome, the counts, the examples and the digests."""
        kinds = sorted(self.hashes)
        outcome = UNEXPLAINED if kinds else LOGICAL if self.counts[ANOTHER_ID] else EXACT
        digests = {kind: self.hashes[kind].hexdigest() for kind in kinds}
        whole = hashlib.sha256(json.dumps(digests, sort_keys=True).encode()).hexdigest()
        return {
            "outcome": outcome,
            "rows": dict(zip(SIDES, rows, strict=True)),
            "counts": {kind: n for kind, n in sorted(self.counts.items()) if n},
            "examples": self.examples,
            "sha256": digests,
            "difference_sha256": whole if kinds else None,
        }


def merged(left: Iterable[tuple], right: Iterable[tuple], width: int) -> Iterator[tuple]:
    """Give (key, rows in use, rows rebuilt) for each key of two streams in key sequence. The
    key is the first `width` values of a row. A side with no row for the key gives []."""
    sides = [_groups(rows, width) for rows in (left, right)]
    heads = [next(side, None) for side in sides]
    while heads[0] is not None or heads[1] is not None:
        keys = [head[0] if head is not None else None for head in heads]
        if keys[1] is None or (keys[0] is not None and keys[0] < keys[1]):
            chosen = (0,)
        elif keys[0] is None or keys[1] < keys[0]:
            chosen = (1,)
        else:
            chosen = (0, 1)
        key = keys[chosen[0]]
        yield key, *(heads[side][1] if side in chosen else [] for side in (0, 1))
        for side in chosen:
            heads[side] = next(sides[side], None)


def _groups(rows: Iterable[tuple], width: int) -> Iterator[tuple[tuple, list[tuple]]]:
    for key, group in groupby(rows, key=lambda row: tuple(row[:width])):
        yield key, [tuple(row[width:]) for row in group]


def same_groups(one: np.ndarray, two: np.ndarray) -> np.ndarray:
    """Return True for each member whose group has the same members in the two labelings. A group
    is the members with one label; the labels of the two sides need not be equal."""
    _, one_at, one_size = np.unique(one, return_inverse=True, return_counts=True)
    _, two_at, two_size = np.unique(two, return_inverse=True, return_counts=True)
    both = one_at.astype(np.int64) * (int(two_at.max(initial=0)) + 1) + two_at
    _, both_at, both_size = np.unique(both, return_inverse=True, return_counts=True)
    size = both_size[both_at]
    return (size == one_size[one_at]) & (size == two_size[two_at])


def pair(tally: Tally, key: tuple, rows: tuple[list, list], fields: tuple[str, ...]) -> None:
    """Compare the rows of one key on the two sides. `fields` names the values of a row before
    its last value, which is its id (None for a table with no id). Rows with the same content
    pair first; each other row is a difference."""
    if len(rows[0]) == len(rows[1]) == 1:
        one, two = rows[0][0], rows[1][0]
        changed = [name for name, a, b in zip(fields, one[:-1], two[:-1], strict=True) if a != b]
        if changed:
            item = {"key": list(key), SIDES[0]: list(one), SIDES[1]: list(two)}
            tally.add(f"changed: {', '.join(changed)}", item)
        else:
            tally.same(one[-1] != two[-1])
        return
    # A repeated key is a duplicate in a store (`store_inspect.py`). Here only a different
    # count of a content is a difference.
    tally.counts[REPEATED] += max(len(rows[0]), len(rows[1])) > 1
    contents = [Counter(row[:-1] for row in side) for side in rows]
    tally.counts[SAME] += sum((contents[0] & contents[1]).values())
    for side, other in ((0, 1), (1, 0)):
        for content, count in (contents[side] - contents[other]).items():
            for _ in range(count):
                tally.add(ONLY[side], {"key": list(key), "row": list(content)})
