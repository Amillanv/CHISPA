"""An independent reader of the raw rows of FIRMS, INPE and NOAA GOES: for each row, the detection
that the store must hold, or the reason why it holds none.

It reads a raw file with the module csv. It maps the provider codes with its own reading of the
provider documents (`docs/sources.md` 8.1, 8.2, 8.3 and 8.10), not with the parsers of `sources/`.
The caller gives the values of the rules in a dictionary (`RULES` names them): the box of the
region (west, south, east, north), the footprints and the confidence limits. `times.py` gives the
time of availability. It reads files only. Its first form was the parts B and D of
`direct_firms_inpe.py` in the record of 2026-12-01.
"""

import csv
import io
import re
import zipfile
from collections.abc import Iterator
from pathlib import Path

RULES = ("box", "modis_nominal_from", "modis_high_from", "goes_footprint_m", "inpe_footprint_m")
OUTSIDE, NOT_USED, NOT_VALID, KEPT = "outside the box", "not used", "not valid", "kept"
# The satellite codes of FIRMS and their platform names in the store.
FIRMS_PLATFORMS = {"N": "SNPP", "N20": "NOAA20", "N21": "NOAA21", "1": "NOAA20", "2": "NOAA21"}
FIRMS_PLATFORMS |= {"Aqua": "AQUA", "Terra": "TERRA", "A": "AQUA", "T": "TERRA"}
FIRMS_PLATFORMS |= {"G16": "GOES16", "G17": "GOES17", "G18": "GOES18", "G19": "GOES19"}
# The sensor family of a product, by the first word of its name (8.1). The field `instrument`
# must agree when it has a value: a GOES row has none.
PRODUCT_FAMILIES = {"VIIRS": "viirs", "MODIS": "modis", "GOES": "abi"}
FIRMS_FAMILIES = {"VIIRS": "viirs", "MODIS": "modis", "ABI": "abi"}
VIIRS_CONFIDENCE = {"l": "low", "n": "nominal", "h": "high"}
# FIRMS writes -999 in `frp` for no value (`docs/sources.md` 8.1; the meaning is UNVERIFIED).
FIRMS_NO_FRP = "-999"
# The GOES mask classes that FIRMS and the gap fill keep: good and saturated fire pixels (8.2).
# CHISPA gives each of them the confidence "nominal".
GOES_CLASSES = {10.0, 11.0, 30.0, 31.0}
# The satellite names of INPE: (the sensor family, the platform name in the store). METOP and
# NOAA-18 and NOAA-19 carry AVHRR (8.3). The meaning of the suffixes D, M-M and M-T is UNVERIFIED.
INPE_SATELLITES = {"AQUA_M-T": ("modis", "AQUA"), "AQUA_M-M": ("modis", "AQUA")}
INPE_SATELLITES |= {"TERRA_M-T": ("modis", "TERRA"), "TERRA_M-M": ("modis", "TERRA")}
INPE_SATELLITES |= {"NOAA-20": ("viirs", "NOAA20"), "NOAA-21": ("viirs", "NOAA21")}
INPE_SATELLITES |= {"NPP-375": ("viirs", "SNPP"), "NPP-375D": ("viirs", "SNPP")}
INPE_SATELLITES |= {"GOES-16": ("abi", "GOES16"), "GOES-19": ("abi", "GOES19")}
INPE_SATELLITES |= {"METOP-B": ("avhrr", "METOPB"), "METOP-C": ("avhrr", "METOPC")}
INPE_SATELLITES |= {"NOAA-18": ("avhrr", "NOAA18"), "NOAA-18D": ("avhrr", "NOAA18")}
INPE_SATELLITES |= {"NOAA-19": ("avhrr", "NOAA19"), "NOAA-19D": ("avhrr", "NOAA19")}
# A UTC time as the providers and the logs write it: a date, a space or T, hours and minutes,
# seconds if there are some, and a UTC offset if there is one.
TIME = re.compile(r"(\d{4}-\d{2}-\d{2})[ T](\d{2}):(\d{2})(?::(\d{2}))?(?:\+00:00|Z)?")
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
# The errors of a row that the reader cannot read. A short row of a cut file has None values.
NOT_READ = (KeyError, ValueError, TypeError)


def iter_rows(path: Path) -> Iterator[dict]:
    """Give the rows of one raw CSV file, or of the one CSV member of a ZIP file, one at a time.
    A monthly INPE file can have 389 MB: the reader does not keep the file in memory."""
    if path.suffix == ".zip":
        with zipfile.ZipFile(path) as archive:
            [member] = archive.namelist()
            with archive.open(member) as raw:
                yield from _rows_of(raw)
    else:
        with path.open("rb") as raw:
            yield from _rows_of(raw)


def _rows_of(raw: io.BufferedIOBase) -> Iterator[dict]:
    text = io.TextIOWrapper(raw, encoding="utf-8", errors="surrogateescape", newline="")
    try:
        yield from csv.DictReader(text)
    finally:
        text.detach()  # The caller closes the file.


def utc_text(text: str) -> str:
    """Return a UTC time in the one form of the store: 2023-02-01T17:09:00+00:00."""
    match = TIME.fullmatch(text.strip()) if isinstance(text, str) else None  # None: a short row.
    if match is None:
        raise ValueError(f"not a UTC time: {text!r}")
    day, hours, minutes, seconds = match.groups()
    return f"{day}T{hours}:{minutes}:{seconds or '00'}+00:00"


def firms_row(row: dict, product: str, rules: dict) -> dict:
    """Return the outcome and the detection of one FIRMS row of a product. The product name gives
    the sensor family: a GOES row has no `instrument`. The time of a first view is in a live log
    only (`first_seen_at`). A request is for the box: a row outside it is a finding to examine."""
    family = PRODUCT_FAMILIES.get(product.split("_")[0])
    try:
        clock = f"{int(row['acq_time']):04d}"  # A number with no leading zeros: 513 is 05:13 UTC.
        found = _place("firms", f"{row['acq_date']}T{clock[:2]}:{clock[2:]}", row)
        found |= {"sensor_family": family, "platform": FIRMS_PLATFORMS.get(_text(row, "satellite"))}
        if found["platform"] is None:
            return {"outcome": NOT_USED, "detection": found}
        if row["instrument"] and FIRMS_FAMILIES.get(row["instrument"]) != family:
            raise ValueError(f"the instrument {row['instrument']} in the product {product}")
        found["source_confidence"] = _firms_confidence(row, family, rules)
        frp = _text(row, "frp")
        found["frp_mw"] = None if frp == FIRMS_NO_FRP else float(frp)
        found["footprint_m"] = _firms_footprint(row, family, rules)
    except NOT_READ as error:
        return {"outcome": NOT_VALID, "why": f"{type(error).__name__}: {error}"}
    return _outcome(found, rules, row)


def _firms_confidence(row: dict, family: str, rules: dict) -> str:
    """VIIRS: l, n or h. MODIS: a percentage with two limits (UNVERIFIED). GOES: a mask class."""
    value = _text(row, "confidence")
    if family == "viirs":
        return VIIRS_CONFIDENCE[value]
    if family == "abi":
        return _goes_confidence(value)
    percent = float(value)
    if percent >= rules["modis_high_from"]:
        return "high"
    return "nominal" if percent >= rules["modis_nominal_from"] else "low"


def _firms_footprint(row: dict, family: str, rules: dict) -> float:
    """GOES: one radius for the region. VIIRS and MODIS: half the larger side of the pixel, from
    `scan` and `track` in kilometres."""
    if family == "abi":
        return rules["goes_footprint_m"]
    return max(float(row["scan"]), float(row["track"])) * 1000 / 2


def inpe_row(row: dict, rules: dict) -> dict:
    """Return the outcome and the detection of one INPE row. A file of INPE is for all of Brazil:
    the box comes first. A monthly file has `lat`, `lon` and `data_hora_gmt`, an annual file
    `latitude`, `longitude` and `data_pas`, and a live log `data`."""
    try:
        lat, lon = _position(row)
    except NOT_READ as error:
        return {"outcome": NOT_VALID, "why": f"{type(error).__name__}: {error}"}
    west, south, east, north = rules["box"]
    if not (south <= lat <= north and west <= lon <= east):
        return {"outcome": OUTSIDE}
    try:
        family, platform = INPE_SATELLITES.get(_text(row, "satelite"), (None, None))
        time = (row.get("data_hora_gmt") or row.get("data_pas") or _text(row, "data")).strip()
        # A 10-minute file with each row at 00:00 UTC has only the date (docs/sources.md 8.10).
        time = f"{time} 00:00:00" if DAY.fullmatch(time) else time
        found = _place("inpe", time, row)
        found |= {"sensor_family": family, "platform": platform, "source_confidence": "nominal"}
        if platform is None:
            return {"outcome": NOT_USED, "detection": found}
        frp = (row.get("frp") or "").strip()
        found["frp_mw"] = float(frp) if frp else None
        found["footprint_m"] = rules["inpe_footprint_m"][family]
    except NOT_READ as error:
        return {"outcome": NOT_VALID, "why": f"{type(error).__name__}: {error}"}
    return _outcome(found, rules, row)


def goes_row(row: dict, platform: str, rules: dict) -> dict:
    """Return the outcome and the detection of one row of a CSV file of NOAA GOES pixels: the gap
    fill of 2024 (GOES-16) or a live log (GOES-19). The caller gives the platform of the file."""
    try:
        found = _place("noaa", row["observed_at"], row)
        frp = _text(row, "frp_mw")
        found |= {"sensor_family": "abi", "platform": platform}
        found["source_confidence"] = _goes_confidence(row["mask"])
        found |= {"frp_mw": float(frp) if frp else None, "footprint_m": rules["goes_footprint_m"]}
    except NOT_READ as error:
        return {"outcome": NOT_VALID, "why": f"{type(error).__name__}: {error}"}
    return _outcome(found, rules, row)


def _goes_confidence(value: str) -> str:
    """A GOES mask class, written 30 or 30.0000: only the classes of fire pixels are kept."""
    number = float(value)
    if number not in GOES_CLASSES:
        raise ValueError(f"a GOES mask class that is not a fire pixel: {value}")
    return "nominal"


def _text(row: dict, name: str) -> str:
    """Return the text of a field. A short row of a cut file has None in its last fields."""
    value = row[name]
    if value is None:
        raise ValueError(f"no value in the field {name}: a short row")
    return value.strip()


def _position(row: dict) -> tuple[float, float]:
    """Return lat, lon. An INPE annual file has the full words, with spaces around the values."""
    lat = row["lat"] if "lat" in row else row["latitude"]
    lon = row["lon"] if "lon" in row else row["longitude"]
    return float(lat), float(lon)


def _place(source: str, time: str, row: dict) -> dict:
    """Return the source, the observation time and the position of a row: the key of the store
    with no platform."""
    lat, lon = _position(row)
    return {"source": source, "observed_at": utc_text(time), "lat": lat, "lon": lon}


def _outcome(found: dict, rules: dict, row: dict) -> dict:
    """Give the outcome of a row with a place and a platform: outside the box, or kept. The row
    keeps the times of a live log for `times.py`."""
    found |= {name: row.get(name) or None for name in ("first_seen_at", "published_at")}
    west, south, east, north = rules["box"]
    if not (south <= found["lat"] <= north and west <= found["lon"] <= east):
        return {"outcome": OUTSIDE, "detection": found}
    return {"outcome": KEPT, "detection": found}
