"""Tests of the download of the reference folder and of its anchor from the bucket.

A small answer stands in for the bucket: no test uses the network.
"""

import base64
import hashlib

import pytest

from chispa.sources import bucket

FILES = {
    "folder/zerotrust.yaml": b"version: 1",
    "folder/releases/1/raw/manifest.json": b"{}",
    "anchor/key.pub": b"ssh-ed25519 AAAA",
    "anchor/seals/1/seal": b"a signature",
}


class Answer:
    """One answer of the bucket: a list of objects, or the bytes of one object."""

    def __init__(self, items: list | None = None, data: bytes = b"") -> None:
        self.items, self.data = items, data

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return {"items": self.items}

    def iter_content(self, chunk_size: int) -> list[bytes]:
        return [self.data]

    def __enter__(self):
        return self

    def __exit__(self, *error) -> None:
        return None


@pytest.fixture
def served(monkeypatch) -> dict:
    """The files that the bucket serves below `reference/`. A test can change them."""
    files = dict(FILES)

    def get(url: str, params: dict | None = None, **more) -> Answer:
        if params is not None:
            assert params["prefix"] == "reference/"
            return Answer(
                [
                    {
                        "name": f"reference/{name}",
                        "size": str(len(data)),
                        "md5Hash": base64.b64encode(hashlib.md5(data).digest()).decode(),
                    }
                    for name, data in files.items()
                ]
            )
        return Answer(data=files[url.split("/reference/", 1)[1]])

    monkeypatch.setattr(bucket.requests, "get", get)
    return files


def test_the_reference_and_its_anchor_come_from_the_bucket_one_time(served, tmp_path):
    folder, anchor = tmp_path / "reference", tmp_path / "anchor"
    assert bucket.pull_reference(folder, anchor) == 4
    assert (folder / "releases" / "1" / "raw" / "manifest.json").read_bytes() == b"{}"
    assert (anchor / "seals" / "1" / "seal").read_bytes() == b"a signature"
    # A file that is here is not downloaded again: a file of the bucket never changes.
    served["folder/releases/2/release.json"] = b"new"
    assert bucket.pull_reference(folder, anchor) == 1


@pytest.mark.parametrize("name", ["folder/../../outside", "other/file", "anchor/"])
def test_a_name_out_of_the_two_folders_stops_the_download(served, tmp_path, name):
    served[name] = b"x"
    with pytest.raises(RuntimeError, match="do not use it"):
        bucket.pull_reference(tmp_path / "reference", tmp_path / "anchor")
    assert not (tmp_path / "outside").exists() and not (tmp_path / "anchor").exists()


def test_a_name_with_an_empty_part_writes_no_file_out_of_the_folder(served, tmp_path):
    # The review of pull request 70: this test fails on the code of commit d47c98e. The name
    # `folder//x` gave the path `/x`, which starts at the root of the disk.
    served[f"folder/{tmp_path}/outside"] = b"x"
    with pytest.raises(RuntimeError, match="do not use it"):
        bucket.pull_reference(tmp_path / "reference", tmp_path / "anchor")
    assert not (tmp_path / "outside").exists() and not (tmp_path / "anchor").exists()
