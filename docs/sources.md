# Data sources

This file gives the checked facts and the rules for each external data source.
The section numbers are fixed. Other files refer to them.

## 8. Data sources

The sources, in short. The numbered sections below have the checked facts of each.

| Source | Content | Access |
|---|---|---|
| [NASA FIRMS](https://firms.modaps.eosdis.nasa.gov/) | VIIRS and MODIS hotspots | Free key |
| [GOES-16 and GOES-19](https://registry.opendata.aws/noaa-goes/) | Fire product at intervals of 10 minutes, with a mask of what the sensor examined | Open |
| [NASA CMR](https://cmr.earthdata.nasa.gov/search/) | The time and the ground of each VIIRS pass | Open |
| [INPE Queimadas](https://terrabrasilis.dpi.inpe.br/queimadas/portal/) | Hotspot database for Brazil | Open |
| [MapBiomas Fogo](https://brasil.mapbiomas.org/) | Burn scar maps: where a fire burned | Open |
| [MODIS MCD64A1](https://doi.org/10.5067/MODIS/MCD64A1.061) | Burn days: when a fire burned | Open |
| [IBGE](https://www.ibge.gov.br/) | Border of the Pantanal biome | Open |
| [Sentinel-2](https://developers.google.com/earth-engine/datasets/catalog/COPERNICUS_S2_SR_HARMONIZED) | Images of 10 m to 20 m, for the burn check of events | Open |
| [MapBiomas Monitor do Fogo](https://brasil.mapbiomas.org/monitor-do-fogo/) and [Sentinel-1](https://developers.google.com/earth-engine/datasets/catalog/COPERNICUS_S1_GRD) | The burned ground of each month, and radar backscatter: candidates for the burned ground | Open. Terms not checked. |
| [Google Open Buildings](https://developers.google.com/earth-engine/datasets/catalog/GOOGLE_Research_open-buildings_v3_polygons) and [OpenStreetMap](https://www.openstreetmap.org/copyright) | Buildings, roads, power lines and named places, for the measure of what fires reached | Open: CC BY 4.0, and the ODbL for OpenStreetMap. Not in the bucket |
| MapBiomas land cover, [WDPA](https://www.protectedplanet.net/), [GHSL](https://human-settlement.emergency.copernicus.eu/) and [ERA5-Land](https://developers.google.com/earth-engine/datasets/catalog/ECMWF_ERA5_LAND_HOURLY) | Land cover, protected and indigenous land, and people, for the severity. The weather of each day, for the inputs of an alert and of a front. [Open-Meteo](https://open-meteo.com/) (data: CC BY 4.0; its free API is for non-commercial use) gives the weather of the newest days to the live growth forecast. The bucket has its weather forecasts of the past, for the test of section 11.30 of the method | Open. Terms not checked. |

Each source owns its data. `README.md` has the attribution text of each source, and the public bucket has a file
`README.txt` with the terms of each source.

Each fact here that is marked `UNVERIFIED` comes from memory, not from a check.
Do a check against the source documentation before you write code that uses the fact.
When you complete the check, remove the mark and correct the fact.
A fact with the mark "Checked" gives the date of a check against the live source.

### 8.1 NASA FIRMS

Checked 2026-11-19 with live requests.

- Content: hotspots from VIIRS (375 m) and MODIS (1 km) on polar-orbit satellites.
- Access: a CSV API with a free key. The key name in our environment is `FIRMS_API_KEY`.
- Request form: `/api/area/csv/{key}/{product}/{west,south,east,north}/{days}/{start_date}`.
- Products for 2023 and 2024: `VIIRS_SNPP_SP`, `VIIRS_NOAA20_SP`, `VIIRS_NOAA21_SP` (from 2023-03-01) and `MODIS_SP`.
- The near-real-time products hold only the last few months. Do not use them for 2023 or 2024.
- One request gives a maximum of 5 days. For `GOES_NRT` the maximum is 2 days.
- The limit is 5000 transactions in 10 minutes.
- The time field `acq_time` is UTC as a number with no leading zeros: `513` is 05:13.
- VIIRS confidence is `l`, `n` or `h`. MODIS confidence is a percentage, 0 to 100.
- An `frp` of -999 is no value: the parser stores none. 1 of the 6 rows of the GOES sample (`tests/samples/firms_GOES_NRT.csv`)
  has it. The meaning of -999 is `UNVERIFIED`: no FIRMS page was checked. Found by the independent row reader, 2026-12-01.
- The parser also stores no value for each other negative `frp`. The archive files of 2019 to 2026 have 1 such row:
  MODIS Aqua, 2021-08-18 05:08 UTC, -17.0616, -58.3027, `frp` -1.3 (`firms/MODIS_SP/2021-08-14_5d.csv`). INPE gives the
  same pixel with -1.3, and the INPE parser keeps it (section 8.3). The meaning of a negative FRP is `UNVERIFIED`.
  Rule 17 of section 8.7 gives the decision of the owner.
- A FIRMS file can have one row two times: the same satellite, time and position. In the archive files of 2019 to 2026,
  4672 rows repeat a row of the same file: 4649 with the same FRP, 23 with another FRP (21 GOES-16 rows, 2 Suomi NPP
  rows). Example: the GOES-16 scan of 2022-09-20 01:10 UTC at -21.118559, -58.94474 has the FRP 1057.13 and 52.7164.
  The store keeps the first row of a key (rule 16 of section 8.7). The cause at FIRMS is `UNVERIFIED`. Found by the
  check of the store (8.25).
- The limits that make MODIS classes (30 and 80) come from memory of the MODIS user guide. `UNVERIFIED`
- The pixel size is in the fields `scan` and `track`, in kilometres. We use it for the footprint.
- The archive products are a substitute for the live products. The live detections can be a little different.
- The archive has a field `type` that marks static heat sources. The live products do not have it. Do not use it.
- FIRMS does not give the publication time. `config.py` holds a delay estimate for each sensor family.
- An empty result is a file with only the header line. A bad key gives HTTP 400.
- Each satellite passes approximately two times each day. Thus the gap between observations is hours.

Checked 2026-11-23 with live requests, for the 2025 data:

- The archive products `VIIRS_SNPP_SP`, `VIIRS_NOAA20_SP`, `VIIRS_NOAA21_SP` and `MODIS_SP` have data to 2026-08-31.
- In `GOES_NRT`, the `satellite` field changed in 2025. On 2025-03-15 it had `G16`. On 2025-04-10, 2025-08-15 and 2025-12-15 it had `G19`.
  The rows of `G19` have the mask class in the `confidence` field, as the rows of `G16`. We use `G19` with the platform name `GOES19`.
- The same days also had `G19FRP`, `Met10` and a new value `Met12`. We do not use them, as before.
- April 2025 has GOES detections on 14 days. Each other month has them on 26 days or more. Checked 2026-11-23:
  - FIRMS gives `G16` to 2025-04-07 and `G19` from 2025-04-06. The two are in the rows of 6 and 7 April.
  - FIRMS has no `G19` row in the Pantanal box on 13 to 18 April and on 22 to 30 April.
  - The NOAA bucket `noaa-goes19` has all 144 files for 11, 16, 23 and 27 April. The bucket `noaa-goes16` has none for those days.
  - In 12 scans of each of those days, the window of the box had 3, 0, 1 and 0 fire pixels. The sensor examined
    84, 51, 24 and 17 percent of the window: the days with no row had much cloud.
  - Thus we found no hole in April 2025: the raw files exist, and they have almost no fire pixels. We read one scan of each two hours, not all.
- Not checked: holes in the `G19` record of the other months of 2025. A hole in 2024 was seven weeks long.
- The 2025 store has 200 140 detections, 17 146 fires and 589 counted fires: a year with few fires.
- The burn scar asset has the band `burned_monthly_2025`. The burn day product has one image for each month of 2025.

Checked 2026-11-23 with live requests, for the data of 2026 before the live logs:

- The archive products (`_SP`) have data to 2026-08-31. FIRMS gives the last day of each product at `/api/data_availability/csv/{key}/ALL`.
- The live products `VIIRS_SNPP_NRT`, `VIIRS_NOAA20_NRT` and `MODIS_NRT` have data from 2026-09-01. `VIIRS_NOAA21_NRT` has data from 2024-01-17.
- A request for an archive product after its last day gives no row and no error. Thus `fetch firms` asks FIRMS for the last day,
  and it gets the live product of the same satellite for the later days.
- A request on 2026-10-10 for 2 days gave no row for each of the four live products. Not checked: if this is a hole or two days with no fire.
- The rows of a live product from the archive have no time of the first view. Their `available_at` is an estimate, as for 2023 to 2025.
- INPE has the monthly files of 2026 to November. The file of a month in progress changes each day: we get the months to October.
  INPE also has a file for each day (`focos/csv/diario/`). We do not read it. Thus 1 to 19 November 2026 has no INPE detection.

Checked 2026-11-25 with the download of 2019 to 2022 (`chispa fetch firms --year`):

- The archive products `VIIRS_SNPP_SP`, `VIIRS_NOAA20_SP` and `MODIS_SP` have rows for each of the four years.
  The Pantanal box has 457 691 rows of the three in 2019, 666 289 in 2020, 427 416 in 2021 and 111 616 in 2022.
- `VIIRS_NOAA21_SP` has no row in these years, and a request gives a file with only the header line.
- `GOES_NRT` has no row before 2022-08-09. A request for a day before it also gives only the header line.
  From 2022-08-09 to the end of 2022 it has 193 061 rows in the box, with each value of the `satellite` field.

### 8.2 GOES fire product

Checked 2026-11-19 with live requests and one raw file.

- Content: the ABI Fire Detection and Characterization product, full disk, at intervals of 10 minutes.
- GOES-16 has files for 2023 and 2024. GOES-19 has files for 2025. GOES-16 has no files for August 2025.
- The pixel is 2.0 km at the point below the satellite. It is larger over the Pantanal.
- Raw files: bucket `noaa-goes16`, prefix `ABI-L2-FDCF/{year}/{day_of_year}/{hour}/`. No key is necessary.
- One raw file is approximately 1.6 MB. One year is approximately 86 GB.
- One raw file was available 10 minutes after the start of its scan. This is one sample, not a rule.
- FIRMS gives the same detections as CSV rows in the product `GOES_NRT`, from 2022-08-09.
- We get GOES detections from FIRMS, not from raw files. This prevents an 86 GB download.
- In `GOES_NRT`, the `satellite` field has three values. Use only `G16`.
  - `G16`: the NOAA product. The `confidence` field holds the mask class.
  - `G16FRP`: a different algorithm on the same instrument. Its origin is `UNVERIFIED`. Do not use it until we know.
  - `Met10`: Meteosat, at a very oblique angle over the Pantanal. Do not use it.
- FIRMS keeps only the mask classes 10, 11, 30 and 31: good and saturated fire pixels.
- FIRMS drops the cloud-contaminated and probability classes (12 to 15 and 32 to 35).
- Check for one scan (2024-08-15 15:00 UTC, Pantanal box): 99 of 99 FIRMS rows agree with a raw pixel. FIRMS dropped 18 raw pixels of the other classes.
- Thus our GOES data has no low-probability detections. Say this limit in the results.
- FIRMS has no `G16` rows from 2024-09-28 15:00 to 2024-11-16 23:40 UTC. Found 2026-11-20.
- The module `sources/goes.py` fills this gap from the raw NOAA files, with the same four mask classes.
- Check for one hour outside the gap (2024-08-15 15:00 to 15:50): 692 of 692 pixels agree with FIRMS in position, class and FRP.
- The raw record has holes too. The largest are 2024-09-28 15:00 to 2024-09-29 02:20 and 2024-10-02 11:10 to 15:50.
- The scan of 2024-09-28 15:00 exists, but each pixel in it has the class "unprocessed".
- The gap fill gave 150 680 detections from 4859 scans.
- Some days in November 2024 have shorter holes. Each 2024 result must say that GOES has holes in this period.
- A scan with no fire pixel gives no row. Thus we cannot find a hole in the FIRMS record from the row counts.
- Some scans have two raw files. The read of the archive takes the newest file. The live poller takes the file that came first: a pass cannot wait for a second file.
- We do not keep the raw GOES files, because the gap is approximately 11 GB. We keep one CSV file of fire pixels for each day.
- The `source` value of these detections is `noaa`.

### 8.3 INPE Queimadas

Checked 2026-11-19 with live requests.

- Content: the Brazilian national hotspot database.
- Access: open CSV files at `dataserver-coids.inpe.br/queimadas/queimadas/focos/csv/`. No key is necessary.
- Use the monthly files in `mensal/Brasil/`. They are `.zip` for 2023 and `.csv` for 2024.
- The monthly files for 2024 are 1.2 GB together. The largest is 389 MB. The 2023 files are 185 MB together.
- The server is slow. A download with a short timeout gives a file that is not complete.
- The satellite counts in this section came from such a file. They show which satellites exist, not how many rows.
- Fields: `id`, `lat`, `lon`, `data_hora_gmt`, `satelite`, `bioma`, `frp`, `numero_dias_sem_chuva`, `precipitacao`, `risco_fogo` and place names.
- The `bioma` field lets us select the Pantanal with no border file.
- Satellites: NOAA-21, NOAA-20, GOES-16, NPP-375, NPP-375D, AQUA, TERRA, METOP-B, METOP-C, NOAA-18, NOAA-19, MSG-03.
- The meaning of the suffix `D` and of `M-M` and `M-T` is `UNVERIFIED`. We use only the satellite name.
- We do not use MSG-03. It is a Meteosat satellite.
- Some rows have no `frp` field.
- METOP, NOAA-18 and NOAA-19 carry the AVHRR sensor. FIRMS does not give it. It is a sensor family that only INPE adds.
- INPE uses its own detection method on GOES-16. Its GOES counts are not the FIRMS counts.
- INPE gives a GOES time approximately 7 minutes after the start of the scan. FIRMS gives the start of the scan.
- For the polar-orbit satellites, the INPE time and the FIRMS time of one pass differ by one or two minutes.
- The store has 1 135 655 INPE detections for the Pantanal box in 2023 and 2024.
- Some rows have positions with only two decimal places.
- 12 rows in the box have a negative `frp`, -0.1 to -1.8: 1 MODIS row of 2021 and 11 VIIRS rows of August and
  September 2024. The parser keeps the value, thus the store has 12 detections with a fire power below zero. The meaning
  is `UNVERIFIED`. No event has its highest fire power from them. Rule 17 of section 8.7: the store must keep none.
- A file can have one row two times, with the same satellite name: 504 rows in the box of the files of 2019 to 2026,
  434 with the same FRP and 70 with another FRP. The store keeps the first row of a key (rule 16 of section 8.7). For
  3 events the other row has a higher FRP than the highest of the event: by 0.1, 0.07 and 0.26 MW. Found by the check
  of the store (8.25).
- An INPE hotspot and a FIRMS hotspot from the same satellite pass are one observation, not two.

Checked 2026-11-25 with live requests, for the years before 2023:

- The folder `mensal/Brasil/` has the months from January 2023. An older year is one file in the folder
  `anual/Brasil_todos_sats/`: `focos_br_todos-sats_{year}.zip`, 66 to 81 MB for each year from 2019 to 2022.
- An annual file has other field names: `latitude`, `longitude` and `data_pas`, with spaces around the two positions.
- `data_pas` is a UTC time: the NOAA-20 rows of 2019 in the Pantanal box are at 03 to 06 hours and at 16 to 18 hours.
- Each annual file has GOES-16 rows from the method of INPE: 50 958, 249 940, 144 257 and 27 317 rows in the Pantanal
  box in 2019, 2020, 2021 and 2022. FIRMS has no GOES row before 2022-08-09 (section 8.2).
  Thus 2019, 2020 and 2021 have GOES detections only from INPE, and 2022 has the rows of FIRMS from 9 August.
- The annual file of 2019 also has the satellite NOAA-15: 222 rows in the box. We do not use it.

Checked 2026-11-25 with the raw files, for the dryness fields of a row:
No code reads these fields now: commit `8849579` is the last one with their reader.

- A monthly file and an annual file have the fields `numero_dias_sem_chuva`, `precipitacao` and `risco_fogo`.
  A live file of 10 minutes has only `lat`, `lon`, `satelite` and `data`: INPE adds the three fields later.
- In the Pantanal box, 828 365 of the 829 990 rows of 2020 have the days with no rain and the rain, and 802 427 have a
  fire risk. Each of the 157 960 rows of September 2024 has the first two, and 154 671 have a fire risk.
- The days with no rain go from 0 to 120. The rain is 0 for 3 of 4 rows or more. The fire risk goes from 0 to 1, and it
  is 1 for half of the rows or more. An absent fire risk has the mark -999.
- In the annual file of 2022, 4411 of the 80 418 rows of the box have no value for the days with no rain.
- `UNVERIFIED`: the unit of the rain (we read millimetres), and if the rain and the fire risk use the hours after a detection.

Checked 2026-11-25 with the store, for the GOES rows of INPE in the Pantanal box
(`sqlite3 data/chispa.sqlite`, the table `detections` with `sensor_family = 'abi'`, by `source` and by month):

- No GOES row of INPE has a fire power in 2019, 2020 and 2021: 50 958, 249 940 and 144 257 rows.
  In 2022, 13 449 of the 27 317 rows have none. Each of the 195 085 rows of 2023 has one.
  Thus an alert with only GOES rows has no fire power before 2022, and it has one from 2023.
- From August 2022 the store also has the GOES rows of FIRMS. In most months INPE has 0.03 to 0.46 rows for each row
  of FIRMS. In five months it has more: 0.47 in October 2023, 0.79 in November 2023, 1.22 in December 2023
  (35 350 and 29 082 rows), 1.04 in January 2024 and 0.62 in February 2024.
  October and November 2024 are not in this comparison: FIRMS has a gap there (section 8.2).
- We do not know the cause of those five months. `docs/method.md` section 11.22 gives what they do to the growth risk.

Terms, from a check of the INPE pages on 2026-11-20:

- INPE calls the files "open data for public use", free of charge, for any user.
- INPE gives no named licence for these files. No page permits or prohibits a public copy.
- The CC BY-SA 4.0 licence on the TerraBrasilis site is for a different INPE programme. Do not use it for these files.
- Citation that INPE asks for: `INPE. Banco de Dados de queimadas. Disponível em: http://www.inpe.br/queimadas/bdqueimadas. Acesso em: <date>.`
- The owner decided on 2026-11-20 to put the INPE files in the public bucket, with the citation and a note that the copy is not official.
- The owner asks INPE for a written answer (cienciasdaterra@inpe.br). If INPE objects, remove the files from the bucket.

### 8.4 Open-Meteo

Checked 2026-11-19 with live requests.

- Content: recorded weather, weather forecasts and air quality.
- Access: a JSON API. No key is necessary. The free API is for non-commercial use.
- Use the archive API for 2023 and 2024. Use the forecast API for burn conditions.
- The air quality API gives hourly `aerosol_optical_depth` for 2022, 2023 and 2024 in the Pantanal.
- The weather grid is coarse. A value is for a grid cell, not for a point.
- The AOD grid has cells of approximately 0.4 degrees (44 km). Checked 2026-11-21: five points on one latitude gave three different series.
- One request accepts a list of positions.

Checked 2026-11-25 with a live request and on the pages `open-meteo.com/en/terms` and `open-meteo.com/en/pricing`:

- The archive API (`archive-api.open-meteo.com/v1/archive`) gives, for each day and with the model `era5`: the sum of
  rain in mm, the largest wind speed and the largest gust in km/h, the wind direction, the largest temperature, the
  smallest relative humidity and the largest vapour pressure deficit in kPa. An answer is for a cell of 0.25 degrees.
- The free API is for non-commercial use: less than 10 000 calls each day, 5000 each hour and 600 each minute.
  A request for more than 2 weeks, or for more than 10 variables, counts as more than one call for each position.
- Thus the Pantanal box at 0.25 degrees (609 positions) for 2018 to 2025 is approximately 115 000 calls: 12 days.
  We do not use it for the recorded years (section 8.21). It stays a candidate for a forecast for a live alert.
- The weather data has the licence CC BY 4.0.

Checked 2026-11-26 with live requests, for the weather of a live alert (`docs/method.md` section 11.22):

- The archive API with the model `ecmwf_ifs` (cells of 9 km) had each day to 2026-11-26, the day of the request.
  With `era5`, `era5_land` and `era5_seamless` the newest day was 2026-11-20. The forecast API with `past_days=92`
  gave the 92 days before the day of the request and the 7 days from that day. Each gave the sum of rain, the
  largest wind speed, the dominant wind direction and the largest vapour pressure deficit of a day.
  The historical forecast API had values for 2019-01-01.
- One request for 101 days and 4 measures needed approximately 2 seconds: 770 requests in 40 minutes.
- A comparison for the 770 alerts of the 2026 test at 30 minutes, outside the repository: the six weather inputs to
  7 days before an alert, from ERA5-Land (our files) and from `ecmwf_ifs`. The correlation is 0.87, 0.92 and 0.94
  for the rain of 7, 30 and 90 days. It is 0.78 for the days with no rain, 0.85 for the wind and 0.90 for the
  dryness of the air. The level is not the same: the rain sums of IFS are 1.18 to 1.20 times those of ERA5-Land, and the mean
  wind is 15.3 against 11.7 km/h. The dryness of the air has the same level: 2.49 and 2.52 kPa.
- In ERA5-Land, we compared the inputs to 7 days before with the inputs to 1 day before. The correlation is 0.99 and
  0.97 for the rain of 90 and 30 days. It is 0.66 for the rain of 7 days, 0.22 for the wind and 0.48 for the dryness.
- `UNVERIFIED`, read by a research agent on the pages of Open-Meteo: `ecmwf_ifs` starts in 2017 and gets new hours
  each 6 hours, and its series changes when ECMWF changes its model. The free limit is also 300 000 calls each month.
  The archive API is not in the plan "Standard". One position counts as (measures / 10) x (days / 14) calls, 1 or more.

Checked 2026-11-26 with live requests, for the weather of a live growth forecast (`sources/openmeteo.py`):

- The archive API with `models=ecmwf_ifs` and `timezone=GMT` gives the hourly fields `temperature_2m`, `dew_point_2m`,
  `wind_speed_10m`, `wind_direction_10m` and `precipitation` in degrees Celsius, km/h, degrees and mm.
  A request with a list of positions gives a list of answers in the same sequence.
- An answer does not have the positions of its request: it has the positions of the cells of the model. Thus
  `sources/openmeteo.py` saves a second file beside each answer, with the positions and the days of the request
  (from 2026-11-29). A reader finds the newest answer for a position and a day with it. The 32 older answers
  have no such file, and no reader finds them.
- A request at 04:37 UTC for the day of the request gave a value for each of its 24 hours: the hours after the
  request are forecast hours. The forecast API with the same model gave the same values for the day before.
- `wind_direction_10m` is where the wind comes from. With the reverse direction, the blocks of 6 hours of two cells on
  19 and 20 November 2026 were in 45 degrees of the blocks of ERA5-Land for 15 of 16 blocks.
- A check outside the repository on the 2044 fronts of September 2024 (247 cells, 61 days, 7 requests of 40 cells):
  the trees of 2019 to 2023 got the weather inputs from ERA5-Land, then from IFS. For new ground at 12 hours, the AUC
  was 0.8395 and 0.8412, and the mean stated chance 0.245 and 0.243. A stated chance changed by more than 0.10 for
  2 of 1931 fronts at 12 hours and 42 of 1845 at 24 hours. The direction was in 45 degrees for 226 and 222 of 372 fronts.
- The inputs in that check, ERA5-Land and IFS: the largest wind 14.4 and 16.3 km/h (correlation 0.85), the dryness
  5.25 and 4.98 kPa (0.94). The correlation of the rain of 7 days was 0.65. September is a dry month:
  a month with much rain is not checked.

Checked 2026-11-27 with live requests, for the weather forecast that we had at a look (`docs/method.md` section 11.30):

- The Previous Runs API (`previous-runs-api.open-meteo.com/v1/forecast`) gives, with the end `_previous_day1` or
  `_previous_day2` on the name of a field, the value that a model predicted 1 day or 2 days before each hour.
- With the model `ecmwf_ifs025`, the five fields of `sources/openmeteo.py` had a value for each hour of 2025-01-03,
  2025-03-01, 2025-06-15, 2025-09-01, 2026-09-01 and 2026-11-19, for the two leads. For 2024-02-10 the dew point had
  no value, and 2023-09-01 had no value. The model `ecmwf_ifs` (9 km) had no such value for 2025-09-01.
- The cells of `ecmwf_ifs025` are 0.25 degrees: a request for 18.00 S, 57.00 W gave that position.
- The fronts of 2025 and 2026 need 585 requests of 3 days, with 2732 positions in all: the files of
  `data/raw/openmeteo_previous`.
- An answer has the headers `X-RateLimit-Cost`, `X-RateLimit-Limit` and `X-RateLimit-Window`. A request of 3 days
  with the 10 fields cost 1 call for each position: 21 calls for 21 positions. The limit was 600 calls in 60 seconds.
- A request to this address can get no answer. In the first four runs of the test, a request got no answer in
  120 seconds after 32 to 35 answers. The same request, 11 seconds later, got its answer in 0.7 seconds.
  A pause of 2 seconds between two requests did not prevent this. A connection can also drop.
  We do not know the cause.
- Thus the code of the test waited 30 seconds for an answer, then sent the request again.
  With that, 24 of 432 requests got no answer, and each of their 408 files came.
- With `ecmwf_ifs025`, the fields `dew_point_2m`, `relative_humidity_2m` and `vapour_pressure_deficit` of 1 day
  before had no value from 2026-04-17 15:00 to 2026-04-22 23:00 UTC, at 18.00 S, 57.00 W: 129 hours. The temperature
  had its values, and those fields of 2 days before had theirs. The model `ecmwf_ifs` (9 km) had each value.
- In the 585 files, no other field has an hour with no value. 8 files and 21 of the 2732 positions have that hole.
  The code of the test kept such an hour as no value: the dryness of its day was absent.
- The owner agreed on 2026-11-27 to a copy of the 585 files in the bucket (`openmeteo_previous/`). Its file
  `README.txt` has the terms: CC BY 4.0, with credit to Open-Meteo. The code of now does not read these files.
  The commit `39b6a49` has the code of the test (`docs/method.md` section 11.30).
- A check outside the repository: 17 of the 1680 fronts of 2026 have the first day after their look in those days.
  At 12 hours, 5 of them are in the 560 rows of the fronts of 3 pixels or more, and 5 in the 684 rows of the small
  fronts. None of them had new ground at 12 hours. At 24 hours, 1 had new ground.
- The forecast API (`api.open-meteo.com/v1/forecast`) with `models=ecmwf_ifs` gave each hour of the five fields from
  40 days before the request to 8 days after it (09:46 UTC). The archive API refused an end date after the day of
  the request. The growth forecast does not use the hours after a look (`docs/method.md` section 11.30).
- `UNVERIFIED`, read on the page of that API: the Historical Forecast API joins the first hours of each run. It is
  near the weather that came, not a forecast with a lead time.
- Checked 2026-11-28 at 01:00 UTC with a live request for one cell (17.5 S, 57.5 W): the archive API with the model
  `ecmwf_ifs` gave each hour of 2026-11-21 to 2026-11-26. The growth risk of a live alert reads such days only if
  ERA5-Land does not have them (`docs/method.md` section 11.35).

Checked 2026-11-29 with the requests of the weather test (`docs/method.md` section 11.46, `chispa fetch openmeteo`):

- The archive API with `models=ecmwf_ifs` gave each hour of the five fields for each day that we asked for, from
  2024-12-02 to 2026-11-20: 85 requests with 2985 positions in all, and 92.0 MB. A request had 40 positions or
  fewer, and the days of one month.
- With a pause of 6 seconds between two requests, no request got a refusal (the status 429). The 48 requests
  of 2025 needed 352 seconds.
- Two connections dropped in those requests: one reset, and one with no answer in 120 seconds. The same
  request got its answer in the next run. Thus the fetch sends a request a maximum of 3 times.
- The files are in `data/raw/openmeteo` on the computer of the test, and not in the bucket.

### 8.5 MapBiomas Fogo

Checked 2026-11-19 against the MapBiomas pages, the method document for Collection 5.1 and Alencar et al. 2022.

- Content: maps of burned area in Brazil from Landsat imagery at 30 m. This is our ground truth.
- Use Collection 5.1. It has the years 1985 to 2025, thus 2023 and 2024.
- Use the layer `burned_monthly_{year}`. Each pixel value is the month of the burn, 1 to 12.
- The month is the month of the Landsat image with the lowest burn index. It is not the month of ignition.
- Thus the month can be later than the true burn, and a pixel has only one month in a year.
- There is no layer with the day of the burn.
- The files are for all of Brazil. We must clip them to the Pantanal.
- The published GeoTIFF addresses gave HTTP 403 to a request with no login on 2026-11-19.
- Access is through Google Earth Engine. Checked 2026-11-20: the asset has the bands for 2023 and 2024 at 30 m.
- Asset: `projects/mapbiomas-public/assets/brazil/fire/collection5_1/mapbiomas_fire_collection51_monthly_burned_v1`.
- The Cloud project ID is in the environment variable `EE_PROJECT`.
- Earth Engine uses the Google login of `gcloud` on the computer. The command `earthengine authenticate` was blocked for the owner account.
- Checked 2026-11-26 on the Earth Engine page "noncommercial tiers": from 2026-04-27, a non-commercial project has a
  quota of compute for each calendar month. The Community Tier has 150 EECU-hours. A tier with a billing account has 1000.
- Above the quota, the project is in restricted mode until the first day of the next month, at midnight Pacific Time.
  Requests continue, with fewer in parallel and fewer workers. The page gives no number for these limits.
- On 2026-11-26 a run of `chispa flames` got the warning that our project is in restricted mode. The wind download of
  2018 to 2026 and two runs of `chispa flames` came before it. The owner raised the tier of the project on
  2026-11-27: a request on that day gave no warning.
- Licence: CC BY 4.0. Cite Alencar et al. 2022, Remote Sensing 14(11), 2510.

What we store, from the download of 2026-11-20:

- `fetch scars` reads the layer on its own 30 m grid, with no resampling, as 130 tiles for each year. The tiles for two years are 8 MB.
- The Pantanal box is a grid of 25 975 rows and 18 554 columns.
- `build` keeps the pixels in the biome border and groups pixels that touch and have the same month into scars.
- Then `build` groups the scars into fires. `docs/method.md` section 11.3 gives the rule. The store holds the fires, not the scars.
- 2023: 66 349 scars, 29 210 fires, 627 508 hectares. 2024: 703 889 scars, 380 530 fires, 2 212 767 hectares.
- Most scars are very small. A cause is the month split: one burned area with two image dates becomes pieces with different months.
- Thus the evaluation uses fires, reports by fire size and by area, and uses a minimum fire size.
- `build` needs approximately 5.5 GB of memory for the scar step.

Independence from hotspots:

- The model uses only four spectral bands. It does not use hotspots as an input.
- The authors used hotspots and MODIS burned area to select which Landsat scenes to sample for training.
- A hotspot filter removes some scars, but only in Amazon forest. It does not apply to the Pantanal.
- Thus the ground truth for the Pantanal is almost independent of our detections. Say "almost", and give the reason.
- Do not use the product "Monitor do Fogo" as the ground truth for the fires that no source detected.
  Almost none of its burned pixels in the Pantanal is far from a hotspot: section 8.18 has the check.

Checked 2026-11-25 with live requests to Earth Engine, for the ground that burned before an alert
(`docs/method.md` section 11.22):

- `chispa fetch burned --year` reads the layer `burned_monthly_{year}` of the same asset (`sources/burned.py`).
  It saves, for each cell of the layer grid, the share of its 100 pixels that have a burn, in percent.
  One year is one file of approximately 0.4 MB. The read of one year needs approximately 2 minutes.
- A comparison for 2020: the share from Earth Engine is equal to the share from the scar tiles on disk for each of
  the 4 817 435 cells. 332 156 cells have a share of half or more.
- The folder `collection5_1` also has `..._time_after_fire_v1` and `..._year_last_fire_v1`, with one band for each
  year from 1985 to 2026. In the band `time_after_fire` of a year, a pixel that burned in that year has 0. A pixel
  with no burn from 1985 has no value. Thus the band of a year has the fires of that year.
- In a window of the north Pantanal (57.6 W to 57.3 W, 17.9 S to 17.6 S), the band of 2020 has 0 for 632 262 pixels,
  and the band of 2021 has 1 for 761 499 pixels. We did not find the cause of the difference. We do not use these assets.

Checked 2026-11-26 with live requests to Earth Engine, for the day that the map of a year comes:

- The asset of Collection 4, with the years to 2024, changed last on 2025-05-21. That of Collection 5, with the
  years to 2025, on 2026-04-09. That of Collection 5.1, which we read, on 2026-08-27.
- Thus the map of a year is in Earth Engine in April or May of the next year, or later. An alert of the first
  months of a year cannot have it. `UNVERIFIED`, read by a research agent on the pages of MapBiomas: the public
  release of the three collections with 2023, 2024 and 2025 was on 2024-06-18, 2025-06-24 and 2026-07-21.

Known errors of the ground truth:

- The only published accuracy is for Collection 1: more omission than commission. `UNVERIFIED` for the exact numbers and for the Pantanal.
- The authors report commission errors in wetlands and dry lagoons. This is important for the Pantanal.
- The method removes burned areas of 1.4 hectares or smaller. A fire of that size cannot have a scar.

### 8.6 Cameras and community reports

- No recorded data at this time.
- The data model accepts these sensor families from the start.
- Do not write an adapter until real data exists.

### 8.7 Rules for all sources

1. Read keys from environment variables. Do not write a key in a file that git tracks.
2. Save each raw download in `data/raw/` before you parse it. Do not change raw files. The raw GOES files are the only exception (section 8.2).
3. Do not download a file again if the raw file exists.
4. Obey the rate limits of each source. Add a delay between requests.
5. The bucket records the upload time of each raw file. The store does not record files.
6. Keep the attribution text that each source requires in `README.md`.
7. `data/` is not in git. A reader must be able to make it again with the command `chispa build`.
8. A network error must stop the run with a clear message. Do not continue with partial data in silence.
9. The bucket `gs://chispa_raw` holds raw files, and the sealed reference of `chispa verify` below `reference/`
   (owner, 2026-12-14). Never put the store, code or a private key in it.
10. A file in the bucket never changes. To correct a raw file, give the new file a new name.
11. The code reads the bucket with plain HTTPS and no login. Only the function `push` uses a Google login.
12. Do not use `--push` for a new source until the owner agrees. The owner agreed for each source that is in the bucket now.
13. The store is a result. Do not edit it by hand. Change the parser or the raw files, then build again.
14. The file `README.txt` in the bucket gives the terms of each source. Update it when a source is added.
15. Each raw file is in one file family, with one role (`trust/raw_files.py`). The role says how a file can
    change after its first write, and what `chispa raw-check` wants ([contributing.md](contributing.md) section 14.6):

| Role | How a file of the role changes | What the check wants |
|---|---|---|
| fixed | Written one time. | The SHA-256 of the manifest. |
| log | A CSV log that gets rows only at its end (`polls.append_rows`). | The anchored start, and full rows after it. New rows for a day before the read-back of the poller go to a person. |
| growing | A live mask file, written again as a whole with its old scans and a new scan (`live._add_mask`). | Schema 2: the anchored scans, with no change, at the start. Schema 1: a change goes to a person. |
| mutable | The weather and the wind of the month in progress (`.npz.part`), written again on purpose. | No fingerprint. A weather part and a wind part with the same days, for the newest month. |
| temporary | A write in progress, or a write that stopped. | A person examines it. |
| retired | Written one time. No code writes or reads it now. | The SHA-256 of the manifest. A new file goes to a person. |
| ignored | `.DS_Store`, a file of the operating system. | No check. |

Checked on 2026-12-01 with `chispa raw-check --bucket`: the bucket has 5003 raw objects. Each has an MD5 and a CRC32C,
and each has the size and the MD5 of its local file. The standard library of Python has no CRC32C, thus the check
uses the MD5 only.

16. The store keeps the first row of a key: source, platform, observation time and position. The sequence is that of
    `chispa build`: the archive files of FIRMS, then of the NOAA gap fill, then of INPE, each family in path sequence,
    then the live logs of FIRMS, NOAA and INPE in path sequence, and the rows of a file in their sequence. An update
    reads the new rows of each live log that grew in the same sequence. A later row with the same key stays in its raw
    file, and `chispa store-check --raw` reports it when a value differs ("repeated key, differs"). Owner decision,
    2026-12-01: keep the first row; do not choose the highest value and do not make a new value. Limit: a key that two
    live logs give at two updates keeps the row of the first update. The check of 2026-12-01 found no such key (8.25).
17. A negative FRP is a measurement that is not available: the store must keep no value (NULL) for it. A zero is a
    value. The raw file keeps the original value, and the detection stays. Owner decision, 2026-12-01, for FIRMS and
    INPE. Not applied yet: the INPE parser keeps a negative value until the correction of `PLAN.md`, after the baseline
    scientific reproduction. The FIRMS parser stores no value for each negative FRP now.

### 8.8 IBGE biome border

Checked 2026-11-20 with a live request.

- Content: the border of the six biomes of Brazil at the scale 1:250 000, from the IBGE map service (layer `CREN:lm_bioma_250`).
- The Pantanal has the code 6 and an area of 150 961 km2. Our grid mask of the border has 150 761 km2.
- The file is GeoJSON in the datum SIRGAS 2000, which is less than one metre from WGS84.
- The terms of IBGE for a public copy are `UNVERIFIED`. The owner decided on 2026-11-20 to put the border file in the bucket with attribution.
- The citation in the bucket file is from memory. `UNVERIFIED`

### 8.9 Burn day products

Checked 2026-11-20 with live requests, and against the user guides and Giglio et al. 2018 and 2025.
We use MCD64A1: `fetch burnday` saves one file for each month on a grid of 0.004 degrees. We do not use VNP64A1.
`build` uses the burn days to group the scars into fires.

Access:

- The FIRMS products `BA_MODIS` and `BA_VIIRS` give no rows through the area CSV API. Do not use them.
- Earth Engine has `MODIS/061/MCD64A1` and `NASA/VIIRS/002/VNP64A1`: one image for each month, pixels of 463 m.
- Each has 12 images for 2023 and for 2024.
- Terms: open with no restriction (CC0). NASA asks for a citation. MCD64A1: https://doi.org/10.5067/MODIS/MCD64A1.061

Method, from the documents:

- The burn day comes only from the change in the surface reflectance. It does not come from a hotspot.
- The decision that a pixel burned does use hotspots: they give the training samples and the prior probability.
- Thus the burn day is "reasonably independent" of hotspots (the words of the authors), but the set of burned pixels is not.
- The uncertainty band is the number of days between the last clear view before the burn and the first clear view after it.
- Published check for 2023: 46 percent of MCD64A1 burn days are the day of a MODIS hotspot, and 72 percent are not more than 2 days from it.
- Global validation: approximately 72 percent omission and 34 to 40 percent commission. The products do not find most small burns.
- VNP64A1 uses only the Suomi NPP satellite, with pixels of 750 m. Suomi NPP data stopped on 2026-11-02.
- The MODIS orbits drift. The authors say the effect became larger in late 2024 and that they examine it. The size of the effect on MCD64A1 is not published.

Our comparison in the Pantanal biome, 2023, on a grid of 0.004 degrees:

| | MCD64A1 | VNP64A1 |
|---|---|---|
| MapBiomas burned area that has a burn day | 0.891 | 0.836 |
| Product burned area that MapBiomas also maps | 0.469 | 0.473 |
| Uncertainty in days, median and 90th percentile | 3 and 7 | 4 and 11 |

- With one or the other product, 0.913 of the MapBiomas burned area has a burn day.
- The two products agree on the burn day to 1 day for 48 percent of cells, to 3 days for 77 percent and to 7 days for 95 percent.
- MapBiomas gives the same month as the burn day for 37 percent of the area, one month later for 60 percent, two months later for 1.5 percent. It almost never gives an earlier month. The two products give the same numbers.
- Thus the month margin of the evaluation must be on one side: the detection is in the scar month or the month before.
- Checked 2026-11-26 with a live request: the images of MCD64A1 for February to September 2026 changed last 40 to 51
  days after the end of their month. The 13 images of January 2025 to January 2026 have a time of change from April
  to October 2026: the product changes its older months.

### 8.10 Live products

Checked 2026-11-21 at 20:13 UTC with live requests. The command `chispa poll` reads raw GOES-19, the three FIRMS products and the INPE files of 10 minutes.

- FIRMS has the near-real-time products `VIIRS_NOAA20_NRT`, `VIIRS_NOAA21_NRT`, `MODIS_NRT` and `GOES_NRT` to the present day.
- `VIIRS_SNPP_NRT` stops on 2026-11-02. Suomi NPP is not a live source.
- In `GOES_NRT`, the `satellite` field now has `G19`, `G19FRP`, `Met12` and `Met10`. GOES-19 replaced GOES-16.
- The near-real-time rows have the same fields as the archive rows, and no publication time.
- The newest row of each FIRMS product for the Pantanal box was 3 to 15 hours old. This says little: it depends on the passes and on the fires of that day.
- Raw GOES-19 files: bucket `noaa-goes19`, same prefix as GOES-16. The bucket `noaa-goes16` has no new files.
- For 12 of 12 scans in two hours, the raw GOES-19 file was in the bucket 10 minutes after the start of its scan. The bucket gives this time for each file.
- INPE has one CSV file for each 10 minutes in `focos/csv/10min/`. The file of 20:10 UTC was on the server at 20:10 UTC.
- An INPE file of 10 minutes has only the fields `lat`, `lon`, `satelite` and `data` (the observation time, UTC). It has no FRP. It is for all of South America.
- A file of 10 minutes with each row at 00:00 UTC has only the date in `data`: 86 of 86 rows of the kept file
  `focos_10min_20261127_0020.csv.gz`. A file with rows of other times writes `00:00:00`. The logs have 10 such rows
  (9 of 2026-11-21, 1 of 2026-11-24), and the parser reads each as 00:00 UTC. The cause at INPE is `UNVERIFIED`.
  Checked 2026-12-01 with the kept files (8.25). Owner decision, 2026-12-01: the reading as 00:00 UTC is accepted for
  this form, and no correction is necessary. The evidence is the kept file in `data/raw/live/inpe_files/` and in the
  copy of the record; `tests/test_store_sources.py` has a row of this form.
- In 40 files, the satellites were NOAA-21, NOAA-20, GOES-19, AQUA, TERRA and MSG-03. The server keeps approximately 4 days of files.
- The answer to a file request gives the publication time (`Last-Modified`). One sample: INPE published a NOAA-21 pass of 16:56 UTC at 20:20 UTC.
- Thus two sources give a publication time that we can measure: raw GOES and the INPE files of 10 minutes. FIRMS gives none: we must record when we first see a row.
- A raw GOES-19 file is approximately 2.1 MB. One day of scans is approximately 300 MB. The poller reads the files and does not keep them.
- In 21 scans from 17:00 to 20:20 UTC on 2026-11-21, the Pantanal box had no fire pixel of the four classes.
- In the scan of 20:20, the mask had the class "processed, no fire" for only 3 percent of the pixels near the box. 43 percent were cloud, and 51 percent had no background value. Thus "no detection" was not "no fire".

Checked 2026-11-24 from 20:15 to 21:00 UTC with live requests.

- The bucket `noaa-goes19` had 701 files with a scan start from 2026-11-20 00:00 to 2026-11-24 20:30 UTC: one file for each of 701 scan starts. 700 starts are the times at a multiple of 10 minutes, and one more scan started at 10:45 on 23 November. The file of a scan was in the bucket a median of 10.2 minutes after the scan start. The 90th percentile was 10.9 minutes, and the maximum was 12.1.
- For 2026-11-23, FIRMS `GOES_NRT` gave 28 rows with the satellite `G19` in the box. The poller read 28 fire pixels from the raw files. The 28 had the same time, the same position to 2 decimals and the same class (25 of class 30, 3 of class 10). Thus the raw files gave the rows of the FIRMS product for that day.
- A FIRMS request with a start date and 5 days gives the rows of past days for the three live products. A live request for 2 days does not give a row of the day before yesterday.
- At 20:15 UTC the oldest INPE file of 10 minutes on the server was that of 2026-11-21 00:00. A file of 10 minutes was 1 kB to 77 kB.
- The rules of the poller from 2026-11-24. A pass asks FIRMS for 5 days. It reads each GOES scan and each INPE file of the last 4 days that no pass read (`config.LIVE_LOOKBACK`). It keeps each INPE file in full in `live/inpe_files/`, with its publication time: the logs have only the rows in the Pantanal box. What a stop of the poller can lose is different for each source. GOES: a pass reads back to the newest scan that a pass read, and the bucket keeps each file. Thus a stop of each length gets its scans. The exception is a file that comes to the bucket out of sequence before a stop of more than 4 days. FIRMS: a live request has no start date, and it asks for the day of the request and the 4 days before it. Thus after a stop of 3 days or less, a request still asks for each day of the stop. We did not check that FIRMS then gives each row of those days. INPE: the oldest file was 3.8 days old, thus a stop of more than 3 days can lose files. The option `--since` of `chispa poll` changes the read-back of GOES and INPE, not the FIRMS request. A pass does not read back to before `config.LIVE_START`. The last row of a pass in the poll log says that the pass read each source: a pass with no such row stopped in the middle. The first pass with a last row started at 22:46 UTC on 2026-11-24. Each of the 10 passes from 22:06 to 22:45 UTC of that day, which wrote their rows one at a time with no last row, has its three FIRMS rows and ended. A pass reads FIRMS, then INPE, then GOES: INPE removes its files, and the bucket keeps each scan.
- The memory of one pass, as `/usr/bin/time -l venv/bin/chispa poll` gives it (maximum resident set size): 0.1 GB for a pass that read 3 scans, with the fixed window of the box. With a search of the window in the full grid it was 3.4 GB.

Checked 2026-12-01, read only, with the live logs, the poll logs and the git history: the acquisition defects of
2026-11-21 to 2026-11-24. The poller code changed each day in that period. The logs keep each defect: do not
correct the files. `chispa raw-check` reports each defect, and it reports a new defect of the same kind in the same way.

| Defect | Cause | Observations |
|---|---|---|
| A mask-log row and no mask | Passes from 2026-11-23 01:25 to 03:01 UTC wrote the mask log (commit `e61e8fd`) but no mask file. The mask file came with commit `2b7e7f6`: its first mask is the scan of 03:00. The read-back of 2026-11-24 21:20 UTC does not read a scan with an "ok" poll row. | 30 scans, 2026-11-22 22:00 to 2026-11-23 02:50 UTC: 12 in the file of 11-22, 18 in that of 11-23 |
| No mask and no mask-log row | The first passes, 2026-11-21 20:35 to 21:09 UTC, came before the mask log. Each poll row of these scans has 0 new rows. | 24 scans, 2026-11-21 17:00 to 20:50 UTC, with no fire pixel in the box |
| One scan 4 times in the mask log | The code of commit `8d2318b` read the array `seen` from a mask file with no such array, and the pass stopped after the log row. A pass then wrote its poll rows only at its end. Thus each next pass read the scan again. Commit `150c83c` corrected the read. | The scan of 2026-11-23 03:10, first views 03:56:07, 04:01:12, 04:06:16 and 05:00:37 UTC |
| One scan 2 times in the mask log and in the mask file | A pass stopped after its writes and before its poll rows. The cause of the stop is not known. A pass 21 seconds later read the scan again. The guard against a scan that is in the mask file came with commit `110af2c` (2026-11-24). | The scan of 2026-11-23 20:50, first views 21:10:56 and 21:11:17 UTC, two masks with the same bytes |
| Estimated publication times in a mask file | The array `published` came with commit `a7dbf7a` (2026-11-24 22:12 UTC). For the scans that a file had before it, the writer used the scan start plus 10 minutes. The files of 2026-11-20 to 11-23 have no such array: the GOES view uses the same estimate. | 132 scans of 2026-11-24, 00:00 to 21:50 UTC. The NOAA time is later: a check of 2026-12-01 found it in each of the 132 |
| INPE log rows with no kept file | Passes before the kept files (commit `cf47a07`, 2026-11-24). 2026-11-23 has no day list and no kept file. On 2026-11-24 the day list has no file from 17:10 to 21:10 UTC, but passes from 20:20 to 21:12 UTC wrote 251 rows. | 814 rows: 8 of 11-21, 22 of 11-22, 231 of 11-23, 553 of 11-24. The first count (583) missed the day with no list: correction of 2026-12-01 |
| A first view at the start of the pass | Before commit `a7dbf7a` (2026-11-24 22:12 UTC), `first_seen_at` and `seen` were the start of the pass, not the time of the read. A file that the provider published during a pass then has a first view before its publication. | Each live row and scan before that time. The first view is before the provider publication for 5 mask scans of 2026-11-23 (1 to 16 seconds; the first count said 2: correction of 2026-12-01, Phase 3), 1 GOES pixel row and 7 INPE rows of 2026-11-23 and 11-24 (2 to 5 seconds) |

- The store, the events, the inputs, the answers and the evaluation do not change. The store reads the fire-pixel
  logs, not the masks and not the mask log. The 30 scans give 14 detections from `live/goes/`. The 2 repeated scans
  have no fire pixel.
- No input, part, answer or evaluation module reads the live masks. The forecast score reads them only for its
  windows, from 2026-11-27.
- The GOES view of the event record (`fusion/view.py`) has no look for 25 of the 30 scans. The recorded masks of each
  hour give the other 5. A view of these times shows no look, not "no fire". A repeated scan counts one time.
- The masks are not recovered into the files of the poller: the files keep what the poller had at that time. The 54
  scans are cases for the check against the provider (section 8.24).
- The GOES view uses the publication time only if the first view is more than 15 minutes after it (`sources/arrival.py`).
  With the estimates, the availability of 444 scans of 2026-11-20 to 11-24 moves 5 to 124 seconds earlier than with the
  NOAA time: 144, 120, 132, 11 and 37 scans of each day. None of them is then before the NOAA publication.
- 16 store detections have an `available_at` before their publication: 1 GOES and 7 INPE detections from the start of
  the pass, and 8 GOES detections of 2026-11-28 and 11-29 by 1 second. Our times and the NOAA times have a resolution of
  1 second, thus a difference of 1 second is not a defect. None of the 16 sets the time of an alert, and no saved answer
  or forecast is in those minutes. No result table and no number in a document uses these times.
- Thus the defects change only the GOES view of the event record, in two different ways:
  - The scans with no mask: a replay of each later as-of time has no look at them. This does not stop after some
    seconds: the poller files keep the holes.
  - The estimated publication times and the first views at the start of a pass: a replay of an as-of time in those
    seconds (5 to 124) shows a scan too early.
- A correction of the times, not made: the view takes the publication time of a scan from the mask log, which has the
  NOAA time. No correction recovers a mask into the poller files.
- Each of the 1550 saved live masks to 2026-12-01 has the counts of its mask-log row.
- Checked 2026-12-01: `chispa fusion-check` (method 10.5) counts 15 live mask scans with a first view before the NOAA
  time. The record script `goes_early.py` (`~/CHISPA-verification/20261201-fusion/records/`, output
  `goes-early.txt`) lists them. 10 are scans of 2026-11-25 to 11-30, 1 second before: the resolution of the two
  times. The script also compares the first view of the mask file with that of the mask log. For the scan of
  2026-11-23 03:00 the file has 03:10:00 and the log 03:11:20. The cause of this difference is not known.
- Each of the 1827 rows in the box of the 1178 kept INPE files agrees with the log: the same text, the same number.
  INPE removed the files of the other 814 rows: a check of these rows against a source file is not possible.
- Open: a stop between the mask-log row and the poll row still repeats a log row.

### 8.11 Sentinel-2 images

Checked 2026-11-22 with live requests to Earth Engine.

- Asset: `COPERNICUS/S2_SR_HARMONIZED`. The same Google login as for the burn scars reads it.
- One point in the Pantanal had 12 images from 2024-07-15 to 2024-09-15: one image each 5 days.
- The bands B12, B8 and B4 show a new burn as a dark red area. The pixels are 10 m (B4, B8) and 20 m (B12).
- `CLOUDY_PIXEL_PERCENTAGE` is for the full image tile, not for a small box in it.
- A search must have a filter on the position first. A search with no such filter took approximately one minute.
- The band `SCL` gives a class for each pixel: cloud, cloud shadow, water and others. The burn check uses it to keep clear pixels.
- A band name in a request cannot have a point.
- One measure of the burn check for one box took approximately 2 seconds, and 6 seconds for a box of 50 km.
- The 152 pictures of the 2024 image check are 181 MB. They are in `data/images/`, not in the bucket.
- For the 90 events of the 2024 sample, 69 have a picture before and a picture after. 13 have no picture before, and 15 have no picture after.

Checked 2026-11-26 with live requests, outside the repository (`PLAN.md`, C6), with the asset `COPERNICUS/S2_HARMONIZED`.
The asset of this section gave the same result (133 m). `chispa flames` reads it (`docs/method.md` section 11.27):

- For 80 large groups of VIIRS pixels of an afternoon in 2023, 20 had an image of the same UTC day.
  The image time was 13:57 to 14:17 UTC: 3.1 to 3.6 hours before the VIIRS passes of the afternoon.
- Flames are bright in the band B12 (20 m). A simple rule gave 98 to 6010 hot pixels in each of the 20 images:
  B12 of 0.5 or more, and 2 times B8A or more. It is not a published rule.
- For each of the 20, the median distance from a hot pixel to the nearest VIIRS pixel of that afternoon was less than 500 m.
  The median of the 20 values was 131 m. Thus Sentinel-2 gives the position of the flames at a known time, one day in five.
- Checked 2026-11-23: the scene classes of the pixels of a box give its share with no cloud for each image, in one request
  of less than 1 second for 18 images. With a minimum share of 0.8, 80 of the same 90 events have the two pictures.
  For the 150 chips of the second look, the picture after came 5 days or less after the last detection for 64 chips,
  10 days or less for 113, and 30 days or less for 142. The 422 pictures are 471 MB.
- `UNVERIFIED`: the terms. We believe that Copernicus Sentinel data is free and open with an attribution. Do a check before we publish a picture.

### 8.12 GOES mask and polar-orbit pass times

Checked 2026-11-22 with live requests.

GOES mask:

- Each raw GOES fire file has the variable `Mask`: one class for each pixel. The file gives the name of each of its 45 classes (`flag_meanings`).
- `sources/goes.py` puts the classes in groups: fire (10, 11, 30, 31), possible fire (12 to 15, 32 to 35), no fire (100), cloud (200 to 245),
  no background (170), water (150 to 153), blocked (40, 50, 60) and not processed (all others).
- Checked 2026-11-23 in the GOES-19 file of the scan 2026-11-22 14:00 UTC (`flag_meanings`): 30 is `temporally_filtered_good_fire_pixel`,
  33 is `temporally_filtered_high_probability_fire_pixel`, 100 is `processed_no_fire_pixel`, 170 is `no_background_value_could_be_computed`,
  200 is `cloud_pixel_detected_by_11.19um_threshold_test` and 60 is `SZA_or_glint_angle_block_out_zone`.
- The Pantanal box is 356 rows by 285 columns of the GOES-16 grid.
- In the scan of 2024-08-15 15:00 UTC, 100 741 of the 101 460 pixels of this window had the class "no fire". 162 had a fire class, and 557 were water.
- `chispa fetch goes_mask` reads one scan of each hour and keeps only the mask of the window. One day of January 2024 is approximately 0.2 MB, and takes approximately 25 seconds.
- The file reader (HDF5) is not safe in threads. Only the downloads can run in threads.
- Checked 2026-11-26, outside the repository, in the saved masks of 4 days of 2023 (day 15 of August to November):
  the group "blocked" had 22 percent of the pixels of the window in the scans of 15 UTC, and 28 percent at 16 UTC.
  It had 0 percent, to the nearest percent, in each other hour. The VIIRS passes of the afternoon are near 17 UTC.

Polar-orbit pass times:

- The NASA Common Metadata Repository (CMR) gives each granule of a product for a box and a time range. No key is necessary.
  Request: `https://cmr.earthdata.nasa.gov/search/granules.json` with `short_name`, `bounding_box` and `temporal`.
- A granule has its start time, its end time, a day or night flag and the outline of its swath.
- The fire products are `VNP14IMG` (SNPP), `VJ114IMG` (NOAA-20), `VJ214IMG` (NOAA-21), `MOD14` (Terra) and `MYD14` (Aqua).
- For 2024-08-15 and the Pantanal box: 2, 4, 2, 3 and 3 granules. A VIIRS granule has 6 minutes. A MODIS granule has 5 minutes.
- The start times agree with our detections of that day. Example: SNPP granules start at 05:12 and 17:42, and our SNPP detections are at 05:13 to 05:15 and 17:43 to 17:45.
- For 2026-11-20 the three VIIRS products gave no granule. `MOD14` and `MYD14` gave granules, some of them two times.
- The near-real-time products `VJ114IMG_NRT` and `VJ214IMG_NRT` gave granules for 2026-11-21, changed 2 to 6 hours after the pass. `VNP14IMG_NRT` gave none: SNPP has no live data now (section 8.10).
- A granule says that the satellite passed. It does not say if cloud hid a place. The granule file has a mask for that. It needs an Earthdata login: not checked.
- `chispa fetch passes` saves the granule list of the three VIIRS products for one year: one request for each product. One year of one product has approximately 1400 granules.
- We do not read the MODIS granules, and we do not read the cloud of a pass.

### 8.13 NASA FEDS, a method for fire growth

Read 2026-11-22: Chen et al. 2022, "California wildfire spread derived using VIIRS satellite observations and an
object-based tracking system", Scientific Data. Open copy: Europe PMC, `PMC9151742`. We read parts of the text, not all of it.

- Input: VIIRS active fire pixels of 375 m with nominal or high confidence, at steps of 12 hours.
- At each step the pixels go into groups by distance. A group joins a fire if it is in the outline of that fire plus a buffer:
  5 km for a forest fire, 1 km for other fire types. If not, it starts a new fire. Fires that come near merge.
- The outline of a fire is an alpha shape of all its pixels. The authors compared alpha from 500 m to 10 km with mapped
  perimeters of California and chose 1 km. A large alpha gave too much area. A small alpha cut a large fire into parts.
- A fire stays active if it had a pixel in the last 5 days.
- The fire type comes from the main land cover in the outline. The authors also record a fuel moisture value,
  because prescribed fires had wetter fuel on average than wildfires.
- The active fire line comes from the outline and the new pixels of the step.
- Against the mapped perimeters, precision, recall, overlap and F1 for each fire were between 0.71 and 0.93.
- We use the ideas, not the code: the outline from all pixels with a set distance, and the new pixels as the active part.

### 8.14 Layers for the severity: land cover, protected land, people

Checked 2026-11-22 with live requests to Earth Engine. The same Google login as for the burn scars reads each layer.
`sources/earthengine.py` reads an image in tiles of 512 pixels: one request for the full grid went over the memory limit.
The layer grid has cells of 10 scar pixels (approximately 298 m): 1856 columns and 2598 rows.
The last column and the last row go past the scar grid, thus each scar pixel is in a cell.

Land cover, MapBiomas:

- Asset: `projects/mapbiomas-public/assets/brazil/lulc/collection10/mapbiomas_brazil_collection10_integration_v2`.
  One band for each year from 1985 to 2024: `classification_{year}`. Pixels of 30 m.
- We save the most frequent class of each layer cell. For 2023, that class is the class at the cell centre for 89 percent of the cells.
- 29 percent of the cells of the Pantanal box have no class: they are not in Brazil.
- The class names come from the legend file of MapBiomas for collection 11, read on 2026-11-22:
  `legend_code_mapbiomas_brazil_collection_11.csv` on brasil.mapbiomas.org. We did not find a legend file for collection 10.
  The classes in the box are 3 Forest Formation, 4 Savanna Formation, 6 Floodable Forest, 9 Forest Plantation, 11 Wetland,
  12 Grassland Formation, 15 Pasture, 20 Sugar cane, 21 Mosaic of Uses, 24 Urban Area, 25 Other non Vegetated Areas,
  29 Rocky Outcrop, 30 Mining, 31 Aquaculture, 33 River, Lake and Ocean, 39 Soybean, 40 Rice and 41 Other Temporary Crops.
- The folder also has `collection10_1` and `collection11`. Not examined.

Protected land and indigenous land, World Database on Protected Areas (WDPA):

- Asset: `WCMC/WDPA/current/polygons`. 166 areas touch the Pantanal box. The identifier field is `SITE_ID`, not `WDPAID`.
- The field `DESIG_ENG` gives the designation, and `DESIG_TYPE` says if it is national or international.
- The asset is the current list. It has no list for a past year.

People, Global Human Settlement Layer (GHSL):

- Asset: `JRC/GHSL/P2023A/GHS_POP/2020`: the number of people in each cell of 100 m, in an equal-area projection.
  The asset also has 2025 and 2030: those years are a projection, and we do not use them.
- A cell with no data has the value -200. We use 0 for it. Found 2026-11-23: the mean of cells with -200 gave cells with less than zero people.
- The Pantanal box has 3 507 496 people in this layer, with 0 for the cells with no data. Our grid has 3 473 304.
- A sum of the cells on our grid gave 6 499 476: wrong. Use the mean of the cells, then the area of our cell.

`UNVERIFIED`: the terms of the three layers. Do a check before we publish a copy of a layer.

### 8.15 MapTiler base map

Checked 2026-11-23 (UTC) with requests from this computer and the key of the owner. The dashboard reads the base map. No result uses it.

- The tile sets `satellite-v2`, `terrain-rgb-v2` and `v3`, and the style `outdoor`, answered with status 200.
- `satellite-v2` gives JPEG tiles for zoom 0 to 22. `v3` has the vector layers `water`, `waterway`, `transportation` and `place`, and others.
- The dashboard shows the town names of the `place` layer: OpenStreetMap data. Not checked against a second source.
- UNVERIFIED: the dates of the satellite mosaic for the Pantanal. Thus the page says that the image is not of the as-of time.
- UNVERIFIED: the terms of the free plan for a public page. The map has an attribution control for each tile set.
  From 2026-11-23 a style rule of the owner hides the corner of the map that holds this control: the attribution is not
  on the page. The page is only on the computer of the owner. Show the attribution again before a public page.

### 8.16 Time zone of the Pantanal

Checked 2026-11-23 with the IANA time zone database (Python `zoneinfo`, the copy of this computer).
The dashboard shows Pantanal time. No result uses it.

- The biome is in Mato Grosso do Sul (`America/Campo_Grande`) and Mato Grosso (`America/Cuiaba`).
- Each of the two zones had UTC-4 at each hour from 2020-01-01 to 2026-12-31 (UTC): 61 368 hours with one offset.
- From 2019-01-01, the only change of each zone was on 2019-02-17 at 03:00 UTC: from UTC-3 to UTC-4, the end of summer time.
- The page uses the copy of the database in the browser. A very old browser can have different rules. Not checked.

### 8.17 Sentinel-1 radar, and how frequently Sentinel-2 views a place

Checked 2026-11-23 with live requests to Earth Engine, at three points of the Pantanal box: centre, north and south.
The command `chispa candidates` reads Sentinel-1, as a candidate for the burned ground (`docs/method.md` section 11.16).

- Asset: `COPERNICUS/S1_GRD`. One orbit views the three points: descending, relative orbit 141, mode IW, bands VV and VH.
- Sentinel-1 gives one view each 12 days. 2023 and 2024 had 28 or 29 days with a scene at each point, all from Sentinel-1A.
  The largest time between two views was 24 days in 2023 and 2024, and 36 days in 2025 at two of the points.
- The south point also had Sentinel-1C in 2025. In 2026 each point had two satellites, and still one view each 12 days.
- Sentinel-2 at the centre point: one view each 5 days, and 74, 86 and 77 days with an image in 2024, 2025 and 2026
  (2026 to 16 November). The largest time between two views was 5 days in 2024 and 2026, and 10 days in 2025.
- Thus radar is not quicker than Sentinel-2 at these points. Its possible value is a view through cloud.
- Checked 2026-11-23 with `chispa candidates --year 2023`: 139 of the 624 boxes had no scene before their event or no scene
  after it. Two boxes near longitude -55.7 and -55.1 had no scene in all of 2023: the asset does not have all of the Pantanal box.
- For the 90 events of the 2024 image check, the first image with little cloud (section 8.11) came 5 days or less
  after the last detection for 30 events, 10 days or less for 57, and 30 days or less for 75. A check outside the repository.
- `UNVERIFIED`: the terms of Sentinel-1 data, the time from a scan to its file in Earth Engine, and how well the
  backscatter shows a burn on grass or on wetland.

### 8.18 Candidates for the burned ground

The command `chispa candidates` reads the Monitor do Fogo asset (`docs/method.md` section 11.16). No command reads the other sources.

Checked 2026-11-23 with live requests to Earth Engine:

- MapBiomas Monitor do Fogo: the asset `projects/mapbiomas-public/assets/brazil/fire/monitor/mapbiomas_fire_monthly_burned_v1`
  is a collection of 94 images, one for each month from January 2019 to October 2026. The band is `FireMonth`.
  The properties say collection 2 and source IPAM. The first image has pixels of 30 m. The asset changed last on 2026-11-09.
- Thus a map of the burned ground of a month exists some weeks after that month, also for 2026.
- Checked 2026-11-24 with a live request, for November 2023 in the Pantanal box: a burned pixel has the value 1, and each
  other pixel has no value. An image has the properties `year`, `month`, `collection`, `source` and `version`.
  Thus the map gives a mask of a month. It gives no day, no fire identifier, no area and no size class.
- A first look outside the repository, in the boxes of the 63 chips of 2024 with a clear answer of the person:
  the asset had 1 hectare or more for 22 of the 30 chips that the person called burned, and for 9 of the 33 others.
  For the 44 unmatched HIGH events it had 1 hectare or more for 13.

Checked 2026-11-26 with live requests, for the fires of a year with no annual map (`docs/method.md` section 11.25):

- The asset had the months from January to October 2026: the images `brazil-2026-1` to `brazil-2026-10`.
  It changed last on 2026-11-09. Each image of 2026 has the properties collection 2 and source IPAM.
- An image has the pixel size of the annual map, 0.00026949458523585647 degrees, in EPSG:4326.
- `chispa fetch monitor --year` reads, for each pixel, the first month of the year with a burn, on the grid of the scar
  tiles (`sources/monitor.py`). A year is 130 tiles of approximately 1 MB together, and the read needs approximately
  9 minutes. The folder name has the last month that the map had, for example `2026-10`: a folder never changes.
- The burn day product MCD64A1 had the months to September 2026 on that day. `chispa fetch burnday --year` now saves
  the months that the product has, and a year in progress has no burn day for its last months.

Checked 2026-11-26, for the day that a month comes and for the hotspot rule of the map:

- Earth Engine gives the time of the last change of each image. The 13 images of October 2025 to October 2026 each
  changed 9 to 15 days after the end of their month, and not after that. That time is not always the first day of
  an image: an image can have an older version that we do not have. The images of January 2019 to September
  2025 changed from 2025-10-06 to 2025-11-06: the first day of those months in the asset is not known.
  `chispa fetch monitor` saves the times of a year in the file `published.json` of its folder.
- The Monitor page gives one method document: "Método Monitor Fogo, Coleção 1", a copy of 2026-08-25. Its section
  2.2 gives monthly Sentinel-2 mosaics and a deep learning model. The map has only the ground in 5 km of an INPE
  hotspot of the month and of the month before, for each biome "exceto Pantanal". We found no document of collection 2.
- The asset does not agree with that exception. In the biome, 0 of 1 262 193 burned pixels of 2025 are farther than
  5.5 km from each detection in our store of those two months. For 2026 it is 86 of 1 396 391. In the annual map of
  2025, 164 633 of 1 434 261 burned pixels are that far (11.5 percent). In a month of 2025, 78 to 94 percent of the
  biome is that far. A check outside the repository, on blocks of 10 pixels, with the detections of INPE and of FIRMS.
- `UNVERIFIED`: the rule that made the asset of collection 2. The counts are a measure of distance with our
  detections. They are not the rule of the owner of the map. We use the map as dependent on hotspots: it is not
  the reference for the fires that no source detected. The ground of an alert is near a hotspot: the alert.

Read 2026-11-23 by a research agent, on the pages of each owner. `UNVERIFIED`: no second read confirmed these facts.

- OlmoEarth (Ai2): an encoder for Sentinel-2 L2A, Sentinel-1 and Landsat. It gives embeddings. The agent found no model,
  weights or benchmark for burned area. A use needs our labels and a head for two dates. The weights have the
  "OlmoEarth Artifact License": it prohibits military and extractive uses. The package `olmoearth-pretrain-minimal`
  has 5 dependencies, with torch. No speed on a laptop is published.
- Prithvi-EO-2.0 (NASA and IBM): weights for burn scars exist, with Apache-2.0. The input is one date of 6 HLS bands at 30 m.
  The training fires are in the United States, from MTBS: fires of approximately 200 hectares or more.
- Sentinel-1: Belenguer-Plomer et al. 2019 (DOI 10.1016/j.rse.2019.111345) give grassland as the worst class for
  backscatter change (Dice 0.28), with errors from soil moisture and floods.
- ALARMES (LASA-UFRJ): burned area from VIIRS each day, at 500 m. The data comes by request.

### 8.19 Textbelt, for a text to the owner

Checked 2026-11-24 on the page of the service, and with one text. `chispa watch` uses it (`service/watch.py`).

- One HTTPS POST to `https://textbelt.com/text` with the fields `phone`, `message` and `key` sends a text.
- The answer is JSON. It has `success`, and then `quotaRemaining` or `error`.
- The key `textbelt` gives 1 free text each day. A paid key has a quota of texts. The page does not give the prices. `UNVERIFIED`: the price of one text.
- One text of 141 characters to a number in the United States got the answer `success`, with a quota of 1698 after it. The answer says that the service took the text. It does not say that the telephone got it.
- The compliance page of the service, read 2026-11-25: the service adds "Reply STOP to unsubscribe" to the first text to a new number, and to no later text. It also adds the sender name to that first text if the text does not have it. The page gives no setting that removes these words. Not checked with a second text.
- The key and the telephone number are only in `.env`. The log of the texts (`live/texts/`) has the text and the result, and no number.

### 8.20 Candidate sources and public work for the growth risk

Read 2026-11-24 by research agents, on the pages of each owner. `UNVERIFIED`: no second read confirmed these facts.
No command reads these sources. Each fact stays `UNVERIFIED` until a check before the first use of its source (section 8.7).

Candidate inputs:

- Open-Meteo, archive API: ECMWF IFS at 9 km from 2017, and ERA5-Land at 0.1 degrees. Hourly wind speed, wind direction and
  gusts at 10 m, relative humidity, vapour pressure deficit, rain and soil moisture. It gives no fire index.
- Open-Meteo, Previous Runs API: the forecast as a model gave it 1 to 7 days before, for most models from January 2024.
  Only this is a weather input that existed at the time of an alert, for the hours after that time.
- MapBiomas Fogo, collection 5: the asset folder `projects/mapbiomas-public/assets/brazil/fire/collection5/` has
  `mapbiomas_fire_collection5_time_after_fire_v1` (years after the last fire) and `..._fire_frequency_v1`, 1985 to 2025.
- Surface water: MapBiomas has an annual asset (`.../brazil/water/collection5/mapbiomas_brazil_collection5_water_annual_v4`).
  `JRC/GSW1_4/MonthlyHistory` in Earth Engine ends in December 2021.
  Checked 2026-11-25 with live requests: the same folder has the collection `mapbiomas_brazil_collection5_water_monthly_v4`.
  It has 492 images of 30 m, one for each month from January 1985 to December 2025. A pixel of water has the number of
  the month, and each other pixel has no value. The asset changed last on 2026-05-29. Thus the map of a month is not
  there in that month: an alert cannot have it. The annual asset has the bands `classification_1985` to `classification_2025`.
- Paraguay River level at Ladário: section 8.22 has the checked facts.
- INPE fire risk: daily grids of 1 km from 2001, at `dataserver-coids.inpe.br/queimadas/queimadas/riscofogo_meteorologia/`.
  Its formula uses rain, humidity, temperature and the vegetation class. It does not use wind. The forecast grids have no archive.
- Formulas with public equations: the Canadian fire weather index (Van Wagner and Pickett 1985), the Monte Alegre formula
  with wind (Nunes, Soares and Batista 2006), and the Hot-Dry-Windy index (Srock et al. 2018, DOI 10.3390/atmos9070279).

Other burned-area and fire-event data:

- ALARMES (LASA-UFRJ): a burn date for each pixel of 375 m, 2012 to 2025, CC BY 4.0, at `zenodo.org/records/18414791`.
  It comes from VIIRS: it is not independent of our detections. This changes the line on ALARMES in section 8.18.
- Andela et al., VIIRS fire events of the Amazon box (10 N to 25 S, 85 W to 30 W), 2018 to 2025, DOI 10.5281/zenodo.20006623.
- The FEDS data that NASA makes each day for new fires covers North America only.

Public work, as a comparison:

- Coffield et al. 2019 (DOI 10.1071/WF19023): 1168 fires in Alaska, three size classes at ignition, 50.4 percent correct
  against 33 by chance. Its dryness input was the mean of the 5 days after the ignition. Wind was not better than chance.
- USGS large fire probability: the probability that a new fire becomes larger than 500 acres (202 hectares).
- Balch et al. 2024 (DOI 10.1126/science.adk5737): the largest growth of one day explains the final size (R2 0.97, log-log).
- Next-day fire masks: Huot et al. 2022 (arXiv 2112.02447) and Gerard et al. 2023 give a precision measure of 28.4 percent
  against 11.5 for persistence, and of 0.372 against 0.193. The fires are in the United States.
- Barros-Rosa et al. 2026 (DOI 10.1111/gcb.71089): for the monthly burned area of the Pantanal, the main inputs were the
  rain of the month before, a dryness index and the surface water.
- The search found no fuel model map of the Pantanal, and no model for the size of one fire in the Pantanal.

### 8.21 ERA5-Land weather

Checked 2026-11-25 with live requests to Earth Engine. `chispa fetch weather --year` reads it (`sources/weather.py`).
`docs/method.md` section 11.22 gives its use.

- Asset: `ECMWF/ERA5_LAND/HOURLY`. One image for each hour, 69 bands, cells of 0.1 degrees (11 132 m).
  On 2026-11-25 its newest image was 2026-11-19 20:00 UTC: a day is in the product approximately 6 days after it.
- We read the bands `u_component_of_wind_10m`, `v_component_of_wind_10m`, `temperature_2m`, `dewpoint_temperature_2m`
  and `total_precipitation_hourly`. The wind is in metres for each second, the temperatures in kelvin and the rain in metres.
- We save four measures of each UTC day: the largest wind speed in km/h, the largest vapour pressure deficit in kPa
  (from the temperature and the dew point, with the Tetens formula), the largest temperature and the sum of rain in mm.
- The grid of the Pantanal box has 51 columns and 71 rows, with a cell centre at each tenth of a degree.
  One day of the box is one request of less than 1 second. No cell of the box is without a value.
- A comparison at one cell (18.0 S, 57.0 W) for 1 to 4 September 2020. ERA5-Land: largest wind 14.93, 12.74, 13.99
  and 9.09 km/h, and largest vapour pressure deficit 3.78, 3.26, 3.49 and 5.17 kPa. Open-Meteo, with ERA5 at 0.25
  degrees: 16.9, 15.1, 16.4 and 8.4 km/h, and 3.06, 2.83, 3.3 and 4.92 kPa. The wind has the same sequence of the
  days in the two. The dryness of the air does not: day 1 is above day 3 in ERA5-Land, and below it in Open-Meteo.
  They are two models.
- The asset `ECMWF/ERA5_LAND/DAILY_AGGR` has the mean of each wind component of a day, not the largest wind speed.
- Checked 2026-11-26 with live requests: the two wind bands give the direction of the wind. `chispa fetch weather`
  also saves a file `wind/<year>/<month>.npz`: for each block of 6 hours (UTC), the mean of the wind to the east and
  to the north, and the mean speed, in km/h. One day is one request. 2018 to October 2026 are 432 MB.
- Checked 2026-11-28 at 01:15 UTC with live requests: the product had the last hour of 2026-11-21, and not that of
  2026-11-22. The growth risk of a live alert needs the day that is 7 days before its day (`docs/method.md` section
  11.35): it was there with no margin. One question for one day was a request of approximately 1 second, and the
  files of the 21 days of the month came in 23 seconds.
  At 18 cells for 2023, the direction of a block was in 45 degrees of the hourly wind of Open-Meteo (`era5`) for 25 446
  of 26 280 blocks, in a check outside the repository. The median difference was 4.0 degrees. The mean speed was
  7.46 km/h against 8.41 km/h.
- Checked 2026-11-26 with a live request: the newest image was 2026-11-20 23:00 UTC. `chispa fetch weather` also saves
  the complete days of a month in progress, in a file with a name that ends in `.part`. Each fetch makes that file
  again, and it does not go to the bucket. The 20 days of November 2026 needed 28 seconds.
- Checked 2026-11-28 at 18:55 UTC with live requests: the product had 8 of the 24 hours of 2026-11-22
  (00, 01, 03, 14, 18, 19, 21 and 23 UTC), and each hour of the days before. The year had 7808 images.
  Thus the last hour of a day does not show that the day is complete. A day is complete only with each of its 24 hours.
  With the earlier rule, the block of wind from 06:00 had no hour, and Earth Engine stopped the fetch with
  "Image.multiply: If one image has no bands, the other must also have no bands".
- `UNVERIFIED`: the terms of the product (Copernicus). Do a check before we publish a copy of the files.

### 8.22 ANA river level at Ladário

Checked 2026-11-25 with live requests. No command reads it now: the river level did not pass the test of an
input (`docs/method.md` section 11.22). Commit `8849579` is the last one with its reader (`sources/river.py`).

- Service: `telemetriaws1.ana.gov.br/ServiceANA.asmx/HidroSerieHistorica`, with no key. ANA is the water agency of Brazil.
  The station 66825000 is Ladário, on the Paraguay River. The type of data 1 is the river level.
- The answer is XML, with one or more rows for a month. A row has the fields `Cota01` to `Cota31`: the level of each
  day in centimetres. The field `NivelConsistencia` is 1 or 2. `UNVERIFIED`: 2 is data that ANA examined.
- A month can have a row with levels and rows with no level. September 2023 has one row with 30 levels, and three rows with none.
- On 2026-11-25 the history had a level for each day from 2018-01-01 to 2026-06-30: 3103 days.
  Thus the history ends approximately 5 months before today. A row of September 2023 has the insert date 2024-10-11.
- The method `DadosHidrometeorologicos` of the same service gives the telemetry: a level each 15 minutes.
  Its newest row was 2026-11-25 19:00, with 90 cm. No command reads it. We did not compare it with the history.
- A level can be less than zero: the zero of the gauge is not the bed of the river.
- The mean of September, from the field `Media`: 287 cm in 2019, 32 in 2020, -11 in 2021, 123 in 2022, 336 in 2023,
  -35 in 2024 and 242 in 2025.
- `UNVERIFIED`: the terms of the data, and the time zone of a day in the answer.

### 8.23 Assets for the measure of what fires reached: buildings and OpenStreetMap

Checked 2026-11-28 with live requests and with the pages of each source. `chispa fetch buildings` and
`chispa fetch osm` read them (`sources/buildings.py`, `sources/osm.py`). `docs/method.md` section 11.36 gives their use.
Neither is in the bucket.

Google Open Buildings:

- Asset: `GOOGLE/Research/open-buildings/v3/polygons` in Earth Engine. One polygon for each building that a model found in
  satellite images of 50 cm. The page says that it covers Africa, Latin America, the Caribbean, South Asia and Southeast Asia.
- The terms on the catalog page: CC-BY-4.0. Citation: W. Sirko et al. 2021, Continental-scale building detection from
  high resolution satellite imagery, arXiv:2107.12283. The page gives the model run as May 2023, and no date of the images.
- The property `confidence` is from 0.65 to 1.0. The page recommends no limit. We count each polygon in the asset.
- A request for the full collection did not end in 10 minutes, also for one small window. With the bounds of the window
  first, a window of 64 by 64 layer cells at Corumbá gave 81 391 polygons in 8 seconds, and 81 364 centres on our grid.
  A rural window in the Nhecolândia (-19.0, -56.5) gave 77 and 77, in 33 cells.
  Thus the download asks for each tile of the layer grid with its bounds first, and it counts the centre of each polygon.
- A tile of 512 by 512 cells with Cuiabá gave no answer in 10 minutes. Thus a tile has 64 by 64 cells (`config.py`).
- `UNVERIFIED`: the share of the polygons that are buildings, and the buildings that the model did not find, in the Pantanal.

OpenStreetMap, through the Overpass API:

- The data is under the Open Database License (ODbL), from `openstreetmap.org/copyright`: "If you alter or build upon our
  data, you may distribute the result only under the same license." The attribution must be to "OpenStreetMap"
  (`osmfoundation.org/wiki/Licence/Attribution_Guidelines`). Thus a published grid from these files must have the ODbL.
- The main public server: `https://overpass-api.de/api/interpreter`. Its policy asks for no more than about 10 000 queries
  and 1 GB in a day, a name for the client, one query at a time, and a pause of 30 seconds after an answer 429.
  The page of the terms of the operator (FOSSGIS) refused our request: `UNVERIFIED`.
- A query that is too long gets an answer with a part of the elements and the field `remark`. The module stops on such an answer.
- The counts in the Pantanal box on 2026-11-28, before the download: 14 848 ways of main roads (motorway to
  tertiary), 105 814 ways of other roads (unclassified, residential, track and service), 314 power lines,
  1580 place nodes, 492 lodges (a hotel, a guest house or a camp site), 378 airstrips, 5158 farmyards and
  161 906 ways with a building tag. The server answered 502 for two queries, and the same query worked after 30 seconds.
- We keep 7 kinds (`sources/osm.py`). Residential and service roads are streets of towns: the land cover and the buildings
  have the towns. The tag `locality` is a name with no people, for example of a bend of a river: it is not a place here.
- The files of 2026-11-28 have the data of the server at 08:02 to 08:07 UTC of that day (the field `timestamp_osm_base`):
  75 MB in 5 minutes. No answer had a `remark`. The map is the map of today: a road that was built after a fire counts for that fire.
- Checked 2026-11-28 at 20:32 UTC with a live request: a query with `[date:"2026-11-28T08:00:00Z"]` gives the map as it
  was at that time. For the airstrips it gave the 378 elements of our file, with the same ids, in 85 seconds.
  `chispa fetch osm` asks each kind for that time (`config.OSM_DATE`): a new fetch gets the same map for all kinds.
- The elements in the files, and the cells of the layer grid that they mark: main roads 17 079 ways and 79 319 cells,
  rural roads 30 789 and 285 376, power lines 314 and 22 183, places 1346 nodes and 1341 cells, farmyards 5158 and 4746,
  lodges 487 and 431, airstrips 378 and 377. A line marks each cell that it goes through, also at a corner. The first
  form put points along a line and marked 73 629, 269 229 and 20 396 cells: it missed corners (review of pull request 52).
- `UNVERIFIED`: how complete the map is in the Pantanal. A farm with no tag is not in the files.

### 8.24 The check against the providers

Runs of 2026-12-01, 03:27 to 05:43 UTC. The records are outside the repository: `~/CHISPA-verification/20261201-provider/`
(run 1) and `~/CHISPA-verification/20261201-provider-2/` (run 2: 2019, 2021, 2022, the final protocols and the candidate).
Each record keeps each output, also of a failed or wrong run, and a file of corrections.

- The selections came before each download: 2023, 2024, 2025, 2026 to the newest file and 2020 (run 1, seed 20261201);
  2019, 2021 and 2022 (run 2, the years of the owner). Each source has the years that `data/raw` has.
- The existing commands made the copies in folders outside the repository, under a guard of the operating system. A
  test showed that it stops a write into the repository from the process, a child, a grandchild and a forked child.
- The final comparisons ran under frozen protocols: the rules of the code, the expected files from the calendar and the
  catalogues of the providers, and the register. After each of the two independent reviews they ran again with the
  corrected code. The table gives the results of the second revalidation (`review-2/e-run1.json`, `d-run2.json`).
- A repeat acquisition shows that the provider gives the same data now and that the code repeats. It does not show
  that the code reads the data correctly: the direct comparisons below use readers with no CHISPA code.

The record and the command for each result. `R1` is `~/CHISPA-verification/20261201-provider/records`, `R2` is
`~/CHISPA-verification/20261201-provider-2/records`. Each script says its use in its first lines. The records exist on
the laptop only; they stay outside the repository and are not changed.

| Result | Command | Output |
|---|---|---|
| The repeat acquisition | `R2/review-2/run_d.sh NAME COPY PROTOCOL` with `review-2/protocol-run1-e.json` and `protocol-run2-d.json` | `review-2/e-run1.json`, `d-run2.json` |
| The selections and the expected files | `R1/selection.json`, `R2/selection.json`; `R2/expected_2.py` | `R2/final/expected-run1-v2.json`, `-run2-v2.json` |
| The direct comparisons | `R1/direct_selection.py`, then `direct_goes.py`, `direct_ee.py`, `direct_firms_inpe.py` | `R1/direct-*.json` |
| The live INPE files against the log | `R1/inpe_live_local.py RAW_DIR` | `R1/inpe_live_local.json` |
| The Open-Meteo repeats | `R2/openmeteo_repeat_3.py RAW_DIR COPY_DIR OUT` | `R2/openmeteo-repeat-3.json` |
| The times of section 8.10 | `R2/temporal.py`, `temporal_rows.py`, `temporal_alerts.py` | `R2/temporal*.json` |
| The check of the installed candidate | `R2/final2/verify_candidate.py` | `R2/final2/verify-candidate.json` |

- `run_d.sh` runs `chispa raw-check --copy` (`chispa verify --copy` in the commits of that day) with the code of the repository. On 2026-12-01 it made run 1 again after the
  move of the checks to `trust/`: each file had the same outcome and the same difference digest.
- The parts B and D of `R1/direct_firms_inpe.py` (raw rows against the store) are now `trust/independent/rows.py`, with
  no request to a provider and no CHISPA code. The original script stays in the record.
- The scripts that import CHISPA need the code of their time: `R2/final/protocol_2.py` the commit `db59afe`, and
  `R2/review-2/protocol_d*.py` the commit `08ec8b4`. The move to `trust/` changed the path of their import. The
  direct readers import no CHISPA code.

The repeat acquisition, `chispa raw-check --copy` (run 1: 63 seconds for 5711 copy files of 3.7 GB; run 2: 31 seconds for
3028 files of 0.7 GB):

| Source | Years | Outcome | Rows or values read |
|---|---|---|---|
| FIRMS archive and GOES | 2019 to 2026 | 3754 of 3755 files EXACT MATCH; 1 LOGICAL MATCH: the same 5433 rows in another sequence | |
| INPE files of a month or a year | 2019 to 2026 | 50 of 50 EXACT MATCH | |
| GOES gap files from NOAA | 2024 | 50 of 50 EXACT MATCH | |
| GOES masks of each hour from NOAA | 2019 to 2026 | 2887 day files and the grid EXACT MATCH. 4 newer days only in the copy | |
| MapBiomas scars | 2019 to 2025 | 910 of 910 EXACT MATCH | |
| MapBiomas burned share and land cover | 2019 to 2025; 2019 to 2024 | 7 of 7 and 6 of 6 EXACT MATCH | |
| MCD64A1 burn day | 2019 to 2026 | 93 of 93 EXACT MATCH | |
| Monitor do Fogo | folders 2025-12 and 2026-10 | 262 of 262 EXACT MATCH | |
| ERA5-Land weather and wind | 2019 to 2026 | 188 of 188 complete months EXACT MATCH. The parts of November are not compared | |
| WDPA, GHSL, buildings | the files | 4 of 4 EXACT MATCH | |
| IBGE border, CMR pass lists | the files | 10 LOGICAL MATCH: only the answer time differs | |
| OSM from Overpass | the 7 files | INCOMPLETE: six requests in two runs failed at Overpass ("out of memory" for `main_roads`) | |
| Live GOES files of the poller | 2026-11-20 to 11-30 | 26 match. 7 EXPLAINED LOCAL DIFFERENCE: each a defect of section 8.10, each compared pixel the same | |
| Live INPE files | 2026-11-21 to 12-01 | 451 LOGICAL MATCH (other gzip bytes). 743 INCOMPLETE: 727 that INPE no longer serves, 16 newer than the copy | |

- Values read: run 1 7.83 × 10⁹, run 2 4.37 × 10⁹ (`records_compared` of each output).
- Limit: a reader cannot make these numbers again without the retained copies and the frozen protocols, which are not
  published. With them, the command `review-2/run_d.sh NAME COPY PROTOCOL` makes each output again. `review-2/record.json`
  (SHA-256 `60f7154bc292e200092060e2b6b0e4bb6ab77ba60fc2e622e97b2f97972913ea`) has the SHA-256 of each protocol, output
  and script.
- The first revalidation (`revalidation/record.json`): the digest of a pixel difference got its places. One register
  entry got its new digest; the difference is the same.
- The second revalidation (`review-2/record.json`) used the same copies and a fixed snapshot of `data/raw` (2026-12-01
  06:09:53 UTC). The open day now comes from the lane log of each acquisition, not from a file time, thus new protocols
  (d) hold these records, with the same selections and expected files. The digest of a scan file now holds each
  occurrence of a scan and the content of each scan with no partner. Thus 3 register entries got new digests (version
  3, the same texts): the scans only on one side, the repeated scan and the pixel results are the same. The 2 INPE files
  that only the snapshot has are INCOMPLETE. No download.
- The repeat acquisition found no provider revision and no unexplained difference. One Open-Meteo answer stays
  unexplained (below). An explained local difference is not a pass: the exit code of each final run is 3.
- The expected files (run 1: 6829, run 2: 3037), from the calendar and the catalogues, not from the copies:
  - In neither folder: 425 INPE files of 10 minutes of 2026-11-20 to 11-24, which no pass kept (144, 20, 9, 144 and 108).
  - Fewer than 24 scans in a day in our file and in the copy: 6, 6, 17, 7 and 11 days of 2020, 2023 to 2026, and 6, 7 and 8
    days of 2019, 2021 and 2022. The listing of the NOAA bucket on 2026-12-01 had no scan for these hours.
  - Fewer scans than the copy: the live mask files of 2026-11-21, 11-22 and 11-23 (section 8.10).
  - Scans that cannot be read: the grid file `goes_mask/grid.npz`, which has no scans. The inventories gave it the scan
    count of a day file: an error of the inventory, kept in the frozen protocols (`review-2/corrections.json`).
- Each of the 50 INPE files changed at INPE (`Last-Modified`) before our download.

Open-Meteo (`openmeteo-repeat-2.json`, `openmeteo-repeat-3.json`): the same 87 requests again.

- 86 of 87 answers LOGICAL MATCH: 10 456 535 values of the settled days (7 days or more before the request) are the same.
  Only the time of the server (`generationtime_ms`) differs. 3 answers came at the third request (HTTP 429).
- 1 UNEXPLAINED DIFFERENCE: the request of 2026-11-30 10:09 UTC. 79 values of the hours from 2026-11-30 06:00 to 23:00
  UTC differ, which were the newest forecast hours or still in the future at the request. Each other value is the same.
- Limit: an answer for the newest hours is a forecast of that time. A later request gets later model data. No record of
  the provider confirms the rule of these changes, thus the difference stays unexplained. The 32 answers with no request
  file are not checked: no record says what they asked.

The direct comparisons, with seeded random selections (`direct-selection.json`, seeds `20261201-*`):

| Source | Comparison | Result |
|---|---|---|
| FIRMS archive | 100 rows of 2023 and 2024 against the store: position, time, FRP, platform, confidence | 69 of 69 rows of a used satellite agree. 31 rows are G16FRP and Met10, which the store does not use |
| FIRMS archive | the country request for 4 files | INCOMPLETE: FIRMS answered "Invalid API call" |
| FIRMS GOES | the GOES-19 rows of FIRMS on 3 days against our NOAA pixel log | 927 of 927 rows: the same scan, class and FRP; the position within 0.000108 degree |
| INPE | 100 rows in the box of 2023 against the store | 99 of 99 rows of a used satellite agree. 1 row is MSG-03, which the store does not use |
| INPE | the files of one day for 3 days | INCOMPLETE: INPE keeps the files of a day from 2026-10-31 only. The added day 2026-10-31: 6 of 6 rows agree |
| NOAA GOES | 9 scans with our own reader: the class meanings of the file, the formula of the GOES-R user guide | 3 gap scans: 28 of 28 fire pixels. 3 hourly and 3 live masks: 101 460 of 101 460 pixels each. 3 live log rows: the same counts |
| NOAA GOES | the 54 scans with no saved mask (section 8.10) | Each has one file. For each of the 30 with a log row, the file has the counts of the log. The 24 of 11-21 have no fire pixel |
| MapBiomas, Monitor | 170 cells with `reduceRegions`, not the reader of CHISPA; each cell is compared one time | scars 80 of 80 (40 cells in one tile for each year, 2023 and 2024), burned share 30 of 30, land cover 30 of 30, Monitor 30 of 30 |
| MCD64A1 | 60 cells of 2 months | 60 of 60. A first run used a wrong pixel size in our script: the record keeps it |
| ERA5-Land | the four day measures of 4 cells from their 24 hours (the Tetens formula of FAO-56) | each value within 2 × 10⁻⁶ |

- The record has the FIRMS field `version` of each row, and the change time of each Earth Engine asset. MapBiomas
  Fogo 5.1 changed on 2026-08-27 and the land cover on 2025-07-12, before our downloads.
- The investigation of the providers is closed (2026-12-01): no more acquisition for this phase. These limits stay,
  and none of them is verified:
  - OSM: incomplete. Overpass failed 6 bounded requests ("out of memory" for `main_roads`).
  - Live INPE files that INPE no longer serves: 727 of 2026-11-21 to 11-27, not compared.
  - Historical INPE acquisition gaps: 425 expected files of 10 minutes of 2026-11-20 to 11-24 in neither folder, and
    814 log rows with no kept file (section 8.10).
  - Short NOAA mask days: 68 days of 2019 to 2026 with fewer than 24 scans of each hour, in our files and in the copies.
  - Explained local GOES differences: 7 live files (section 8.10). Explained is not verified.
  - One unexplained Open-Meteo answer: the request of 2026-11-30 10:09 UTC.
  - 32 Open-Meteo answers with no recorded request: not checked.
  - The live FIRMS logs: not checked until the FIRMS archive has the days from 2026-11-20.
  - Two direct comparisons: incomplete (the FIRMS country request, the old INPE files of one day).
- Limits: the copies show the provider data of 2026-12-01. A provider change before our download cannot be found.
  The Earth Engine comparisons use Earth Engine on the two sides. Our GOES reader uses the same netCDF library.
- Volume: the copies keep 4.4 GB. NOAA files read: approximately 115 GB for run 1 and 62 GB for run 2, estimates from
  the number of scans and the mean size of the 63 NOAA files of the direct comparison.

### 8.25 The check of the store against a rebuild and the raw rows

Checked 2026-12-01 with `chispa store-check` ([contributing.md](contributing.md) section 14.6), read only, under the
write-denial sandbox. The record is `~/CHISPA-verification/20261201-sqlite/records/`: the policy files, written before
each first run (`comparison-policy.md`, `comparison-policy-2.md`), each output, the corrections (`corrections.json`)
and `phase2-report.md`.

- The copies: a backup of the store with the SQLite API at 14:53:25 UTC, and a clone of `data/raw` and `data/fires`,
  in 4 seconds with no change of the store or of `data/raw`. The backup has other bytes than the store, and the same
  SQLite `.sha3sum --schema` (`47c31074...`). Each of the 51 live logs has the size that the store read. One file that
  `build` reads changed after the build of 2026-11-25 06:26 UTC: a file restored with its manifest SHA-256.
- `chispa raw-check --known` on the raw copy: integrity and structure pass; the 4 known GOES reviews; no unexpected finding.
- The rebuild, with the code of `b6cde91`: `build --offline` in 402 s with 9.8 GiB of memory, and `fuse` for 2019 to
  2026 in 266 s (the longest, 2024: 124 s and 1.3 GiB).
- The store in use: SQLite `integrity_check` is "ok", the tables and indexes are those of `fusion/store.py`, no key
  is repeated, each link between the tables holds, each event agrees with its members, and no year is stale. 12
  detections have a fire power below zero (section 8.3).
- The comparison of the store in use with the rebuild, by natural key and full content:

| Table | Rows | Outcome |
|---|---|---|
| detections | 7 839 006 | LOGICAL MATCH: the same content; 5069 have another id |
| memberships, events, alerts, merges | 7 839 006, 143 184, 230 418, 17 572 | EXACT MATCH, with the same event ids |
| fires and the fire grids of 2019 to 2025 | 1 438 477 fires | EXACT MATCH, each pixel |
| stale_years, schema | 0 rows, 15 objects | EXACT MATCH |
| live_logs | 51 and 0 | UNEXPLAINED DIFFERENCE in the output, kept as it is. Owner decision: an explained operational difference |

- The cause of the `live_logs` difference: `build` records no log size. Limit: after a build, the next `update` reads
  each live log again. The store ignores each detection that it holds, and the marks of the years make their fusion
  again. A cut log is then not seen against an earlier size: `chispa raw-check` does that check of the raw files.
- The raw rows against the store, each row of each file, with the readers of `trust/independent/`:

| Family | Raw rows | Kept and agree | Repeated key | Not used, outside the box |
|---|---|---|---|---|
| FIRMS archive (3755 files) | 6 755 540 | 4 857 153, and 1 differs (section 8.1) | 4672: 4649 the same, 23 another FRP | 1 893 714 not used |
| FIRMS live (29) | 1072 | 1072 | 0 | 0 |
| INPE archive (50) | 37 532 947 | 2 825 960 | 504: 434 the same, 70 another FRP | 10 758 not used, 34 695 725 outside |
| INPE live (11) | 2649 | 2648 | 0 | 1 not used |
| NOAA gap fill (50), live (11) | 150 680, 1492 | each | 0 | 0 |

- Each of the 4 858 226 FIRMS, 2 828 608 INPE and 152 172 NOAA detections has a raw row. Each kept row has the
  time of availability of its rule: the estimate of an archive row, the publication rule of a live GOES or INPE row,
  and the estimate of a live FIRMS row after a stop, from the poll logs.
- The fires of 2019 to 2025, against the scar tiles, the burn days and the border: the numbers, the pixels, the
  area (each of the 1 438 477 areas exactly equal), the month and the first and last burn day of each fire agree.
  Of a seeded sample (seed 20261201) of 2000 fire pixels and 2000 burned pixels with no fire in each year, each is on
  the correct side of the border. Not checked: the groups of cells and the fire of a pixel with no burn day (method 11.3).
- The full run of the three areas: 451 s, 9.7 GiB of memory. Two runs gave the same report, byte for byte. The exit
  code is 4: the negative FRP rows and the 1 FIRMS FRP difference are failures until the owner decides a rule for a
  negative FRP.
- Limits: the rebuild uses the same code as the store, thus it shows reproducibility, not correctness. The readers use
  our reading of the provider documents. The FRP effect on the front inputs is not measured.
- The review of pull request 60 found 10 defects of the check, each corrected with a regression test. The check ran
  again on the same copy and rebuild (`review-60/revalidation.json`, 443 s): each outcome, count and finding is the
  same. Only the count of the schema objects (15 on each side) and the names of two fire checks changed, and the new
  check of the merges of a joined event finds 0 rows in the two stores (`review-60/revalidation-diff.txt`).

### 8.26 The program zerotrust, for the seal of the reference folder

zerotrust is a separate program of the owner (https://github.com/Amillanv/zerotrust). `trust/seal.py` starts
`zerotrust verify` and reads the verdict from the exit status. Checked on 2026-12-15 with the release
`0.1.0-alpha.1` on macOS, on a scratch copy of the reference folder with a throwaway key (the record:
`~/CHISPA-verification/20261214-verify/seal-smoke.txt`, and the session of that day):

- The command: `zerotrust verify --anchor <folder> --fingerprint <fingerprint> --seal-at-least <number>`, started
  in the folder that has `zerotrust.yaml`. With no `--key`, it starts no other program.
- Status 0, and a line `PASS seal <number> <fingerprint>`: each protected file agrees with the newest seal.
- Status 1, and one line `FAIL ...` for each difference: a file changed, is absent or is new, the key of the
  anchor has a different fingerprint, or the number of the newest seal is below the lowest number.
- Status 2, and a line `ERROR ...`: the anchor is not a folder, or the anchor is in the folder of the policy.
- CHISPA uses each other status as "no verdict". A later release of zerotrust needs this check again: until then
  its statuses are `UNVERIFIED`.
- Limits that the specification of zerotrust gives: it finds a change, it does not stop it, and it does not find a
  change that is taken back before it reads the file. CHISPA examines the seal before and after its checks,
  and it compares the two PASS lines: a different seal number or key after the checks is a failure.
- Checked on 2026-12-21, the same release, on a scratch copy with a throwaway key. A new folder `releases/2/`
  before a new seal gives `FAIL releases/2/...: new file` for each of its files. `zerotrust seal` then shows each
  difference from seal 1, and it makes seal 2. After that, `verify` gives `PASS seal 2`, also with
  `--seal-at-least 2`. A folder outside the reference folder changes no verdict.

### 8.27 The reference releases 1 and 2 of `chispa verify`

Release 1 is the folder `releases/1/` of the reference folder of the owner: 25 files. The owner sealed it on
2026-12-16 with seal 1 of zerotrust and the key `SHA256:WOujMk03GiAHHCgCfCGcuJZ9e8SM06MGl05BJAQ2UJo`. The record is
`~/CHISPA-verification/20261214-verify/`. It exists on the computer of the owner only.

- The data of the release is the copy of the store and the raw files of 2026-12-01 (`copy/` of the record). It is
  not the store of now: new live data changes the store each day.
- The reports come from one full run, `chispa verify --offline`, with the code of commit `e9ab3ca` (`run-3.json`).
  The command reads only a sealed reference. Thus this run used a copy of the reference with a throwaway seal.
- That run gave the exit code 4: 89 established findings found, 2 absent and 2 new (`findings` of `run-3.json`).
  The 2 new and the 2 absent are the findings T7 and F13, with changed words. An established failure stays a failure.
  It needed 5053 s of processor time and 10.7 GB of memory at most (`run-3.time`).
- `install_reports.py run-3.json RELEASE` put the 6 reports of the store, the fusion and the models into the
  release. `check_install.py run-3.json RELEASE` then gives 87 of 87 findings found, 0 absent and 0 new.
- `make_source.py COMMIT RELEASE` wrote `source.json`: the SHA-256 of the 195 source files of commit `d47c98e`.
  The commits after `e9ab3ca` change no check of a stage (`git diff --stat e9ab3ca d47c98e`).
- The check on the seal of the owner, 2026-12-16: `chispa verify --raw --quick --reference ~/CHISPA-reference
  --anchor ~/CHISPA-anchor` gave the seal PASS, 195 of 195 source files, 4 of 4 established findings and the exit code 3.
- The full run on the seal of the owner, 2026-12-21: `chispa verify --offline --subject COPY`, with the code of
  commit `36e7a9d` (`run-4.json`). The subject was `copy/` of the record. The profile `verify.sb` of
  `sandbox-exec` refused each write into it.
  The seal gave PASS before and after the checks. 14 of 14 data files were those of the release.
  The exit code was 4: 91 established findings found, 0 absent and 0 new. No check was in the status `did not run`.
  The 91 are the 87 of the 6 reports and the 4 of the raw files. An established failure stays a failure.
  It needed 4675 s of processor time and 13.7 GB of memory at most (`run-4.time`).
- Limit of that run: its report says that it is not authoritative. 6 verifier files of commit `36e7a9d` were not
  those of release 1: 5 were different and 1 was new. Release 2 names these files.

Release 2 is the folder `releases/2/`: the 25 files of release 1, with a new `source.json`. The owner made seal 2
with the same key on 2026-12-21 (2026-12-22 at 04:34 UTC). Seal 2 protects the 50 files of the two releases.

- `source.json` has the SHA-256 of the 196 source files of commit `7dc0517`, the merge of pull request 71. The
  other 24 files have the same bytes as those of release 1 (`diff -rq` of the two folders).
- Commit `7dc0517` has the same bytes of `src/` as commit `36e7a9d` of run 4 (`git diff --stat 36e7a9d 7dc0517
  -- src`). `check_install.py run-4.json RELEASE` gives 87 of 87 findings found, 0 absent and 0 new for release 2.
- Before the seal, the same sequence passed on a scratch copy of the reference with a throwaway key (2026-12-21).
- The check on the seal of the owner, 2026-12-22: `chispa verify --quick --reference ~/CHISPA-reference --anchor
  ~/CHISPA-anchor` gave `PASS seal 2`, 196 of 196 source files, 4 of 4 established findings and the exit code 3.
  The report has no line `NOT AUTHORITATIVE`. The loop of section 14.7 of `docs/contributing.md` reads release 2.
- The bucket copy, 2026-12-22: the owner copied the reference folder and the anchor to `reference/` of the bucket
  `chispa_raw`. `bucket.pull_reference`, which `chispa build` uses, then read 58 files back into a new folder:
  51 of the reference folder and 7 of the anchor. `diff -r` found no difference from the two folders of the owner.
  `zerotrust verify` gave `PASS seal 2` on the downloaded copy. `README.txt` of the bucket has an entry for
  `reference/`.
- The full run on release 2, 2026-12-22: the command of run 4, with the code of commit `7dc0517` (`run-5.json`).
  The seal gave `PASS seal 2` before and after the checks. 196 of 196 source files and 14 of 14 data files were
  those of the release. The report has no line `NOT AUTHORITATIVE`.
  The exit code was 4: 91 established findings found, 0 absent and 0 new. No check was in the status `did not run`.
  It needed 4424 s of processor time and 12.8 GB of memory at most (`run-5.time`).
- `compare_runs.py run-4.json run-5.json` finds 34 values that differ: 21 paths of the release, 10 values of
  the source lists, the release number and the 2 seal lines. No result of a check differs.
- Limits of runs 4 and 5: the subject is the data copy of 2026-12-01, not the store of now. The runs made no
  evidence of the models. They read the 30 evidence files of `work/` of the record, and the profile permits no
  write into that folder. `evidence_source.py` finds the bytes of each in the record of the model check
  (`20261201-models/repro/run-2/`).
