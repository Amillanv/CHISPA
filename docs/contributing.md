# Contributing

This file says how to add to CHISPA: a part, an input or a source. It is for a person and for an agent.
The section numbers are fixed. Other files refer to them.

## 14. Contributions

### 14.1 Before you start

- [README.md](../README.md) has the setup. [CLAUDE.md](../CLAUDE.md) has the rules of the repository, and
  [method.md](method.md) section 7.4 has the rules for a part. [language.md](language.md) has the writing rules.
- New code has three places, and all other code is fixed: a new part is a module of `parts/`, a new input is a
  column of the row, and a new source is a module of `sources/`. Method section 7.4, rule 13, has the rule of
  each folder, and `tests/test_layers.py` does a check of each rule.
- Write the hypothesis and the baseline before the result (method section 7.4, rule 1). A negative result is a
  valid result: publish it, and the rule that exists stays.
- Do not invent data. Each number in a document must come from a command that a reader can run again.
- Ask the owner before you add a dependency, a file in the repository root or a Markdown file, before you change
  an honesty rule, a fusion rule or an evaluation rule, and before you use `--push` for a source whose terms
  are not confirmed.

### 14.2 A new part

A part is one module of `src/chispa/parts/` and one name in the list `PARTS` of `parts/__init__.py`. The answer
file, the table of scores, the score of the saved answers and the event record read that list: no other file
changes. The part also needs its formal evaluation protocol: its task in the model protocol. The owner approves it
before the training and evaluation runs that it governs (step 3).

1. Write the question in the form of method section 7.4: for a unit at a moment, with the inputs known then,
   what is the chance of an outcome, if a condition is true? Write the hypothesis and the baseline in a new
   section of `docs/method.md`, before the first run.
2. If the part needs an input or an outcome that the row does not have, do section 14.3 first.
3. Write the task of the part in the model protocol. Give its rows, its outcome, its values and the rule of its
   kind. Give each check that does not apply, with its reason. The owner approves the new protocol and records its
   SHA-256 before step 7. A change after a run is a correction, with its time, its reason and the SHA-256 before and
   after. The form of the part gives the code that the check needs (method section 11.47):
   - An alert at a moment, with a fit (a logistic regression or trees), as `size` and `reach`: no new code.
   - A different unit, as the front of the growth forecast: write an adapter in `evaluation/` that writes the
     evidence in the common form. The form is a pool of the units with a key, `predictions.csv` and
     `evidence.json`. `evaluation/forecast/forecast_evidence.py` is the example. The model protocol of the part
     gives the key, the groups of the control and the form of its table. The check needs no new code.
   - No fit, as the severity: the checks M2 to M8 do not apply. Write an adapter that writes the facts and the
     answer of each unit (`evaluation/checks/severity_evidence.py`). Write a second implementation of the rule in
     `trust/independent/`, and an area of the check in `trust/model_check/` (`model_severity.py`). Ask the owner
     first: this is new code of the check.
   - A fit of a new kind: the protocol accepts the kinds `logistic` and `trees` only. A new kind needs new code
     of the check first: the kind in `model_protocol.py`, the reading of its model file (M5), and a second fit
     (M7) or the reason that M7 does not apply. Ask the owner first: this is new code of the check.
4. Write the module. It has the 17 names of the contract, which the text of `parts/__init__.py` gives. A part
   reads rows only: it imports no store, no source and no module of the evaluation.
5. Add the module to `PARTS`.
6. Add tests with cases small enough for paper. `tests/test_plug_in.py` does a check of the contract for each
   part of the list. Tests use synthetic rows only: they are not a training or an evaluation run.
7. Only after the approval of step 3, run `venv/bin/chispa scores`. The table `scores` of each year gets the rows
   of the part: the AUC of each model and of each baseline, and the kind of its answer. A value is a percentage
   only if it keeps the three conditions of method section 11.21. Else it is a rank.
8. Write the result in the method section, true or false, and add the part to the table of section 7.5.
9. Run `venv/bin/chispa fit`. It saves the part in `data/models/` with the mark of its question.
10. Do the check of the models with the approved protocol (section 14.6, steps 9 to 11). Run
    `venv/bin/chispa scores --evidence DIR`. Then run `venv/bin/chispa model-check DIR --candidate NAME` with the
    other options of step 11 of section 14.6.
11. From the next pass, `chispa update` puts the answer of the part in each answer file, and `chispa score`
    scores the saved answers when their outcomes come.
12. The gate: the event record gives the answer only when the owner adds the name of the part to
    `config.ALERT_PARTS` (method section 7.4, rule 15).

A part with one model, as an example. `parts/size.py` and `parts/front_chance.py` are complete parts of this form.

```python
"""The night chance of an alert: the chance of a new fire, from the hour and the detections.

The question (`docs/method.md` section 7.4): for an alert at 30 minutes after its first
detection, with two inputs of its row, what is the chance of a new fire of the minimum area or
more, if the alert is not on a known fire?
"""

import numpy as np

from chispa import config
from chispa.inputs import alert_moments
from chispa.parts import fit as models

NAME = "night"
FIELD = "night"  # The field of the event record with the answer of this part.
CONDITION = "the alert is not on a known fire"
OUTCOME = "a new fire of the minimum area of a counted fire or more"
MOMENT = alert_moments.MOMENTS[0]
NAMES = ("night", "detections_log")  # The inputs of the row that the model reads.
CONFIG = ("LOGISTIC_PENALTY", "EVAL_MIN_FIRE_HA", "POOL_FIT_YEARS")


def keys() -> tuple[str, ...]:
    """Return the moment of the one model."""
    return (MOMENT,)


def name_of(key: str) -> str:
    """Return the name of the model in a saved file."""
    return "one"


def label(key: str) -> str:
    """Return the name of the model in a table."""
    return models.MOMENT_NAMES[key]


def question() -> dict:
    """Return the question of this part as data: the mark of a fitted file comes from it."""
    values = {name: getattr(config, name) for name in CONFIG}
    asked = {"unit": "alert", "condition": CONDITION, "outcome": OUTCOME, "inputs": NAMES}
    return {"part": NAME} | asked | {"config": values}


def asked(rows: list[dict], key: str) -> list[dict]:
    """Return the rows that the question is for."""
    return [row for row in rows if row["moment_h"] == key and not row["known"]]


def outcomes(rows: list[dict], key: str) -> np.ndarray:
    """Return the outcome of each row: 1 for a new fire of the minimum area or more."""
    return np.array([row["size_ha"] >= config.EVAL_MIN_FIRE_HA for row in rows], dtype=float)


def baselines(key: str) -> dict:
    """Return the values that the model must put in a better sequence."""
    return models.DETECTIONS


def fit(rows: list[dict]) -> dict:
    """Return the fitted part: the model, with the values of its rows in sequence for a rank."""
    of_key = asked(rows, MOMENT)
    inputs = models.table(of_key, NAMES)
    model = models.logistic(inputs, outcomes(of_key, MOMENT), NAMES)
    values = np.sort(models.probability(model, inputs).round(models.DIGITS))
    return {"models": {"one": model | {"reference": values.tolist()}}}


def values(fitted: dict, rows: list[dict], key: str) -> np.ndarray:
    """Return the value of the model for each row."""
    model = fitted["models"]["one"]
    return models.probability(model, models.table(rows, tuple(model["inputs"])))


def answer(fitted: dict, row: dict, older: None = None) -> dict | None:
    """Return the answer for the row of one alert of now, or None: the question is not for it."""
    if row["moment_h"] != MOMENT:
        return None
    model, value = fitted["models"]["one"], float(values(fitted, [row], MOMENT)[0])
    chance = round(value, 4) if fitted["answers"]["one"] == models.PERCENTAGE else None
    return {"chance": chance, "rank": models.rank(model, value)}


def saved_values(found: dict, key: str) -> dict[str, float]:
    """Return the chance and the rank in a saved answer, by kind."""
    return models.kinds(found["chance"], found["rank"])


def record(saved: dict[str, dict], event: dict) -> dict | None:
    """Return the value of the field of the event record: the answer of each moment with one."""
    return models.each_moment(saved, NAME)
```

The growth forecast is the one part of the unit "front". It has its own step in `answers/` and its own tables in
`evaluation/forecast/`. A second part for a front is the time to give the fronts a pool and a list: ask the owner.

### 14.3 A new input or a new outcome

An input is one number in the row of a unit. The folder `inputs/` is the only place that makes a row, and one
function makes the row of a recorded alert and of an alert of now.

1. An input has only what CHISPA had at the moment, from the source that the fit reads (method section 7.4,
   rule 3). The map of the year of an alert is never an input.
2. Add the value where its kind is: what the detections say (`inputs/alert_detections.py`), the place, the
   weather and the ground that burned before (`inputs/alert_layers.py`), the assets (`inputs/alert_assets.py`).
   `inputs/alert_inputs.py` puts them into the row. The inputs of a front are in `inputs/front_inputs.py`.
3. The modules of `inputs/` get no file from a source and import no model. If the input needs new raw files,
   add the source first (section 14.4): a fetch step gets the files before the rows are made.
4. An outcome is not an input. A later source gives it, never the fusion (method section 7.4, rule 9). Add it
   in `evaluation/pool_rows.py`, and add its name to `OUTCOMES` in `inputs/pool.py`.
5. Add a test with a small case, then make the rows and the parts again, in this sequence:
   `chispa pool`, `chispa scores`, `chispa fit` and `chispa forecast --trees`. `chispa pool` needs approximately
   8 minutes and 7 GB of memory.
6. A part reads the new input only when its module names it. Then the mark of its question changes, and the
   live step uses its saved file only after a new `chispa fit`.

### 14.4 A new source

A source is one module of `src/chispa/sources/`. It has the requests, the raw files and the parser of one
external source.

1. Read the documentation of the source. Record each checked fact in [sources.md](sources.md) section 8, with
   the date of the check. Mark a fact `UNVERIFIED` until a check against the source confirms it.
2. Write the module. A source imports no different source and no layer above it. `sources/earthengine.py` is
   the client that the sources in Google Earth Engine share.
3. A source of detections returns `Detection` records with the fields of `models.py` and no others. Use `None`
   for a missing value. Validate the data when the module parses a file.
4. Add a small real file to `tests/samples/`, and a test of the parser. A test does not use the network.
5. Add the source to `sources/fetch.py`: then `chispa fetch <source>` gets its raw files into `data/raw/`. A
   raw file never changes.
6. Add a row to `FAMILIES` in `trust/raw_files.py` for each name pattern of its raw files, with its role
   ([sources.md](sources.md) section 8.7). If a folder of `fetch.py` has no row, `tests/test_raw_files.py` fails.
7. For a source of detections, `fusion/build.py` reads its raw files into the store. For a live source,
   `sources/live.py` reads its new rows in each pass of the poller, and it records the time of the first view.
8. Add the terms and the attribution text of the source to [sources.md](sources.md) and to `README.md`. Do not
   use `--push` before the terms are confirmed. The bucket holds raw files and the sealed reference: no store, no code, no private key.

### 14.5 The raw files and the bucket

Only a maintainer does these steps. They need the keys and the logins of `README.md`.

```
sources  --fetch-->  data/raw/  --push-->  public bucket
                                               |
public bucket  --build-->  data/raw/  --build-->  data/chispa.sqlite
```

The bucket `gs://chispa_raw` is a public copy of the raw files, with no change. A file in the bucket never
changes: an upload of a file that exists fails. The bucket also has the sealed reference of `chispa verify`
(section 14.6): the reference folder below `reference/folder/`, and the anchor of its seals below
`reference/anchor/`. `chispa build` gets the two with the raw files. The bucket does not approve them: the seal does.

```
venv/bin/chispa fetch firms --year 2024 --push
venv/bin/chispa fetch goes --year 2024 --push
venv/bin/chispa fetch inpe --year 2024 --push
venv/bin/chispa fetch scars --year 2024 --push
venv/bin/chispa fetch burnday --year 2024 --push
venv/bin/chispa fetch border --push
venv/bin/chispa fetch goes_mask --year 2024
venv/bin/chispa fetch passes --year 2024
venv/bin/chispa fetch landcover --year 2023
venv/bin/chispa fetch protected
venv/bin/chispa fetch settlements
```

- `fetch` saves raw files in `data/raw/`. It does not download a file that is there, and it does not change the store. `--push` copies the new files of that source to the bucket.
- The GOES masks and the pass times are not in the bucket. `chispa visibility` needs the masks: `fetch goes_mask` reads approximately 14 GB in 2 hours and keeps 46 MB. `chispa growth` needs the pass times.
- `fetch goes` fills a gap of 50 days in the FIRMS record of GOES-16. It reads approximately 11 GB of raw files. `fetch inpe` downloads approximately 1.4 GB for the two years. The INPE server is slow.
- `chispa severity` needs the three layers, and the land cover of the year before the events. They are not in the bucket. `chispa pool` also needs the weather: `fetch weather --year`, for each year from 2018. It reads Earth Engine for approximately 4 minutes for each year, and it is not in the bucket. It also needs `fetch burned --year` for each year from 2008, approximately 2 minutes for each year, `fetch monitor --year 2026` and `fetch burnday --year 2026` for the year with no annual map, `fetch buildings` (Earth Engine, 7 minutes) and `fetch osm` (the Overpass API, 5 minutes). `chispa reach` needs the two last. `chispa pool` runs approximately 8 minutes and needs 7 GB of memory. Then `chispa scores` (3 minutes) and `chispa fit`. `chispa forecast --weather` needs `fetch openmeteo --year 2025` and `--year 2026`: 85 requests to the free API of Open-Meteo, approximately 12 minutes. A run that stops continues from the files on disk.
- `fetch scars` and `fetch burnday` read from Earth Engine. Then run `venv/bin/chispa build` to make the store again.

`chispa raw-check` compares the raw files with an approved manifest ([method.md](method.md) section 6). The owner
makes each manifest, and keeps it and the record of its SHA-256 outside the repository. The check needs no key.

```
venv/bin/chispa raw-check --manifest PATH/raw-UTC.json --sha256 SHA256-OF-THE-APPROVAL-RECORD
venv/bin/chispa raw-check --manifest PATH/raw-UTC.json --sha256 SHA256-OF-THE-APPROVAL-RECORD --bucket --json
```

- The command writes, deletes, downloads and uploads no file. It does not follow a symlink. It does not make or
  approve a manifest.
- The report has four areas, and each area has its own result:
  - Integrity: each anchored file keeps its SHA-256, and each log keeps its anchored start.
  - Structure: the form of each file with no fingerprint, and of the new rows of a log.
  - Consistency: two records of one fact agree, for example a mask file and its log.
  - Bucket, with `--bucket`: each object of the public bucket has the size and the MD5 of its local file.
- An unanchored file gets a check of its form only. The report does not say that it is correct.
- Authenticity is not checked: the command does not compare a file with its provider. Agreement with the bucket
  shows no local change after the upload, not that the provider gave these bytes.
- The exit code:
  - 0: pass.
  - 3: no failure, but a check is not complete, or a person must examine a finding.
  - 4: a failure.
  - 1: the check cannot run, for example a manifest with a different SHA-256.
- `--known FILE` marks each finding that a person examined. The file is a JSON object with the list `known`: for each
  finding its exact `area`, `path`, `level` (review or fail) and `text`, and its `evidence`. A finding with another
  text, even another count, is unexpected. The report keeps each finding, marks it with its evidence or as
  unexpected, and gives the count of unexpected findings. The exit code does not change: a known failure is still
  4, and a known review is still 3. A listed finding that the check does not find in a run is a review, with no
  cause given: the files, the scope or the text of the check can be the cause.
- A new baseline is a new manifest file with a new name, beside the older files. Do not replace or delete an
  older manifest. A manifest of schema 1 has no scans: with it, a changed live mask file cannot pass.
- On 2026-12-01 the check of 10299 files (4.6 GB) took 4.9 seconds on the laptop, and 10.0 seconds with
  `--bucket` (5003 objects).

A manifest of schema 2 keeps the role of each file: immutable, append-only, growing, mutable or operational
(our own poll log and text log). An append-only file keeps a digest of each row, and a growing mask file keeps
each scan: its times, the digest of its mask, and the type and shape of its arrays. Then the check gives the
kind of a change of anchored content: missing, modified, reordered or duplicated.

```
venv/bin/chispa manifest --parent PATH/raw-UTC.json --sha256 SHA256 --out NEW-FILE --evidence EVIDENCE.json
```

- The command writes a candidate only if the check of the parent has no failure. It writes one new file outside
  the repository and the trust folder. It does not install or approve the candidate.
- The candidate keeps `parent_sha256`. `since: parent` marks content that the parent anchored, and `since:
  candidate` the rest: a candidate does not say that earlier content was correct.
- `approved_changes` is always empty. Only the owner adds an approved change, with its evidence.
- The evidence file gives `unresolved` (each known historical difference: path, kind, detail, cause, evidence,
  impact) and `provenance` (a text for each path, for example the outcome of a provider copy).
- The owner examines the candidate, installs it with `sudo` beside the older manifests, and records its SHA-256.

A second copy from the providers tests that an acquisition repeats. Make it in this sequence:

1. Write the selection in a file before the download: `made_at`, `seed` and `units`. A unit has a `source`
   (a source of `chispa fetch`, or `poll`) and its `years` (`null` or absent: each year).
2. Make an empty working folder outside the repository. Run the existing commands there: `chispa fetch` and
   `chispa poll --since`. The paths of `config.py` are relative, thus the files go to that folder.
3. Run them under a guard of the operating system that stops each write into the repository, also from a child
   process. On macOS: `sandbox-exec` with a profile that has `(deny file-write* (subpath "REPOSITORY"))`. Record
   the start and the end of each command in a log during the acquisition.
4. Before the final comparison, freeze the protocol in one file: the selection, `protocol` (the rules of
   `trust/raw_scope.py`: the keys, the fields not compared, the levels of the outcomes), `expected` (the
   expected files of each unit, from the calendar and the catalogues of the providers, not from a copy),
   `acquisitions` (the source, the year and the start time of each command, from the log of step 3, not from the
   file times) and `explained` (the register of evidence). The name of an expected unit is `source/year` or
   `source/all`, with a label if necessary. The command stops if the rules are not those of the code, if a selected
   unit has no expected inventory or no acquisition record, or if a register entry has an empty text. It also stops
   if the copy is the raw folder or is in it.
5. Compare the copy with `data/raw`. Keep each output, also of a failed or wrong run. Record a correction in a
   separate file, and do not change the earlier evidence.

```
venv/bin/chispa raw-check --manifest PATH/raw-UTC.json --sha256 SHA256 --copy COPY/data/raw --scope PROTOCOL.json --json
```

- Each file of the scope gets one outcome:
  - EXACT MATCH: the same bytes.
  - LOGICAL MATCH: the same content, other bytes, for example another line end, row sequence or compression.
  - PROVIDER REVISION: the rows that differ have a new product version, and the register has a provider entry
    for that exact difference. A version change alone is not sufficient.
  - EXPLAINED LOCAL DIFFERENCE: the register has a local entry for the file and the SHA-256 of its exact
    difference, with the cause, the evidence and the scientific impact. A person must review it: it is not a pass.
    Another difference in the same file, or the same difference in another file, stays unexplained.
  - UNEXPLAINED DIFFERENCE: the content differs, and the register has no entry for it.
  - INCOMPLETE: the copy has no file, or the content cannot be compared.
  - NOT CHECKED: out of the scope, a file that changes on purpose, a day that was open at the start of its
    acquisition, or a file that only the copy has.
- The comparison reads the rows with their number, the fields of the rows with the same key, the missing values,
  and the value and the place of each pixel. It compares each occurrence of a repeated scan, and a JSON boolean is
  not a number. It does not compare the time of our read (`first_seen_at`, `seen`) or the time of a provider
  answer (`timeStamp`, `feed/updated`).
- The report gives each expected file that is absent in `data/raw`, in the copy or in the two, each mask file with
  fewer scans than expected, and each mask file whose scans it cannot read.
- A later time of change at the provider is not evidence of a revision. The command does not use it.
- The exit code is 4 for an unexplained difference, and 3 for each other outcome that is not a pass.
- A second acquisition through the same code does not show that the code reads the provider data correctly.
  That needs a direct comparison with a reader that does not use the CHISPA code ([sources.md](sources.md) section 8.24).

### 14.6 The checks of the store, the fusion and the models

`chispa verify` is the one command: it does the checks of the four stages on the copy in the current folder, in
one run, with one report. It reads the approved files of one release of a reference folder (`--reference`, `--release`):
`releases/<number>/` has the manifest and the known findings of the raw files, the approved report of the store
and of the fusion, and for each unit of the models (`pool`, `forecast`) its protocol, its data baseline and its
two approved reports. A new release is a new folder.

The seal comes first. The owner approves the reference folder with a seal of the program zerotrust
(`trust/seal.py`, and the glossary of [method.md](method.md)). `chispa verify` starts `zerotrust verify` in the
reference folder, with the anchor (`--anchor`, or the variable `ZEROTRUST_ANCHOR`, or `config.REFERENCE_ANCHOR_DIR`),
the fingerprint of the key of the owner (`config.REFERENCE_KEY`) and the lowest number of the newest seal
(`config.REFERENCE_SEAL`). The fingerprint and the number come from the configuration, not from the anchor: a
copy of the anchor cannot approve itself.

- PASS: the files of the reference folder are those of the newest seal of the owner. The checks run. The seal
  is examined again after the checks. A FAIL then, or a PASS for a different seal, gives the exit code 4. No
  second verdict is a check that did not run, with the exit code 3. The two examinations are two moments:
  they do not find a file that changed and came back between them (`docs/sources.md` 8.26).
- FAIL: a file changed, a file is absent or new, the key is a different key, or the seal is too old. The exit
  code is 4, and no check reads the reference.
- NOT DONE: zerotrust gave no verdict: the program or the anchor is absent, or the configuration has no
  fingerprint. The exit code is 3, and no check reads the reference.


- `--raw`, `--store`, `--fusion` and `--models` choose stages, alone or together. With no stage, each stage runs.
  `--model NAME` does only the checks M1 to M8 of one model.
- `--quick` does only the raw files, with no bucket. `--offline` does each check that needs no network. The
  report names each check that a mode omits: an omitted check is not a pass.
- The command line makes the evidence of the models in a work folder (`--work`) before the checks, and uses an
  evidence folder that is there. The trust layer only names the evidence that is absent: it writes no file. The
  work folder must be outside the copy and outside the reference: the command stops if it is not.
  It opens each file of the copy for a read only. For a store in use, make a copy first (step 2 below).
- Two comparisons are not in this command, in each mode, and the report names them under "not in this
  command": a provider copy of the raw files (`raw-check --copy`, section 14.5), and a store made again
  (`store-check --rebuilt`, step 6 below). Each needs files that a copy does not have.
- With `--quick` or `--offline`, the bucket objects are "not in this mode", and a known finding of the bucket
  does not count. `--model NAME` stops the command if no protocol of the release has that model.
- The report gives the identity of the copy (`trust/identity.py`): the source files against `source.json` of
  the release, and the pool, the model files and the store against the data baselines. A difference is a fact,
  not a finding, and it does not change the exit code: a person changes the source on purpose, and new live
  data changes the store. If a file of the verifier differs (`trust/`, `sources/`, `config.py`, `cli.py`), or
  if the release has no valid `source.json`, the report says NOT AUTHORITATIVE. Only a run with the verifier of
  the release is the check that the owner approved.
- `--subject DIR` examines a different copy with the code of this copy (`trust/verify_places.py`). Start it with
  the program `chispa` of a clean copy of `main`, which has its own environment. Only then can the report say
  that the approved verifier did the check of a copy that has changes.
  - The command goes into `DIR`, thus each path of `config.py` is a path of the subject. It imports no source
    file of the subject. The report gives the source files of the subject as a fact: they do not run.
  - It stops if the code that runs, an entry of the import path or the program zerotrust is in the subject.
  - A path that you give (`--reference`, `--anchor`, `--work`) is relative to the folder of the start. A default
    path is a path of the subject.
  - A pickle file can run code when a program opens it. If a pickle file of the models of the subject is not a
    file of the release, the command makes no evidence of the models. Their checks then say `did not run`.
  - This is not a sandbox. For a copy that you do not trust, also use the guard of the operating system
    (section 14.5, step 3 of the second copy).
- Each check is `ran`, `did not run` (with the reason), `not in this mode` or `not selected`. A check that did
  not run does not stop the other checks. Each of the two runs of a unit of the models has its own approved
  files and its own evidence. A stage flag with `--model NAME` keeps its stage.
- A finding is established if the approved files of its stage give it with the same area, path, level and text.
  Each other finding is new. An established finding that a run does not find is a review.
- The exit code is 4 for a failure, and 3 if a check did not run or a finding needs a person. Else it is 0.

`raw-check` (section 14.5), `store-check`, `fusion-check` and `model-check` are the diagnostic commands of one
stage, with each of its options. The steps below use them. They are not in the list of `chispa --help`.

`chispa store-check` does a check of a copy of the store. It opens each store for a read only, and it writes no
file. Do the steps in a scratch folder outside the repository, under the write-denial sandbox, with the code of one
commit. Do not run `chispa build` in the repository: the store in use is a result of the live operation.

1. Stop the sync and the updates of this computer, if they run. The poller on the server does not stop.
2. Make the two copies of the same cutoff, and record their SHA-256 and the time:
   `sqlite3` backup API: `python -c "import sqlite3; s = sqlite3.connect('file:data/chispa.sqlite?mode=ro', uri=True); s.backup(sqlite3.connect('SCRATCH/snapshot/data/chispa.sqlite'))"`,
   then `cp -cpR data/raw data/fires SCRATCH/snapshot/data/`. The store and `data/raw` must not change between the
   two. The table `live_logs` of the store must have the size of each live log of the copy: then the store read
   each row of the copy.
3. Do the check of the raw copy against the approved manifest (section 14.5), with `--known`, from the folder of
   the copy.
4. Make the store again from a second clone of the raw copy: `chispa build --offline`, then `chispa fuse --year Y`
   for each year of the events. Run it from `SCRATCH/rebuild`, with the code of the commit (`git archive`).
5. Write the comparison policy before the first run: the keys, the exact compare of each value, and each change
   that you expect. A change of the policy after a result is a new file with its reason.
6. Run `venv/bin/chispa store-check SCRATCH/snapshot/data/chispa.sqlite --rebuilt SCRATCH/rebuild/data/chispa.sqlite --raw SCRATCH/snapshot/data/raw --json`.

The report has three areas:

- database: SQLite `integrity_check`, the tables, columns and indexes, and for each table its rows, the duplicates of
  its natural key, the missing values, the range of its times and each broken rule. The links: each membership,
  alert and merge names an event that exists, and each event has the count, times, box, highest fire power,
  families and level that its member detections give.
- comparison: each table by its natural key and its full content, never by a row id. An event is the set of its
  member detections. Each value is compared exactly. The fire grids are compared pixel by pixel. A table with no
  comparison is NOT CHECKED, and a table that one side does not have is INCOMPLETE.
- sources: each row of each raw file of FIRMS, INPE and the NOAA GOES files, read by `trust/independent/`, with
  no code of the parsers. Each row is outside the box, a satellite that is not used, not valid, or kept. A kept row
  must agree with its detection, field by field and with its time of availability. A later row with the same key is
  "repeated": the store keeps the first one. Each detection must have a raw row. For each year of the fires, the
  fire grid and the table must agree with the scar tiles, the burn days and a seeded sample against the border.

The outcomes are those of section 14.5. The command gives UNEXPLAINED DIFFERENCE for each difference: a person
explains it in the record, with evidence, as EXPLAINED LOCAL DIFFERENCE, which is a review, not a pass. The exit
code is 4 for a failure, 3 for a review and 0 for no finding. The rebuilt store has no `live_logs` rows:
`chispa build` reads each log in full and records no size.

`chispa fusion-check` does a check of the fusion, of the replay at a time and of the fires of the same copy. It opens
the store for a read only and writes no file. Its second implementations are `trust/independent/events.py` and
`fire_groups.py`. They follow the written rules of [method.md](method.md) 10.2 to 10.4 and 11.3, and they use no code
of `fusion/` or `sources/`. [method.md](method.md) section 10.5 has the readings and the results.

7. Freeze the policy before the first run. It gives the reading of each rule with two readings, the replay sample
   and its seed, and the variants. Record its SHA-256 and the tree hash of the code.
8. Run `venv/bin/chispa fusion-check SCRATCH/snapshot/data/chispa.sqlite --raw SCRATCH/snapshot/data/raw --json`
   two times. The two outputs must have the same bytes. The command runs in one process: on the copy of 2026-12-01 a
   run took 1570 s and 10.4 GB at most.

The report has five areas:

- events: the reading of the code must give each membership, joined event, merge and alert of the store. It must
  also give the families, passes and level of each event, and an event for each event row. A difference is a
  failure. The frozen written reading can
  differ where a rule has two readings: that difference is a rule finding for the owner, a review. It is not a pass.
- replay: at each sample time, the joined events and the merges at or before the time must give the groups and the
  levels of the second fusion. The sample has random times. It also has the second before, of and after some merges,
  rises of an alert, discrepancies of time and starts of a year.
- variants: each variant changes one reading or the sequence of equal times. It gives the detections in another
  event, the events, the other levels and the other first alert times. These are measures, not tests.
- fires: the pixels of each fire grid are grouped again, and the groups must be the fires of the grid. A tie of
  rule 3 has no written fire: a rule finding.
- times: the times of the GOES view against the NOAA times, the scans with no look, and the live rows to follow.

`chispa model-check` does a check of the models, their predictions and their scores ([method.md](method.md) 11.47).
Its code is in `trust/model_check/`. It reads the evidence of a run, the pool, the model files and the tables
`scores`, and it writes no file. Its second implementations are `trust/independent/scores.py`, `logistic.py`, `match.py`, `severity.py` and
`inputs.py`.

9. The owner approves the protocol, the data baseline, the controls and the findings register before the first run
   of `model-check`. Record each SHA-256. The owner approves the task of a new part before its training and
   evaluation runs (section 14.2, step 3).
10. In a scratch copy: `venv/bin/chispa scores --evidence SCRATCH/evidence`, then
    `venv/bin/chispa scores --evidence SCRATCH/control --control SEED` with the seed of the protocol. Do each two
    times: the folders must have the same bytes.
11. Run `venv/bin/chispa model-check SCRATCH/evidence --protocol P --protocol-sha256 S --data D --data-sha256 S
    --approved A --approved-sha256 S --pool DIR --models DIR --results DIR --json`, then the same for the control
    folder. A candidate uses `--candidate NAME` and its own model file. A model file of pickle form can run code
    when it is opened: give `--candidate-sha256` only after a person examined the file.
    Add `--store SCRATCH/snapshot/data/chispa.sqlite` for the result tables of findings 1 to 3, and `--claims C
    --claims-sha256 S --documents .` for the claims (M9) of an approved register. Add `--findings F
    --findings-sha256 S` for the scientific acceptance: with no findings register, the acceptance is NOT CHECKED.
    The growth forecast has its own evidence (`venv/bin/chispa forecast --evidence SCRATCH/forecast`), its own
    protocol and its own pool of fronts (`--pool SCRATCH/forecast/fronts`).
    For the severity, run `venv/bin/chispa severity --year Y --evidence SCRATCH/severity` for each year of the
    section `severity` of the protocol (`--test-run` for a test year), then add `--severity SCRATCH/severity`.
    For the recount of the checks with images, add `--recount results`: the tables and their saved rows in use.
    With `--store` (`--pool` is the pool), the run also does a check of the inputs in time and of the pool outcomes.
    Each needs its section of the protocol, `inputs` or `outcomes`. Method 11.47 gives the rows, the years and the
    outcomes of each check, and what is NOT CHECKED.

The report gives each check of each task one outcome: PASS, FAIL, NOT CHECKED or NOT APPLICABLE. It also gives the
coverage, the findings, and each AUC that differs from the approved performance or has no value now. That is a fact
and not an outcome. It gives the scientific acceptance of each task and claim: BLOCKED, NOT CHECKED or NOT BLOCKED.
An established violation of the findings register blocks a task or a claim also when each of its checks passes.
With `--json` the report is the form of a performance baseline. Only the owner approves a reference baseline, and
its approval is not a scientific acceptance.

### 14.7 Live operation

A small server runs `chispa poll` each 5 minutes: the files `chispa-poll` in `deploy/` are its systemd service and its timer. It needs only the FIRMS key. `chispa watch` sends a text to the owner each morning, and an alarm when the poller is late: the files `chispa-watch` start it, and it needs a Textbelt key and a telephone number in `.env`. A second computer copies the folder `data/raw/live/` from the server, then runs `venv/bin/chispa update`: one pass of the engine. The files `chispa-update` start a pass each 5 minutes on a computer with the store, the layers, the pool and the saved parts. There `chispa watch` also sends an alarm when the engine makes no pass, when a step fails in each of its newest passes, or when a part has no saved model. [docs/sources.md](docs/sources.md) section 8.10 gives the rules of the poller.

The second computer does a check before each update: `venv/bin/chispa verify --raw --quick`, with the reference
folder and the anchor of section 14.6. The update runs only if the exit code is 0 or 3 and the report has these
three lines: `New findings: 0`, `Did not run: 0` and `Established findings: N found, 0 absent`. Thus a seal
that gives no PASS, a new finding or an absent finding stops the update. Start the loop and `chispa serve` in
the folder of the repository: CHISPA reads `data/` relative to the folder of the start.

```
while true; do
  rsync -az SERVER:chispa/data/raw/live/ data/raw/live/ && {
    venv/bin/chispa verify --raw --quick --reference REFERENCE --anchor ANCHOR > /tmp/chispa-verify.txt; c=$?
    tail -7 /tmp/chispa-verify.txt
    [ $c -eq 0 -o $c -eq 3 ] && grep -q "^New findings: 0$" /tmp/chispa-verify.txt \
      && grep -q "^Did not run: 0$" /tmp/chispa-verify.txt \
      && grep -q "^Established findings: .* 0 absent$" /tmp/chispa-verify.txt && venv/bin/chispa update
  }
  sleep 300
done
```

### 14.8 Before a pull request

1. `venv/bin/pytest` and `venv/bin/ruff check src tests` have no failure, and `venv/bin/ruff format --check src tests` has no change.
2. A Python file has a maximum of 300 lines, and a function has a maximum of 40 lines and 5 arguments.
3. All text is written to the ASD-STE100 writing rules ([language.md](language.md)): the comments, the
   docstrings, the commit messages and the error messages also.
4. The documents change in the same step as the code. A fact is in one document only.
5. Each result has the command that makes it again, its denominator and its limits.
