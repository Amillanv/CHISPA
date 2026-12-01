"""Tests of the independent reader of FIRMS and INPE rows (`trust/independent/rows.py`).

The store of a test holds the detections that the parsers of CHISPA make from the real sample
files of `tests/samples/`. The independent reader must agree with each used row of the box, and
it must name each field that differs. Each test makes its store in its own folder.
"""

import sqlite3
import zipfile
from collections import Counter
from pathlib import Path

from chispa import config
from chispa.fusion.store import add_detections, open_store
from chispa.sources import firms, inpe
from chispa.trust.independent import rows

SAMPLES = Path(__file__).parent / "samples"
FIRMS_FILES = {"firms_VIIRS_SNPP_SP.csv": "VIIRS_SNPP_SP", "firms_MODIS_SP.csv": "MODIS_SP"}
FIRMS_FILES |= {"firms_GOES_NRT.csv": "GOES_NRT"}
INPE_FILES = ("inpe_202302.csv", "inpe_anual_sample.csv")  # A monthly and an annual form.
BOX = config.PANTANAL_BOX


def make_store(tmp_path) -> Path:
    path = tmp_path / "store.sqlite"
    connection = open_store(path)
    for name, product in FIRMS_FILES.items():
        add_detections(connection, firms.parse_file(SAMPLES / name, product)[0])
    for name in INPE_FILES:
        add_detections(connection, inpe.parse_file(SAMPLES / name)[0])
    connection.close()
    return path


def read_only(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def outcomes(store: sqlite3.Connection) -> Counter:
    found = Counter()
    for name in FIRMS_FILES:
        for row in rows.read_rows(SAMPLES / name):
            found[("firms", rows.firms_in_store(row, store, BOX)["outcome"])] += 1
    for name in INPE_FILES:
        for row in rows.read_rows(SAMPLES / name):
            found[("inpe", rows.inpe_in_store(row, store, BOX)["outcome"])] += 1
    return found


def test_the_reader_agrees_with_the_parsers_on_each_used_row_of_the_samples(tmp_path):
    found = outcomes(read_only(make_store(tmp_path)))
    assert found[("firms", "agrees")] >= 10 and found[("inpe", "agrees")] >= 3, found
    allowed = {"agrees", "outside the box", "not used"}
    assert {outcome for _, outcome in found} <= allowed, found


def test_each_field_that_differs_is_named_and_an_absent_row_is_not_in_the_store(tmp_path):
    path = make_store(tmp_path)
    viirs, modis = (rows.read_rows(SAMPLES / name)[0] for name in FIRMS_FILES if "GOES" not in name)
    with sqlite3.connect(path) as store:
        store.execute("UPDATE detections SET frp_mw = frp_mw + 1 WHERE source = 'firms'")
        store.execute("UPDATE detections SET source_confidence = 'high' WHERE platform = 'SNPP'")
        store.execute("UPDATE detections SET platform = 'AQUA' WHERE platform = 'TERRA'")
    store = read_only(path)
    assert rows.firms_in_store(viirs, store, BOX)["fields"] == ["frp_mw", "confidence"]
    found = rows.firms_in_store(modis, store, BOX)
    assert found["fields"] == ["platform", "frp_mw"] and found["not_compared"] == ["confidence"]
    with sqlite3.connect(path) as writer:
        writer.execute("DELETE FROM detections WHERE source = 'inpe'")
    assert {key[1] for key in outcomes(read_only(path)) if key[0] == "inpe"} <= {
        "not in the store",
        "outside the box",
        "not used",
    }


def test_a_zip_file_gives_the_rows_of_its_one_member(tmp_path):
    archive = tmp_path / "focos_mensal_br_202302.zip"
    with zipfile.ZipFile(archive, "w") as writer:
        writer.writestr("focos_mensal_br_202302.csv", (SAMPLES / "inpe_202302.csv").read_bytes())
    assert rows.read_rows(archive) == rows.read_rows(SAMPLES / "inpe_202302.csv")
