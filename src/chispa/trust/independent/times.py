"""An independent reading of the time of availability of a detection: when CHISPA could use it.

The rules, from `docs/sources.md` 8.1 and 8.10 and the owner decision of 2026-11-24:

- An archive row has no time of a first view: the time is the observation plus the delay of its
  sensor family, and it is an estimate.
- A live GOES or INPE row has the time of its first view and the publication time of its file. A
  first view more than the late limit after the publication is a late read: the time is then the
  publication plus the normal wait, and it is an estimate.
- A live FIRMS row has no publication time. If its pass came more than the late limit after the
  newest earlier pass with no failure for its product (the poll log), the read was late: the time is
  the observation plus the delay, but not before that earlier pass and not after the first view.

The caller gives the values in a dictionary (`RULES` names them). It reads the poll logs only.
"""

import csv
from bisect import bisect_left, bisect_right
from datetime import UTC, datetime
from pathlib import Path

RULES = ("delays", "late", "normal_wait", "live_start")


def text(time: datetime) -> str:
    """Return a time in the one form of the store."""
    return time.astimezone(UTC).isoformat(timespec="seconds")


def archive(observed: str, family: str, rules: dict) -> tuple[str, int]:
    """Return the estimate of an archive row and the mark 1 of an estimate."""
    return text(datetime.fromisoformat(observed) + rules["delays"][family]), 1


def published_file(seen: str, published: str, rules: dict) -> tuple[str, int]:
    """Return the time of a live GOES or INPE row, and 1 if it is an estimate."""
    first, out = datetime.fromisoformat(seen), datetime.fromisoformat(published)
    if first - out > rules["late"]:
        return text(out + rules["normal_wait"]), 1
    return text(first), 0


class Passes:
    """The passes of the poller from the poll logs: the start of each pass, and for each FIRMS
    product the starts of the passes that read it with no failure."""

    def __init__(self, polls: Path) -> None:
        results: dict[str, dict[str, list[str]]] = {}
        for path in sorted(polls.glob("*.csv")):
            with path.open(newline="", encoding="utf-8") as file:
                for row in csv.DictReader(file):
                    started = results.setdefault(row["polled_at"], {})
                    if row["source"] == "firms":
                        started.setdefault(row["item"], []).append(row["result"])
        starts = sorted(results, key=datetime.fromisoformat)
        self.starts = [datetime.fromisoformat(start) for start in starts]
        self.read: dict[str, list[datetime]] = {}
        for start, moment in zip(starts, self.starts, strict=True):
            for product, outcomes in results[start].items():
                if all(outcome == "ok" for outcome in outcomes):
                    self.read.setdefault(product, []).append(moment)

    def answered_before(self, seen: datetime, product: str, rules: dict) -> datetime:
        """Return the start of the newest pass that read a product with no failure, before the
        pass that saw a row (the newest pass that started at or before the first view)."""
        index = bisect_right(self.starts, seen)
        if index == 0:
            return rules["live_start"]
        own = self.starts[index - 1]
        read = self.read.get(product, [])
        before = bisect_left(read, own)
        return read[before - 1] if before else rules["live_start"]


def firms_live(found: dict, product: str, passes: Passes, rules: dict) -> tuple[str, int]:
    """Return the time of a live FIRMS row, and 1 if it is an estimate."""
    seen = datetime.fromisoformat(found["first_seen_at"])
    answered = passes.answered_before(seen, product, rules)
    if seen - answered > rules["late"]:
        guess = (
            datetime.fromisoformat(found["observed_at"]) + rules["delays"][found["sensor_family"]]
        )
        return text(min(max(guess, answered), seen)), 1
    return text(seen), 0
