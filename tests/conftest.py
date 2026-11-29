"""What each test gets: the data folders of the test, not those of this computer.

A test that forgets one path must not read or write the store, the answer files or a log of
this computer: each path of `config.py` in the data folder goes to the folder of the test.
"""

from pathlib import Path

import pytest

from chispa import config


@pytest.fixture(autouse=True)
def data_of_the_test(monkeypatch, tmp_path):
    for name, value in list(vars(config).items()):
        if isinstance(value, Path) and config.DATA_DIR in (value, *value.parents):
            monkeypatch.setattr(config, name, tmp_path / value.relative_to(config.DATA_DIR))
