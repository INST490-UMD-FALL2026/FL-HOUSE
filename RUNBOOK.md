# Rebuilding FL-HOUSE

This page explains how the website's data was made, and how to make it again from the raw files. Each step says what it does, the commands, and what you should see. Some parts cannot be rerun; they are listed at the end and in the README's Limitations.

## How the pieces fit

1. **Download.** Public files from the Florida Department of Revenue, the Duval and Leon county property appraisers, the Florida Division of Corporations (Sunbiz) and the U.S. Census Bureau. The list, with links and download dates, is in [`project/data/raw/README.md`](project/data/raw/README.md).
2. **Database.** The property rolls, company registry and Census tables are loaded into PostgreSQL. This is where each property is classified (rental or not, who owns it) and each owner is matched to a company record.
3. **Snapshot.** The rows the website needs are saved from the database to one file.
4. **Privacy step.** That file becomes the website's main data file. Some property owners have asked their county to keep their records confidential, as Florida's public records law allows. Their properties still count in every total, but no company name or registry link tied to them is shown.
5. **Census margins of error.** The ranges shown next to each Census estimate are worked out.
6. **Map fix.** 24 Duval properties were recorded under a Census tract number that does not exist in the current tract map. They are placed in the tract their map location falls in.
7. **Website.** The data files are placed in `docs/` with the website, which GitHub Pages serves as plain files.

## What you need

We used Ubuntu 24.04 on an ARM64 (aarch64) computer. Other Linux systems should work.

- [uv](https://docs.astral.sh/uv/) (we used 0.12) and Python 3.12. `uv` installs the Python packages.
- PostgreSQL 16, for section 3 only.
- bubblewrap (`bwrap`), for section 5 only. It runs that step with no network access.
- About 6 GB of free disk space.

On Ubuntu: `sudo apt install postgresql-16 bubblewrap`.

## 1. Get the files

1. Clone this repository.
2. Get the `FL-HOUSE raw files` folder from Google Drive. It has the raw files that contain people's names or are too large for GitHub.
3. Copy that folder's `project` and `private-inputs` folders into the top folder of this repository. Its `project` folder merges with the one already here.
4. From the top folder, check that every file matches ours:

```
sha256sum -c project/data/raw/SHA256SUMS.txt
```

Every line should end in `OK`. Without the Drive files, `sha256sum -c --ignore-missing project/data/raw/SHA256SUMS.txt` checks only the files in this repository. The `.gitignore` keeps the Drive files out of git, so they cannot be committed by mistake.

## 2. Set up Python

```
cd project
uv sync --locked
uv run python scripts/unpack_site_data.py
```

The second command copies the finished data files from the website folder into `project/app/data/` and `project/api/data/`, where the later steps look for them. Run every command below from the `project` folder.

## 3. Build the database

```
sudo -u postgres createuser --createdb "$USER"
createdb flhouse
export FLHOUSE_DSN="dbname=flhouse"

uv run python -m db.build --apply-schema --snapshot 2026-11-10-dor-2026f --source dor-nal-duval --source dor-nal-leon
uv run python -m db.build_entities --build 2026-11-10-dor-2026f --snapshot 2026-11-10-sunbiz-quarterly --zip data/raw/sunbiz-2026-09-28/quarterly/cordata.zip
uv run python -m db.build_tier_c --build 2026-11-10-dor-2026f
uv run python -m db.build_acs --snapshot 2026-11-10-acs-2020-2024 --parcel-build 2026-11-10-dor-2026f
uv run python scripts/check_database.py
```

The first line gives your user a PostgreSQL account that can create databases; skip it if you already have one. `FLHOUSE_DSN` tells the scripts which database to use. If your PostgreSQL needs a user or host, add them, for example `dbname=flhouse user=me host=localhost`.

The four build commands:
1. load the two county property rolls and classify every property;
2. match owner names to Sunbiz company records;
3. sort the remaining owners by name patterns (for example, a name ending in LLC is a business);
4. add the Census tables and rent-burden figures.

They took about three minutes on our computer. The last command compares your tables with ours. All 8 should match, from 515,892 properties to 298 Census tracts.

Then build the tract map file and mark this build as the current one:

```
uv run --with pyshp==3.1.8 --with shapely==2.2.0 python scripts/build_geo.py
uv run python -m db.release migrate
uv run python -m db.release prepare --build 2026-11-10-dor-2026f
uv run python -m db.release activate --build 2026-11-10-dor-2026f
```

`build_geo.py` turns the Census tract map into `data/build/tracts.geo.json`. The release commands check the build (every property classified, every tract counted) and record it as active. Every check should pass.

## 4. The snapshot (use ours)

Skip this step and use our snapshot, `analysis/investigation-atlas/snapshot.jsonl.gz`, which came in the Drive folder. It holds the database rows the website needs and was made on November 11, 2026, with `uv run python analysis/investigation-atlas/build.py capture`.

## 5. Privacy step and Census margins of error

```
uv run python scripts/rebuild_candidate.py --destination ../out-privacy --baseline ../private-inputs/investigation.before.json --expected-payload analysis/rebuild/reference/investigation-c.json
```

`investigation.before.json`, from the Drive folder's `private-inputs`, is the main data file before the privacy step. It can contain company names the website hides, so it is kept out of the repository. `investigation-c.json` is our published main data file before the map fix. This command runs both steps with no network access and writes everything to a new folder, `../out-privacy`. Your copy of `project` is not changed. It then compares the results with the published files, and prints a summary that should show `"data_identical": true` for both.

The main data file comes out identical to the published one, byte for byte. The margin-of-error file records the time it was made, so that one line differs; everything else in it matches. To list every difference yourself:

```
uv run python scripts/compare_data.py ../out-privacy/project/app/data/uncertainty.json app/data/uncertainty.json
```

## 6. Map fix

```
uv run python analysis/investigation-geography/build.py --input analysis/rebuild/reference/investigation-c.json --destination ../out-geography
uv run python scripts/compare_data.py ../out-geography/investigation.json app/data/investigation.json
```

This moves the 24 Duval properties recorded under tract 12031010600, which is not in the current tract map, to tract 12031010602, where their map locations fall. It only accepts our published step 5 file as input, so it reads our copy. Step 5 already showed that the rebuilt file has the same data. The comparison should report 0 differences in the data.

## 7. Parcel lookup

```
uv run python analysis/parcel-lookup/build.py --destination "$(cd .. && pwd)/out-lookup"
cmp ../out-lookup/lookup.sqlite api/data/parcel_lookup/lookup.sqlite
cmp ../out-lookup/manifest.json api/data/parcel_lookup/manifest.json
```

This builds the database behind the website's parcel lookup from the raw files and the published main data file, leaving out parcels on the protected-records lists. The output folder is written as a full path because the builder only accepts a folder outside `project`. Both `cmp` commands should print nothing, which means the files are identical.

## 8. The website

The website's first answers are saved in `docs/workspace/runtime/precomputed/` so it opens quickly. To check them against the site's own code, or to rebuild them:

```
uv run python scripts/check_site_cache.py
uv run python scripts/check_site_cache.py --write
```

The check should report 22 saved answers and 0 problems.

To change the website itself, see "Change the website" in the [README](README.md).

## Downloading new copies

The download tools are in `project/scripts/fetch/`, one per publisher. Each one lists its files with `--list` and explains its options with `--help`. The state property rolls and the Census tract map can also be downloaded with `uv run python -m pipeline.acquire.cli --source dor-nal-duval --source dor-nal-leon --source tiger-tracts`.

New downloads are usually newer versions of the files. The database steps use the newest download in each source's folder, so a new download changes the numbers, and `scripts/check_database.py` will show the differences. The privacy step and the map fix only accept our exact files.

## What cannot be rerun

A few of the website's features use data files that were made once during the semester: owner profiles and the company network, close-name matches, purchase histories, the tract population summary, the parcel search, the example map of one Leon tract, and the tract and county summary. The last step that turned their results into the website's files was not created and saved as a script. The finished files are included, and the website uses them as they are.

The code behind most of these features is in `project/analysis/`, one folder per feature, so you can see how each one was made and start from it to build new versions, for example from newer downloads. A rebuilt file won't match the published one exactly, so compare the two before replacing it.
