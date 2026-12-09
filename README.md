![CHISPA Banner](src/chispa/service/web/static/chispa.png)

CHISPA fuses open satellite fire data into one common base, and it gives modular parts a fixed place to work on that base.
Each part answers one question about a possible fire, and each answer has a test that a reader can run again.
The aim is alerts that come earlier and that help a brigade decide where to go first.

![CHISPA Demo](src/chispa/service/web/static/demo.gif)

## What CHISPA is

A brigade gets fire data from many places. Polar-orbit satellites see small fires, but only a few times each day. Geostationary satellites look every 10 minutes, but with large pixels. The same fire can show as many records, and some records are not fires.

CHISPA is an open platform for that problem. It has four things:

- **A common base.** It reads the detections of NASA FIRMS, GOES and INPE, and it groups them into events: one alert for each event. One event is a possible fire, not always one fire.
- **An engine.** One pass puts the new detections into the store, makes the events, and saves what each part says about each new alert. A timer can start a pass each 5 minutes. A pass fits no model.
- **Modular parts.** A part is one module with one question, for example "is this a new fire?" or "where does this front go?". A new part needs no change of the engine.
- **An evaluation.** Each part has a hypothesis that we write before its result, a test on recorded years, and a score of its live answers. A negative result is published in the same way as a positive result.

What it is not: CHISPA never gives a permission to burn, and it does not replace an official alert system. Its first region is the Pantanal biome of Brazil. It reads satellite sources only. No brigade has used an alert yet, thus the true goal has no measure: the minutes to acknowledgment, and the share of alerts that were worth action.

## How it works

```
outside            sources/          fusion/              inputs/             parts/            answers/         service/
FIRMS, GOES,  -->  poller,     -->   store, events,  -->  the row of a   -->  one module   -->  one file    -->  event record,
INPE, layers       fetch             facts of an event    unit                for each part     for each alert   tools, dashboard
                                                             |                    ^
maps of burned ground (months later) ----------------------> the pool: rows of 2019 to 2026, with outcomes --> evaluation/
```

Each folder of `src/chispa/` is one layer with one rule, and a test does a check of each rule.

| Folder | What it does | Its rule |
|---|---|---|
| `sources/` | Gets data from outside: one module for each source, the poller and the fetch. | Only this folder asks a source for data. |
| `fusion/` | Makes the store, groups detections into events with a level, and gives the facts of an event. | The fusion reads detections only, never a burn scar. |
| `inputs/` | Makes the row of a unit: an alert at a moment, or a front at a look. | One function makes the row of a recorded alert and of an alert of now. |
| `parts/` | Has one module for each part. | A part reads rows only. |
| `answers/` | Asks each part for its answer, and saves one file that never changes. | It imports no module of the evaluation. |
| `evaluation/` | Makes the outcomes, one table of scores for the parts, and the score of the saved answers. | The layers above never import it. |
| `service/` | Gives the event record, the tools and the dashboard. | Only the command line imports it. |
| `trust/` | Does the checks of the data: the raw files against a manifest, the bucket and a provider copy (`chispa verify`). | It writes no file but one candidate manifest. Only the command line imports it. |

**One form for each question.** A part answers a question of this form:

> For a unit at a moment, with the inputs known then, what is the chance of an outcome, if a condition is true?

The fusion gives the unit. The inputs are only what CHISPA had at the moment. A later source gives the outcome, for example a map of burned ground. Each part learns from 2019 to 2024, and one table of scores has each part with the same columns.

**A gate before an alert.** A new part saves and scores its answers first. The event record gives its answer only when its name is in the gate (`config.ALERT_PARTS`).

**The parts of today:**

| Part | Question | Answer |
|---|---|---|
| Confidence | Does the alert have a new fire of 10 hectares or more? | A percentage, at 30 minutes and at 24 hours |
| Size | If it is a fire: does it end with 100 hectares or more, or with 1000? | A percentage for 100 hectares at 24 hours, else a rank |
| Chance of a front | For an alert with only GOES detections: does VIIRS see its event in 24 hours? | A percentage |
| Reach | If it is a fire: does it come to a building in 24, 72 or 168 hours? | A rank |
| Growth forecast | For a front of VIIRS pixels: new ground, large growth and direction, in 12 and in 24 hours? | A chance for each, in the biome only |
| Severity | Which alert first? | A number from 0 to 100: a heuristic, not a forecast |

**What we know today.** [docs/method.md](docs/method.md) section 7.5 has the hypothesis and the finding of each part, and [results/SUMMARY.md](results/SUMMARY.md) has each table. In short, with satellite sources only:

- The merge found 2864 of 4246 mapped fires in 2024, and the best single sensor family found 2668. It is not earlier for the typical fire.
- The confidence puts the alerts with a new fire first more frequently than the level of the fusion: a mean AUC of 0.7620 against 0.5851 at 30 minutes, for 2019 to 2024.
- The growth forecast is ahead of persistence for new ground: an AUC of 0.8706 against 0.7069 at 12 hours in 2025. Its direction is weak.
- No live answer has a score yet. The test of the parts is the alerts from 2 September 2026, and the saved live answers.

## How to use it

Python 3.12 or later is necessary. You do not need a key or an account for these steps.

```
python3 -m venv venv
venv/bin/pip install -e ".[dev]"
venv/bin/pytest
venv/bin/chispa build
venv/bin/chispa fuse --year 2023
venv/bin/chispa evaluate --year 2023
```

The command `build` downloads each raw file that is absent from `data/raw/`. The first run gets approximately 2.9 GB from the public bucket `gs://chispa_raw`. With `--offline` it uses only the local raw files. Then it makes the store, `data/chispa.sqlite`. This needs approximately 10 GB of memory and 7 minutes (2026-12-01: 9.8 GiB and 402 s for 2019 to 2026, `docs/sources.md` section 8.25). The store is a result: `build` makes it again from the raw files each time.

The commands, in groups. `venv/bin/chispa --help` gives each of them.

| Group | Commands | What they do |
|---|---|---|
| Record | `fetch`, `build`, `verify`, `store-check`, `fusion-check`, `fuse`, `poll` | Get raw files, make the store, do a check of the raw files against a manifest, do a check of a copy of the store and of its fusion, make the events, record the live rows |
| Trust of the models | `scores --evidence`, `model-check` | Write the evidence of the models, and do a check of the models, their predictions and their scores against an approved protocol |
| Live | `update`, `watch`, `serve` | One pass of the engine, the texts to the owner, the dashboard on this computer |
| Parts | `pool`, `scores`, `fit`, `score`, `forecast` | Make the rows, score each part, save each part, score the saved answers |
| Checks | `evaluate`, `burn`, `images`, `visibility`, `growth`, `severity`, `reach`, `fronts` and more | Make the result tables of one year |

- A command that makes results for a test year stops unless you add `--test-run`.
- After a change of the inputs: `chispa pool`, `chispa scores`, `chispa fit` and `chispa forecast --trees`, in that sequence.
- `chispa serve` starts the dashboard. The map needs a MapTiler key in `.env` (`MAPTILER_KEY`).

### Keys and logins

Only the fetch of new raw files, the bucket and the live operation need a key. Git ignores the file `.env`: do not put a key in a different file.

1. FIRMS: request a free key at https://firms.modaps.eosdis.nasa.gov/api/map_key/. Copy `.env.example` to `.env`, and write the key after `FIRMS_API_KEY=`.
2. Google: register a Cloud project for Earth Engine at https://code.earthengine.google.com, and write its ID after `EE_PROJECT=`. The use without payment is for non-commercial work. Install the [Google Cloud CLI](https://cloud.google.com/sdk/docs/install), then log in:

```
gcloud auth application-default login
gcloud auth application-default set-quota-project YOUR_PROJECT_ID
```

3. Do a check of the access: `venv/bin/chispa check`. The correct output has three lines: one for the bucket, one for FIRMS and one for Earth Engine. If the Earth Engine line fails after some weeks, run the login command again.

To write to the bucket, the login must also have write access to the bucket. [docs/contributing.md](docs/contributing.md) section 14.5 has the fetch of each source and the live operation.

## How to contribute

[docs/contributing.md](docs/contributing.md) has the steps, for a person and for an agent:

- **A new part** is one module of `parts/` and one name in a list (section 14.2).
- **A new input** is one column of the row (section 14.3).
- **A new source** is one module of `sources/` (section 14.4).

The rules, in short: write the hypothesis before the result, give the baseline, and publish a negative result. Run `venv/bin/pytest` and `venv/bin/ruff check src tests` before a pull request. [CLAUDE.md](CLAUDE.md) has the rules of the repository, [docs/method.md](docs/method.md) has each method and each result, and [docs/sources.md](docs/sources.md) has the checked facts of each source.

## Data and acknowledgements

[docs/sources.md](docs/sources.md) section 8 has each source, its content and its terms. Each source owns its data. The public bucket has a file `README.txt` with the terms of each source.

- FIRMS: we acknowledge the use of data from NASA's Fire Information for Resource Management System (FIRMS) (https://earthdata.nasa.gov/firms), part of NASA's Earth Science Data and Information System (ESDIS).
- GOES: NOAA GOES-16 ABI Level 2 Fire/Hot Spot Characterization, from the NOAA Open Data Dissemination Program.
- INPE: INPE. Banco de Dados de queimadas. Disponível em: http://www.inpe.br/queimadas/bdqueimadas. Acesso em: 20 nov. 2026. INPE gives no named licence: it publishes its files as open data. Our copy is not an official INPE service.
- MapBiomas Fogo: CC BY 4.0. Alencar et al. 2022, Remote Sensing 14(11), 2510.
- Map data from OpenStreetMap, under the ODbL. Google Open Buildings: W. Sirko et al. 2021, Continental-scale building detection from high resolution satellite imagery, arXiv:2107.12283, CC BY 4.0.
- Burn days: NASA MODIS MCD64A1 Version 6.1. https://doi.org/10.5067/MODIS/MCD64A1.061. IBGE: Biomas e Sistema Costeiro-Marinho do Brasil, 1:250 000. Rio de Janeiro: IBGE, 2019.

## Language and licence

All text is written to the ASD-STE100 Simplified Technical English writing rules. We do not claim certified compliance. Apache-2.0
