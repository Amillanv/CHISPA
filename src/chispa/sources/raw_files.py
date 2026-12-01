"""The families of the raw files, and the structure checks of a raw file.

Each raw file is in a family. The role of a family says what the writers do with its files: write
a file one time, add rows at its end, write it again as it grows, or write it again on purpose.
The check of the raw files (`raw_check.py`) uses these rules. This module reads files only.
"""

import csv
import gzip
import hashlib
import io
import json
import re
import zipfile
import zlib
from dataclasses import dataclass

import numpy as np

from chispa.sources import goes, openmeteo, weather

# The role of a family: how a file of it can change after its first write.
FIXED = "fixed"  # Written one time. It must stay the same.
LOG = "log"  # A CSV log that only gets rows at its end (`polls.append_rows`).
GROWING = (
    "growing"  # Written again as a whole for each new scan, with its old scans (`live._add_mask`).
)
MUTABLE = (
    "mutable"  # Written again on purpose: the weather of the month in progress (`weather.py`).
)
TEMPORARY = "temporary"  # A write in progress, or a write that stopped. It is not a raw file.
RETIRED = "retired"  # Written one time. No code writes or reads it now.
IGNORED = "ignored"  # A file of the operating system. It is not data.

DAY = r"(?P<day>\d{4}-\d{2}-\d{2})"
YEAR = r"(?P<year>\d{4})"
TIMES = ("first_seen_at", "published_at")  # The times that the poller adds to a row (`live.py`).
ANY = "..."  # In the header of a family: any number of fields at this position.
MASK_FIELDS = ("observed_at", *goes.MASK_GROUPS, "not_processed", *TIMES)
CHECK_ERRORS = (ValueError, OSError, EOFError, zipfile.BadZipFile, zlib.error, csv.Error, KeyError)


@dataclass(frozen=True)
class Family:
    """The files of one kind. `pattern` is a full match on the path below the raw folder."""

    name: str
    pattern: str
    role: str
    content: str = ""  # csv, npz, zip, json or gz. Empty: no structure check.
    fields: tuple[str, ...] = ()  # The header of a CSV file, or the arrays of an NPZ file.
    ends_in_line: bool = True  # False: the source gives the file with no line end at its end.


_MONTH = rf"{YEAR}/\d{{2}}\.npz"
_PART = re.escape(weather.PART)
_ASKED = re.escape(openmeteo.ASKED)
_INPE_ZIP = r"inpe/focos_(mensal_br_|br_todos-sats_)(?P<year>\d{4})(\d{2})?\.zip"
_PREVIOUS = rf"openmeteo_previous/{YEAR}/\d{{4}}-\d{{2}}-\d{{2}}_[0-9a-f]{{8}}\.json"
_TEN_MINUTES = rf"live/inpe_files/{DAY}/focos_10min_\d{{8}}_\d{{4}}\.csv\.gz"
_TEMPORARY = r"(.+/)?([^/]+\.part|[^/]+\.part\.npz|\.[^/]+\.[A-Za-z0-9]{6})"
FIRMS_HEADER = ("latitude", "longitude", ANY)
LIVE_FIRMS_HEADER = ("latitude", "longitude", ANY, "first_seen_at")
INPE_HEADER = ("lat", "lon", "satelite", "data", *TIMES)
POLLS_HEADER = ("polled_at", "source", "item", "result", "new_rows")
TEXTS_HEADER = ("sent_at", "kind", "result", "note", "text")
# The first family that matches a path is its family: the specific names come before the
# temporary names. Thus the weather of the month in progress is not a stopped download.
FAMILIES = (
    Family("firms", rf"firms/[A-Z0-9_]+/{DAY}_\d+d\.csv", FIXED, "csv", FIRMS_HEADER, False),
    Family("goes", rf"goes/{DAY}\.csv", FIXED, "csv", tuple(goes.COLUMNS)),
    Family("goes_mask", rf"goes_mask/{YEAR}/{DAY}\.npz", FIXED, "npz", ("times", "mask")),
    Family("goes_mask_grid", r"goes_mask/grid\.npz", FIXED, "npz", ("lat", "lon")),
    Family("inpe_csv", r"inpe/focos_mensal_br_(?P<year>\d{4})\d{2}\.csv", FIXED, "csv"),
    Family("inpe_zip", _INPE_ZIP, FIXED, "zip"),
    Family("scars", rf"scars/{YEAR}/r\d{{5}}_c\d{{5}}\.npz", FIXED, "npz", ("month",)),
    Family("burnday", rf"burnday/{_MONTH}", FIXED, "npz", ("day", "uncertainty")),
    Family("burned", rf"burned/{YEAR}\.npz", FIXED, "npz", ("percent",)),
    Family("landcover", rf"landcover/{YEAR}\.npz", FIXED, "npz", ("cover",)),
    Family("settlements", r"settlements/people_\d{4}\.npz", FIXED, "npz", ("people",)),
    Family("buildings", r"buildings/buildings\.npz", FIXED, "npz", ("buildings",)),
    Family("protected", r"protected/areas\.npz", FIXED, "npz", ("indigenous", "protected")),
    Family("protected_names", r"protected/areas\.json", FIXED, "json"),
    Family("border", r"border/pantanal\.geojson", FIXED, "json"),
    Family("osm", r"osm/[a-z_]+\.json", FIXED, "json"),
    Family("passes", rf"passes/{YEAR}/[A-Z0-9]+\.json", FIXED, "json"),
    Family("monitor", rf"monitor/{YEAR}-\d{{2}}/r\d{{5}}_c\d{{5}}\.npz", FIXED, "npz", ("month",)),
    Family("monitor_times", r"monitor/\d{4}-\d{2}/published\.json", FIXED, "json"),
    Family("weather", rf"weather/{_MONTH}", FIXED, "npz", weather.MEASURES),
    Family("wind", rf"wind/{_MONTH}", FIXED, "npz", ("wind",)),
    Family("weather_part", rf"weather/{_MONTH}{_PART}", MUTABLE, "npz", weather.MEASURES),
    Family("wind_part", rf"wind/{_MONTH}{_PART}", MUTABLE, "npz", ("wind",)),
    Family("openmeteo", rf"openmeteo/{DAY}T\d{{6}}\.json", FIXED, "json"),
    Family("openmeteo_asked", rf"openmeteo/{DAY}T\d{{6}}{_ASKED}", FIXED, "json"),
    Family("openmeteo_previous", _PREVIOUS, RETIRED, "json"),
    Family("river", rf"river/{YEAR}\.xml", RETIRED),
    Family("live_firms", rf"live/firms/[A-Z0-9_]+/{DAY}\.csv", LOG, "csv", LIVE_FIRMS_HEADER),
    Family("live_goes", rf"live/goes/{DAY}\.csv", LOG, "csv", (*goes.COLUMNS, *TIMES)),
    Family("live_goes_mask", rf"live/goes_mask/{DAY}\.csv", LOG, "csv", MASK_FIELDS),
    Family("live_mask", rf"live/goes_mask/{YEAR}/{DAY}\.npz", GROWING, "npz", ("times", "mask")),
    Family("live_mask_grid", r"live/goes_mask/grid\.npz", FIXED, "npz", ("lat", "lon")),
    Family("live_inpe", rf"live/inpe/{DAY}\.csv", LOG, "csv", INPE_HEADER),
    Family("live_inpe_list", rf"live/inpe_files/{DAY}\.csv", LOG, "csv", ("file", *TIMES)),
    Family("live_inpe_file", _TEN_MINUTES, FIXED, "gz"),
    Family("live_polls", rf"live/polls/{DAY}\.csv", LOG, "csv", POLLS_HEADER),
    Family("live_texts", rf"live/texts/{DAY}\.csv", LOG, "csv", TEXTS_HEADER),
    Family("system", r"(.+/)?\.DS_Store", IGNORED),
    # A download of `bucket.py`, `inpe.py` or `osm.py`, a mask of `live.py`, or a copy of rsync.
    Family("temporary", _TEMPORARY, TEMPORARY),
)
_PATTERNS = tuple((family, re.compile(family.pattern)) for family in FAMILIES)
FAMILY = {family.name: family for family in FAMILIES}


def family_of(path: str) -> tuple[Family | None, dict[str, str]]:
    """Return the family of a path below the raw folder and the named parts of its name.

    None: no family has this name.
    """
    for family, pattern in _PATTERNS:
        found = pattern.fullmatch(path)
        if found:
            return family, {key: value for key, value in found.groupdict().items() if value}
    return None, {}


def structure(family: Family, file: io.BufferedIOBase) -> list[str]:
    """Return the structure problems of one open file of a family. An empty list: none found."""
    try:
        if family.content == "csv":
            return _csv_problems(family, file)
        if family.content in ("npz", "zip"):
            return _zip_problems(family, file)
        if family.content == "json":
            json.loads(file.read())
        elif family.content == "gz":
            with gzip.GzipFile(fileobj=file) as stream:
                while stream.read(1 << 20):
                    pass
    except CHECK_ERRORS as error:
        return [f"the file cannot be read: {type(error).__name__}: {str(error)[:120]}"]
    return []


def _csv_problems(family: Family, file: io.BufferedIOBase) -> list[str]:
    file.seek(0, io.SEEK_END)
    size = file.tell()
    file.seek(max(size - 1, 0))
    last = file.read(1)
    file.seek(0)
    text = io.TextIOWrapper(file, encoding="utf-8", newline="")
    rows = csv.reader(text)
    header = next(rows, None)
    problems = []
    if header is None:
        problems.append("the file has no header line")
    elif not header_agrees(family.fields, header):
        problems.append(f"the header is not that of the family: {','.join(header)[:120]}")
    bad = [number for number, row in enumerate(rows, start=2) if header and len(row) != len(header)]
    text.detach()
    if bad:
        problems.append(
            f"{len(bad)} rows have a different number of fields, first at line {bad[0]}"
        )
    if family.ends_in_line and last != b"\n":
        problems.append("the last line has no line end: a write stopped in the middle")
    return problems


def header_agrees(rule: tuple[str, ...], header: list[str]) -> bool:
    """Return True if a header agrees with the rule of a family. `ANY` stands for any fields."""
    if not rule:
        return True
    if ANY not in rule:
        return tuple(header) == rule
    start, end = rule[: rule.index(ANY)], rule[rule.index(ANY) + 1 :]
    return (
        len(header) >= len(start) + len(end)
        and tuple(header[: len(start)]) == start
        and tuple(header[len(header) - len(end) :]) == end
    )


def _zip_problems(family: Family, file: io.BufferedIOBase) -> list[str]:
    with zipfile.ZipFile(file) as archive:
        broken = archive.testzip()
        if broken is not None:
            return [f"the member {broken} has a bad CRC"]
        if family.content != "npz":
            return []
        arrays = {
            info.filename.removesuffix(".npy"): _array_header(archive, info)
            for info in archive.infolist()
        }
    problems = [f"the array {name} is absent" for name in family.fields if name not in arrays]
    problems += [
        f"the array {name} holds objects" for name, (_, kind) in arrays.items() if kind.hasobject
    ]
    rule = SHAPES.get(family.name)
    return problems or (rule(arrays) if rule else [])


def _array_header(archive: zipfile.ZipFile, info: zipfile.ZipInfo) -> tuple[tuple, np.dtype]:
    """Return the shape and the type of one array of an NPZ file. It loads no data and no object."""
    with archive.open(info) as member:
        version = np.lib.format.read_magic(member)
        readers = {
            (1, 0): np.lib.format.read_array_header_1_0,
            (2, 0): np.lib.format.read_array_header_2_0,
        }
        if version not in readers:
            raise ValueError(f"{info.filename} has the format version {version}")
        shape, _, kind = readers[version](member)
    return shape, kind


def _weather_shapes(arrays: dict) -> list[str]:
    grid = weather.weather_grid()
    days = {shape[0] for shape, _ in arrays.values() if shape}
    good = all(
        shape[1:] == (grid.height, grid.width) and kind == np.float32
        for shape, kind in arrays.values()
    )
    return [] if good and len(days) == 1 else ["the measures are not days on the weather grid"]


def _wind_shapes(arrays: dict) -> list[str]:
    grid, (shape, kind) = weather.weather_grid(), arrays["wind"]
    blocks = 24 // weather.BLOCK_HOURS
    good = len(shape) == 4 and shape[0] % blocks == 0 and kind == np.float32
    good = good and shape[1:] == (len(weather.WIND), grid.height, grid.width)
    return [] if good else ["the wind is not blocks of 6 hours on the weather grid"]


def _mask_shapes(arrays: dict) -> list[str]:
    rows, cols = (part.stop - part.start for part in goes.MASK_WINDOW)
    shape, kind = arrays["mask"]
    scans = shape[0] if shape else -1
    others = {name: value for name, value in arrays.items() if name != "mask"}
    good = shape[1:] == (rows, cols) and kind == np.uint8
    good = good and set(arrays) <= {"times", "mask", "seen", "published"}
    good = good and all(value[0] == (scans,) for value in others.values())
    return [] if good else ["the arrays are not one time and one mask for each scan"]


SHAPES = {
    "weather": _weather_shapes,
    "weather_part": _weather_shapes,
    "wind": _wind_shapes,
    "wind_part": _wind_shapes,
    "live_mask": _mask_shapes,
}


def days_of(family: Family, file: io.BufferedIOBase) -> int:
    """Return the number of days in a weather file or a wind file."""
    with zipfile.ZipFile(file) as archive:
        name = "wind.npy" if family.fields == ("wind",) else f"{weather.MEASURES[0]}.npy"
        shape, _ = _array_header(archive, archive.getinfo(name))
    return shape[0] // (24 // weather.BLOCK_HOURS) if name == "wind.npy" else shape[0]


def scan_digests(file: io.BufferedIOBase) -> list[str]:
    """Return one SHA-256 for each scan of a live mask file, in the sequence of the file.

    A digest covers the scan time, the two times of the poller, and the mask. A manifest of
    schema 2 holds these digests: then a check can show that the old scans did not change.
    The text before the mask is JSON: [time, seen or null, published or null, shape, type].
    """
    saved = np.load(file, allow_pickle=False)
    times, masks = saved["times"], saved["mask"]
    seen = saved["seen"] if "seen" in saved.files else [None] * len(times)
    published = saved["published"] if "published" in saved.files else [None] * len(times)
    digests = []
    for time, first, made, mask in zip(times, seen, published, masks, strict=True):
        head = [str(time), _text(first), _text(made), list(mask.shape), mask.dtype.str]
        data = json.dumps(head, separators=(",", ":")).encode() + b"\n"
        digests.append(hashlib.sha256(data + np.ascontiguousarray(mask).tobytes()).hexdigest())
    return digests


def _text(value: object) -> str | None:
    return None if value is None else str(value)
