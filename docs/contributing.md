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
changes.

1. Write the question in the form of method section 7.4: for a unit at a moment, with the inputs known then,
   what is the chance of an outcome, if a condition is true? Write the hypothesis and the baseline in a new
   section of `docs/method.md`, before the first run.
2. If the part needs an input or an outcome that the row does not have, do section 14.3 first.
3. Write the module. It has the 17 names of the contract, which the text of `parts/__init__.py` gives. A part
   reads rows only: it imports no store, no source and no module of the evaluation.
4. Add the module to `PARTS`.
5. Add tests with cases small enough for paper. `tests/test_plug_in.py` does a check of the contract for each
   part of the list.
6. Run `venv/bin/chispa scores`. The table `scores` of each year gets the rows of the part: the AUC of each
   model and of each baseline, and the kind of its answer. A value is a percentage only if it keeps the three
   conditions of method section 11.21. Else it is a rank.
7. Write the result in the method section, true or false, and add the part to the table of section 7.5.
8. Run `venv/bin/chispa fit`. It saves the part in `data/models/` with the mark of its question.
9. From the next pass, `chispa update` puts the answer of the part in each answer file, and `chispa score`
   scores the saved answers when their outcomes come.
10. The gate: the event record gives the answer only when the owner adds the name of the part to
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
6. Add a row to `FAMILIES` in `sources/raw_files.py` for each name pattern of its raw files, with its role
   ([sources.md](sources.md) section 8.7). If a folder of `fetch.py` has no row, `tests/test_raw_files.py` fails.
7. For a source of detections, `fusion/build.py` reads its raw files into the store. For a live source,
   `sources/live.py` reads its new rows in each pass of the poller, and it records the time of the first view.
8. Add the terms and the attribution text of the source to [sources.md](sources.md) and to `README.md`. Do not
   use `--push` before the terms are confirmed. The bucket holds raw files only: no store, no code, no key.

### 14.5 The raw files and the bucket

Only a maintainer does these steps. They need the keys and the logins of `README.md`.

```
sources  --fetch-->  data/raw/  --push-->  public bucket
                                               |
public bucket  --build-->  data/raw/  --build-->  data/chispa.sqlite
```

The bucket `gs://chispa_raw` is a public copy of the raw files, with no change. A file in the bucket never
changes: an upload of a file that exists fails.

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

A check of the raw files compares them with an approved manifest ([method.md](method.md) section 6). The owner
makes each manifest, and keeps it and the record of its SHA-256 outside the repository. The check needs no key.

```
venv/bin/chispa verify --manifest PATH/raw-UTC.json --sha256 SHA256-OF-THE-APPROVAL-RECORD
venv/bin/chispa verify --manifest PATH/raw-UTC.json --sha256 SHA256-OF-THE-APPROVAL-RECORD --bucket --json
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
- A new baseline is a new manifest file with a new name, beside the older files. Do not replace or delete an
  older manifest. Schema 2 adds `parent_sha256`, `approved_changes` with the evidence of each change, and the
  digests of the scans of each live mask file. With schema 1, a changed live mask file cannot pass.
- On 2026-12-01 the check of 10299 files (4.6 GB) took 4.9 seconds on the laptop, and 10.0 seconds with
  `--bucket` (5003 objects).

A second copy from the providers tests that an acquisition repeats. Make it in this sequence:

1. Write the scope in a file before the download: `made_at`, `seed` and `units`. A unit has a `source` (a
   source of `chispa fetch`, or `poll`) and its `years` (`null`: each year). Do not change it after a result.
2. Make an empty working folder outside the repository. Run the existing commands there: `chispa fetch` and
   `chispa poll --since`. The paths of `config.py` are relative, thus the files go to that folder.
3. Run them under a guard of the operating system that stops each write into the repository. On macOS:
   `sandbox-exec` with a profile that has `(deny file-write* (subpath "REPOSITORY"))`.
4. Compare the copy with `data/raw`:

```
venv/bin/chispa verify --manifest PATH/raw-UTC.json --sha256 SHA256 --copy COPY/data/raw --scope SCOPE.json --json
```

- Each file of the scope gets one outcome:
  - EXACT MATCH: the same bytes.
  - LOGICAL MATCH: the same content, other bytes, for example another line end, row sequence or compression.
  - PROVIDER REVISION: each row that differs has a product version, and no version is on the two sides.
  - UNEXPLAINED DIFFERENCE: the content differs, and the command has no evidence of a cause.
  - INCOMPLETE: the copy has no file, or the content cannot be compared.
  - NOT CHECKED: out of the scope, a file that changes on purpose, a day that was open at the retrieval, or a
    file that only the copy has.
- The comparison reads the rows with their number, the fields of the rows with the same key, the missing values,
  and the value and the place of each pixel. It does not compare the time of our read (`first_seen_at`, `seen`).
- A later time of change at the provider is not evidence of a revision. The command does not use it.
- The exit code is 4 for an unexplained difference, and 3 for a provider revision or an incomplete file.
- A second acquisition through the same code does not show that the code reads the provider data correctly.
  That needs a direct comparison with a reader that does not use the CHISPA code ([sources.md](sources.md) section 8.24).

### 14.6 Live operation

A small server runs `chispa poll` each 5 minutes: the files `chispa-poll` in `deploy/` are its systemd service and its timer. It needs only the FIRMS key. `chispa watch` sends a text to the owner each morning, and an alarm when the poller is late: the files `chispa-watch` start it, and it needs a Textbelt key and a telephone number in `.env`. A second computer copies the folder `data/raw/live/` from the server, then runs `venv/bin/chispa update`: one pass of the engine. The files `chispa-update` start a pass each 5 minutes on a computer with the store, the layers, the pool and the saved parts. There `chispa watch` also sends an alarm when the engine makes no pass, when a step fails in each of its newest passes, or when a part has no saved model. [docs/sources.md](docs/sources.md) section 8.10 gives the rules of the poller.

### 14.7 Before a pull request

1. `venv/bin/pytest` and `venv/bin/ruff check src tests` have no failure, and `venv/bin/ruff format --check src tests` has no change.
2. A Python file has a maximum of 300 lines, and a function has a maximum of 40 lines and 5 arguments.
3. All text is written to the ASD-STE100 writing rules ([language.md](language.md)): the comments, the
   docstrings, the commit messages and the error messages also.
4. The documents change in the same step as the code. A fact is in one document only.
5. Each result has the command that makes it again, its denominator and its limits.
