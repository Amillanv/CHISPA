"""The two commands of the trust of the raw files: `chispa raw-check` and `chispa manifest`.

`raw-check` does the check and changes no file. With `--known` it marks the findings that a person
examined (`known.py`). `manifest` writes one candidate manifest of schema 2
to a new file outside the repository and the trust folder: a person reviews it, and only a
person installs and approves it.
"""

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from chispa.trust import known, raw_candidate, raw_check
from chispa.trust.raw_manifest import ManifestError

# A candidate manifest must go in neither of these folders.
REPOSITORY, TRUST = Path(__file__).resolve().parents[3], Path("/Library/CHISPA-trust")


def add_commands(commands: argparse._SubParsersAction) -> None:
    """Add the commands raw-check and manifest to the command line."""
    trust = commands.add_parser(
        "raw-check"
    )  # A diagnostic of one stage: `chispa verify` is the command.
    trust.add_argument("--manifest", type=Path, required=True, help="The manifest file to use.")
    trust.add_argument("--sha256", help="The SHA-256 of the manifest from its approval record.")
    trust.add_argument("--bucket", action="store_true", help="Also compare the bucket objects.")
    trust.add_argument("--json", action="store_true", help="Give the report as JSON.")
    trust.add_argument("--copy", type=Path, help="The raw folder of a copy from the providers.")
    trust.add_argument("--scope", type=Path, help="The scope of the copy, written before it.")
    listed = "A frozen file of the findings that a person examined, each with its evidence."
    trust.add_argument("--known", type=Path, help=listed)
    nominee = commands.add_parser("manifest", help="Write a candidate manifest of schema 2.")
    nominee.add_argument("--parent", type=Path, required=True, help="The approved manifest.")
    nominee.add_argument("--sha256", required=True, help="The SHA-256 of its approval record.")
    nominee.add_argument(
        "--out", type=Path, required=True, help="A new file outside the repository."
    )
    nominee.add_argument("--evidence", type=Path, help="The unresolved differences and provenance.")


def run(chosen: argparse.Namespace, raw_dir: Path) -> None:
    """Run the command raw-check or manifest on the raw folder."""
    (run_verify if chosen.command == "raw-check" else run_manifest)(chosen, raw_dir)


def run_verify(chosen: argparse.Namespace, raw_dir: Path) -> None:
    """Do the check of the raw files, give the report, and stop with its exit code.

    The code is 0 for a pass, 3 for a check that is not complete or a finding to examine, 4 for
    a failure, and 1 if the check cannot run. The check changes no file. With `--copy`, an
    unexplained difference is a failure, and a provider revision or an incomplete file is 3.
    With `--known`, each finding to act on is known or unexpected; the code does not change.
    """
    if (chosen.copy is None) != (chosen.scope is None):
        raise SystemExit("Give --copy and --scope together.")
    try:
        listed = known.read_known(chosen.known, raw_check.AREAS) if chosen.known else None
    except ManifestError as error:
        raise SystemExit(f"{raw_check.NOT_DONE} {error}") from None
    copy = None if chosen.copy is None else (chosen.copy, chosen.scope)
    found = raw_check.run(raw_dir, chosen.manifest, chosen.sha256, chosen.bucket, copy)
    if isinstance(found, str):
        raise SystemExit(found)
    found = known.mark(found, listed) if listed else found
    if chosen.json:
        print(raw_check.to_json(found))
    else:
        print("\n".join([raw_check.to_text(found), *(known.to_text(found) if listed else [])]))
    raise SystemExit(found["code"])


def run_manifest(chosen: argparse.Namespace, raw_dir: Path) -> None:
    """Write a candidate manifest for a person to review. It installs and approves nothing."""
    out = chosen.out.resolve()
    if out.exists() or REPOSITORY in out.parents or TRUST in out.parents:
        raise SystemExit(f"{out}: give a new file outside the repository and the trust folder.")
    evidence = json.loads(chosen.evidence.read_text()) if chosen.evidence else {}
    made = {"created_at": datetime.now(UTC).isoformat(), "repository": "CHISPA"}
    try:
        found = raw_candidate.build(raw_dir, chosen.parent, chosen.sha256, evidence, made)
    except ManifestError as error:
        raise SystemExit(str(error)) from None
    try:  # The build is long: a second writer can make the file after the test above.
        with out.open("x") as file:
            file.write(json.dumps(found, indent=1, sort_keys=True) + "\n")
    except FileExistsError:
        raise SystemExit(f"{out} exists now: a second writer made it. Give a new file.") from None
    sha256 = hashlib.sha256(out.read_bytes()).hexdigest()
    print(f"Candidate {out}: SHA-256 {sha256}. It is not installed and not approved.")
