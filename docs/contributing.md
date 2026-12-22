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
10. Do the check of the models with the approved protocol (section 14.6, the three steps of a new part). Run
    `venv/bin/chispa scores --evidence DIR`. Then run `venv/bin/chispa model-check DIR --candidate NAME` with the
    other options of step 3 there.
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

`chispa manifest` writes a candidate for a new manifest of the raw files ([method.md](method.md) section 6). The
stage `raw` of `chispa verify` does the check of the raw files against the manifest of a release (section 14.6).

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
- The owner examines the candidate. It becomes `raw/manifest.json` of a new release (section 14.6). An older
  manifest stays in its release: do not replace or delete it.

A manifest of schema 2 keeps the role of each file: immutable, append-only, growing, mutable or operational
(our own poll log and text log). An append-only file keeps a digest of each row, and a growing mask file keeps
each scan: its times, the digest of its mask, and the type and shape of its arrays. Then the check gives the
kind of a change of anchored content: missing, modified, reordered or duplicated. A manifest of schema 1 has no
scans: with it, a changed live mask file cannot pass.

### 14.6 The checks: `chispa verify` and the reference release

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

#### Verify a copy

You need the program zerotrust in the PATH ([sources.md](sources.md) section 8.26), the reference folder and its
anchor. `chispa build` gets the two from the bucket into `data/reference` and `data/reference-anchor`: these
are the default places. Give `--reference` and `--anchor` for other places.

```
venv/bin/chispa verify --quick                                       # the raw files only: some seconds
venv/bin/chispa verify --offline --work WORK                         # each check that needs no network
venv/bin/chispa verify --work WORK                                   # each check, with the bucket objects
CLEAN/venv/bin/chispa verify --offline --work WORK --subject COPY    # the approved code examines a copy
```

The offline run of the data copy of 2026-12-01 needed approximately 85 minutes of processor time
([sources.md](sources.md) section 8.27). The last six lines of the text report have a fixed form, and a program
can read them: the established findings, the new findings, the checks that did not run, the two lists of
omitted checks and the result with the exit code.

- `--raw`, `--store`, `--fusion` and `--models` choose stages, alone or together. With no stage, each stage runs.
  `--model NAME` does only the checks M1 to M8 of one model.
- `--quick` does only the raw files, with no bucket. `--offline` does each check that needs no network. The
  report names each check that a mode omits: an omitted check is not a pass.
- The command line makes the evidence of the models in a work folder (`--work`) before the checks, and uses an
  evidence folder that is there. The trust layer only names the evidence that is absent: it writes no file. The
  work folder must be outside the copy and outside the reference: the command stops if it is not.
  It opens each file of the copy for a read only.
- Two comparisons are not in this command, in each mode, and the report names them under "not in this
  command": a provider copy of the raw files (`raw-check --copy`), and a store made again
  (`store-check --rebuilt`). Each needs files that a copy does not have.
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
    file of the release, the command makes no evidence of the models. With no evidence in the work folder,
    their checks say `did not run`. With evidence there, the checks run. The model check opens a pickle file only
    with the approved SHA-256: for a different file it gives a failure and does not open it.
  - This is not a sandbox. For a copy that you do not trust, also use a guard of the operating system that
    stops each write: on macOS, `sandbox-exec` with a profile that has `(deny file-write* ...)`.
- Each check is `ran`, `did not run` (with the reason), `not in this mode` or `not selected`. A check that did
  not run does not stop the other checks. Each of the two runs of a unit of the models has its own approved
  files and its own evidence. A stage flag with `--model NAME` keeps its stage.
- A finding is established if the approved files of its stage give it with the same area, path, level and text.
  Each other finding is new. An established finding that a run does not find is a review.
- The exit code is 4 for a failure, and 3 if a check did not run or a finding needs a person. Else it is 0.


#### Publish a reference release

Only the owner does these steps. No command of CHISPA approves a release: the seal of the owner approves it. A
release never changes after its seal: a change is a new folder `releases/<number>/` and a new seal. The scripts
of steps 4 and 5 are in the record `~/CHISPA-verification/20261214-verify/`, not in the repository. Each script
says its use in its first lines. [sources.md](sources.md) section 8.27 has the record of each release.

1. Make the new release outside the reference folder: a copy of the newest release in a staging folder. A new
   file in `releases/` before its seal gives FAIL, and then no check reads the reference.
2. Put each changed approved file into the copy: a manifest (section 14.5), a protocol, a data baseline or the
   findings register. The owner approves each of them first. The file `raw/known-findings.json` has the list
   `known`: for each finding its exact `area`, `path`, `level` and `text`, and its `evidence`.
3. Do the full run on the data copy of the release, with the code of `main`. It reads the newest sealed
   release: `chispa verify --offline --subject COPY --work WORK --json > RUN.json`. Examine each new finding
   and each absent finding of this run: the new release approves them. If step 2 changed a file, the run must
   read the copy, not the newest release. Seal a scratch copy of the reference folder with a throwaway key: the
   copy of step 1 is its newest release. Start the run on that folder with `run_3.py` of the record: it gives
   the fingerprint of the throwaway key to the run. Do not use the key of the owner for this run.
4. `install_reports.py RUN.json STAGING` puts the 6 reports of the run into the copy. Then
   `check_install.py RUN.json STAGING` must give 0 absent findings and 0 new findings.
5. `make_source.py COMMIT STAGING` writes `source.json` from a `git archive` of the commit of `main`. After
   that commit, a change of a file of the verifier needs a new release.
6. To refuse each older seal from now, raise `config.REFERENCE_SEAL` in the commit of step 5.
7. Examine the copy: `diff -r` against the newest release shows each changed file. Put it into the reference
   folder with `cp -R STAGING releases/<number>`: step 5 made it read-only, and `mv` of macOS does not move such
   a folder into a different folder. Then seal in the reference folder, at a terminal: `zerotrust seal --anchor
   ANCHOR --key KEY`. zerotrust shows each difference from the newest seal before the signature. The first seal of an
   anchor also needs `zerotrust init --anchor ANCHOR --key KEY.pub`, and the policy file `zerotrust.yaml` with
   the rule `releases/: immutable`.
8. Make each folder of the releases read-only: a file manager then cannot write a file there. `chispa verify
   --quick` must give the seal PASS, and each source file as a file of the release.
9. Copy the new files of the reference folder to `reference/folder/` of the bucket, and those of the anchor to
   `reference/anchor/`. Add the entry to `README.txt` of the bucket. A file in the bucket never changes.

#### The diagnostic command of each stage

`raw-check`, `store-check`, `fusion-check` and `model-check` each do the check of one stage, with each of its
options. They are not in the list of `chispa --help`. `chispa verify` does the same checks. Use a diagnostic
command for a comparison that `verify` does not do, or for a candidate model. Each command opens the copy for a
read only and writes no file. Its exit code is 0, 3 or 4 as above, and 1 if the check cannot run. The full
procedure of each command, as the checks of 2026-12-01 used it, is in this file at commit `36e7a9d`.

- `raw-check --manifest FILE --sha256 SHA256` compares the raw files with a manifest, in four areas. Integrity:
  each anchored file keeps its SHA-256, and each log keeps its anchored start. Structure: the form of each file
  with no fingerprint, and of the new rows of a log. Consistency: two records of one fact agree. Bucket, with
  `--bucket`: each object has the size and the MD5 of its local file. An unanchored file gets a check of its
  form only. Authenticity is not checked: the command does not compare a file with its provider.
- `raw-check --copy COPY --scope PROTOCOL.json` compares a second copy from the providers
  ([sources.md](sources.md) section 8.24). A later time of change at the provider is not evidence of a revision.
  The exit code is 4 for an unexplained difference. Each file of the scope gets one comparison outcome:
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
- `store-check STORE --raw RAW --rebuilt STORE` does a check of a copy of the store
  ([sources.md](sources.md) section 8.25), in three areas. Database: the integrity of SQLite, the tables, the
  rows, the links and each broken rule. Comparison: each table against a store made again, by its natural key
  and its full content. Sources: each row of each raw file, read by `trust/independent/` with no code of the
  parsers. Do not run `chispa build` in the repository for it: the store in use is a result of the live operation.
- `fusion-check STORE --raw RAW` does a check of the fusion, the replay at a time and the fires
  ([method.md](method.md) section 10.5), in five areas: events, replay, variants, fires and times. Its second
  implementations follow the written rules and use no code of `fusion/` or `sources/`.
- `model-check EVIDENCE` does a check of the models, their predictions and their scores
  ([method.md](method.md) section 11.47). Its code is in `trust/model_check/`.

A new part (section 14.2, step 10) needs these three steps of the check of the models:

1. The owner approves the protocol, the data baseline, the controls and the findings register before the first run
   of `model-check`. Record each SHA-256. The owner approves the task of a new part before its training and
   evaluation runs (section 14.2, step 3).
2. In a scratch copy: `venv/bin/chispa scores --evidence SCRATCH/evidence`, then
   `venv/bin/chispa scores --evidence SCRATCH/control --control SEED` with the seed of the protocol. Do each two
   times: the folders must have the same bytes.
3. Run `venv/bin/chispa model-check SCRATCH/evidence --protocol P --protocol-sha256 S --data D --data-sha256 S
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
