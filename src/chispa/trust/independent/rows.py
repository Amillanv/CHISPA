"""An independent reader of FIRMS and INPE rows: one raw row against the detections of the store.

It reads a raw file with the module csv and the store with SQL. It maps the provider codes with its
own reading of the provider documents (`docs/sources.md` 8.1 and 8.3), not with the parsers of
`sources/`. The caller gives the box of the region (west, south, east, north) and a connection to
the store, open for a read only. It reads files only. It was the parts B and D of
`direct_firms_inpe.py` in the record of 2026-12-01, with no request to a provider.
"""

import csv
import io
import sqlite3
import zipfile
from collections.abc import Iterator
from pathlib import Path

# The satellite codes of FIRMS and their platform names in the store.
FIRMS_PLATFORMS = {"N": "SNPP", "N20": "NOAA20", "N21": "NOAA21", "1": "NOAA20", "2": "NOAA21"}
FIRMS_PLATFORMS |= {"Aqua": "AQUA", "Terra": "TERRA", "A": "AQUA", "T": "TERRA"}
FIRMS_PLATFORMS |= {"G16": "GOES16", "G17": "GOES17", "G18": "GOES18", "G19": "GOES19"}
# The confidence of VIIRS. MODIS gives a percentage and GOES a mask class: not compared here.
# FIRMS writes -999 in `frp` for no value (`docs/sources.md` 8.1; the meaning is UNVERIFIED).
FIRMS_NO_FRP = "-999"
VIIRS_CONFIDENCE = {"l": "low", "n": "nominal", "h": "high"}
# The satellite names of INPE and their platform names in the store.
INPE_PLATFORMS = {
    "AQUA_M-T": "AQUA",
    "AQUA_M-M": "AQUA",
    "TERRA_M-T": "TERRA",
    "TERRA_M-M": "TERRA",
}
INPE_PLATFORMS |= {"NOAA-20": "NOAA20", "NOAA-21": "NOAA21", "NPP-375": "SNPP", "NPP-375D": "SNPP"}
INPE_PLATFORMS |= {
    "GOES-16": "GOES16",
    "GOES-19": "GOES19",
    "METOP-B": "METOPB",
    "METOP-C": "METOPC",
}
INPE_PLATFORMS |= {
    "NOAA-18": "NOAA18",
    "NOAA-19": "NOAA19",
    "NOAA-18D": "NOAA18",
    "NOAA-19D": "NOAA19",
}
QUERY = "SELECT platform, frp_mw, source_confidence FROM detections"
QUERY += " WHERE source = ? AND observed_at = ? AND lat = ? AND lon = ?"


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


def firms_in_store(row: dict, store: sqlite3.Connection, box: tuple) -> dict:
    """Return the outcome of one FIRMS row against the store, with the fields that differ."""
    lat, lon = float(row["latitude"]), float(row["longitude"])
    clock = f"{int(row['acq_time']):04d}"  # A number with no leading zeros: 513 is 05:13 UTC.
    when = f"{row['acq_date']}T{clock[:2]}:{clock[2:]}:00+00:00"
    platform = FIRMS_PLATFORMS.get(row["satellite"])
    confidence = (
        VIIRS_CONFIDENCE.get(row["confidence"]) if row.get("instrument") == "VIIRS" else None
    )
    frp = "" if (row.get("frp") or "").strip() == FIRMS_NO_FRP else row.get("frp")
    found = _outcome(store, ("firms", when, lat, lon), box, platform, frp)
    if found.get("store") and confidence is not None and found["store"][2] != confidence:
        found = found | {"outcome": "differs", "fields": [*found["fields"], "confidence"]}
    return found | ({} if confidence else {"not_compared": ["confidence"]})


def inpe_in_store(row: dict, store: sqlite3.Connection, box: tuple) -> dict:
    """Return the outcome of one INPE row against the store. A monthly file has `lat`, `lon`
    and `data_hora_gmt`; an annual file has `latitude`, `longitude` and `data_pas` (UTC)."""
    lat, lon = float(row.get("lat") or row["latitude"]), float(row.get("lon") or row["longitude"])
    text = (row.get("data_hora_gmt") or row["data_pas"]).strip()  # 2023-02-01 17:09:00
    when = f"{text[:10]}T{text[11:]}+00:00"
    platform = INPE_PLATFORMS.get(row["satelite"])
    return _outcome(store, ("inpe", when, lat, lon), box, platform, row.get("frp"))


def _outcome(store, key: tuple, box: tuple, platform: str | None, frp: str | None) -> dict:
    """Return the outcome of one raw row: outside the box, not used (a satellite that the store
    does not use), not in the store, agrees, or differs with the names of the fields."""
    west, south, east, north = box
    if not (south <= key[2] <= north and west <= key[3] <= east):
        return {"outcome": "outside the box"}
    if platform is None:
        return {"outcome": "not used"}
    rows = store.execute(QUERY, key).fetchall()
    chosen = [one for one in rows if one[0] == platform] or rows
    if not chosen:
        return {"outcome": "not in the store", "key": list(key)}
    fields = [] if chosen[0][0] == platform else ["platform"]
    value, stored = (frp or "").strip(), chosen[0][1]
    # The store keeps float() of the same text: an equal value is the same float, with no tolerance.
    same_frp = stored is None if not value else stored is not None and float(value) == stored
    fields += [] if same_frp else ["frp_mw"]
    return {
        "outcome": "differs" if fields else "agrees",
        "fields": fields,
        "store": list(chosen[0]),
    }
