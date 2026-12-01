"""Tests of the isolation of the tests: a test cannot change the operational data of this computer.

The first test finds the defect of the first fixture: that fixture moved only `DATA_DIR`. The
other tests do a check of the audit hook of `conftest.py`. Each target is in a folder that does
not exist: thus with no hook a write fails with FileNotFoundError, and it makes no file.
"""

import importlib.util
import os
import sqlite3
from pathlib import Path

import pytest

from chispa import config

REPOSITORY = Path(__file__).resolve().parent.parent


def paths_on_disk() -> dict[str, Path]:
    """Return each path of `config.py` as the file gives it, with no change by a test."""
    spec = importlib.util.spec_from_file_location("config_on_disk", config.__file__)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return {name: value for name, value in vars(module).items() if isinstance(value, Path)}


def test_each_path_of_the_configuration_is_in_the_folder_of_the_test(tmp_path):
    paths = paths_on_disk()
    assert {"DATA_DIR", "RAW_DIR", "STORE_PATH", "RESULTS_DIR", "ANSWERS_DIR"} <= set(paths)
    folder = Path(os.path.realpath(tmp_path))
    for name in paths:
        assert Path(os.path.realpath(getattr(config, name))).is_relative_to(folder), name


@pytest.mark.parametrize("operational", ["data", "results", "data/raw/live"])
def test_a_change_of_the_operational_data_stops_the_test(operational, tmp_path):
    target = REPOSITORY / operational / "a folder that does not exist" / "file.csv"
    with pytest.raises(PermissionError):
        target.write_text("x")
    with pytest.raises(PermissionError):
        open(target, "a")
    with pytest.raises(PermissionError):
        os.open(target, os.O_WRONLY | os.O_CREAT)
    with pytest.raises(PermissionError):
        os.mkdir(target)
    with pytest.raises(PermissionError):
        sqlite3.connect(target)
    source = tmp_path / "file.csv"
    source.write_text("x")
    with pytest.raises(PermissionError):
        os.replace(source, target)
    assert not target.parent.exists() and source.exists()


def test_a_read_of_the_repository_and_a_write_to_the_test_folder_go_on(tmp_path):
    assert (REPOSITORY / "pyproject.toml").read_text()
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "file.csv").write_text("x")
    sqlite3.connect(tmp_path / "data" / "store.sqlite").close()
