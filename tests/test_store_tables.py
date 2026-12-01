"""Tests of the tables that the checks of the store know (`trust/store_tables.py`).

The checks read SQL only, thus their list of tables, columns and indexes must agree with the store
that `fusion/store.py` makes. Each test makes its store in its own folder.
"""

from chispa.fusion.store import open_store
from chispa.trust.store_tables import INDEXES, TABLES, columns, connect, objects


def test_the_tables_of_the_checks_agree_with_the_schema_of_the_store(tmp_path):
    # Found on 2026-12-01 on the store in use: the first list had the detection columns in the
    # sequence of the key, not in the sequence of the table, and each store failed the check.
    open_store(tmp_path / "store.sqlite").close()
    store = connect(tmp_path / "store.sqlite")
    made = objects(store)
    assert {name for name, (kind, _) in made.items() if kind == "table"} == set(TABLES)
    assert {name: table for name, (kind, table) in made.items() if kind == "index"} == INDEXES
    for table, spec in TABLES.items():
        assert columns(store, table) == spec["columns"], table
        assert set(spec["unique"]) <= set(spec["columns"]) and set(spec["times"]) <= set(
            spec["columns"]
        )
