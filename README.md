# harvesters (fork)

A fork of [soilwise-he/harvesters](https://github.com/soilwise-he/harvesters), the metadata
harvesting layer of the SoilWise project. Each harvester pulls records from a different soil-data
source, normalises them to a common shape, and writes them into a shared Postgres database
(`harvest.items` and friends).

This fork keeps the upstream architecture intact and adds two things on top:

1. **Bug fixes** to several harvesters that failed or silently dropped data.
2. **An orchestration and export layer** — an ordered pipeline runner, and scripts to dump the
   collected data to CSV/JSON.

Upstream is the source of truth for how the individual harvesters work. This document focuses on
**what is different here** and how to run it.

---

## What this fork adds

### `run_pipeline.py` — ordered pipeline runner

Upstream has no orchestrator: every script is standalone and GitLab CI fires them independently off
a `PROJECT` variable. The data dependencies between them are real but unenforced, so running them in
the wrong order degrades **silently** — scripts report success and collect nothing.

`run_pipeline.py` encodes the correct order as seven stages and adds guards that turn those silent
failures loud:

| Stage | What runs | Depends on |
|-------|-----------|------------|
| 1 | All source harvesters (CSW, data.europa.eu, PrepSoil, Impact4Soil, ISRIC) | — |
| 2 | CORDIS project chain (ESDAC → metadata → outputs) | strictly sequential |
| 3 | Newsfeeds | stage 2 (needs project websites) |
| 4 | DOI completer, land-type backfill | stages 1–2 |
| 5 | Turtle conversion (ISO triplify, ISRIC parse) | stages 1–2 |
| 6 | External enrichment (other repos) | — |
| 7 | Publish to pycsw catalogue | stage 5 |

Guards:

- **Preconditions** — a stage refuses to start if a table it depends on is empty (e.g. stage 3 will
  not run if no project has a website).
- **Row-count watching** — jobs that add zero rows are flagged in the summary.
- **Publish shrink guard** — stage 7 refuses to rebuild the live catalogue if the number of
  publishable records has dropped more than 10% below what is currently live (almost always means
  stage 5 did not run). Override with `--force`.
- **Run lock** — overlapping runs exit with code `3`, so a scheduler cannot start a second run on
  top of a running one.

```bash
python run_pipeline.py --list          # show the plan, run nothing
python run_pipeline.py --dry-run       # print every command
python run_pipeline.py                 # run everything, in order
python run_pipeline.py --from 5        # re-convert and republish only
python run_pipeline.py --only 1 2      # collection stages only
```

Before the first run, fill in `CSW_CATALOGUES` at the top of the file with the URLs and filters from
the `CI/.<source>.yaml` files, or pass a JSON file via `--catalogues`.

Exit codes: `0` clean, `1` a job failed or a guard refused, `3` another run was already active.

### Export scripts

- **`export_to_csv.py`** — dumps every table in a schema to one CSV per table. Schema and output
  folder configurable via `EXPORT_SCHEMA` / `EXPORT_DIR`.
- **`export_to_json.py`** — same, as JSON (handles dates and decimals).
- **`impact4soil/metadata_csv.py`** — a CSV-output variant of the Impact4Soil harvester, writing to
  `csv_out/` instead of the database. Useful for inspecting what the harvester sees without a DB.

Sample output lives in `csv_out/` (`publications.csv`, `datasets.csv`, `charts.csv`).

### Utility

- **`dir.py`** — prints the project tree, skipping `.git`, `venv`, `__pycache__`, etc.

### New files at a glance

| File | Type | Purpose |
|------|------|---------|
| `run_pipeline.py` | Orchestration | Runs all harvesters in dependency order with preconditions, row-count checks, a publish shrink guard, and a run lock |
| `export_to_csv.py` | Export | Dumps every table in a schema to one CSV per table |
| `export_to_json.py` | Export | Same, as JSON (handles dates and decimals) |
| `impact4soil/metadata_csv.py` | Harvester variant | Impact4Soil harvester that writes to `csv_out/` instead of the database |
| `dir.py` | Utility | Prints the project tree, skipping `.git`, `venv`, `__pycache__` |
| `csv_out/*.csv` | Data | ~22k rows of exported sample output |

---

## Bug fixes vs upstream

Substantive code changes to the original harvesters.

| File | Change | Why it mattered |
|------|--------|-----------------|
| `utils/database.py` | Added `land_type` parameter to `insertRecord()`, threaded into the `harvest.items` insert | Lets harvesters store land-type at harvest time, not only via the separate backfill |
| `data.europa.eu/fetch.py` | Guards against `None` records before reading `adms_identifier` | Upstream crashed when a dataset returned empty |
| `data.europa.eu/fetch.py` | Handles the DOI identifier being a string *or* a dict | Upstream assumed dict and threw on string identifiers |
| `data.europa.eu/fetch.py` | Added `inserted / skipped / failed` counters and per-record progress logs | No visibility upstream into what actually stored |
| `doi-completer/doi-completer.py` | Exits cleanly if the candidate query returns `None` | Upstream crashed on the next loop instead of reporting |
| `cordis-projects/esdac-projects.py` | Rewrote Mission Soil parser to split each cell by `<br>` per project | Replaced a fragile previous-sibling walk that broke on markup changes |
| `cordis-projects/records-from-projects.py` | Added `dbconn.rollback()` in the error path | A failed insert no longer poisons the rest of the transaction |
| `prepsoil/fetch.py` | Added `field_land_type → land_type` mapping, passes `land_type` to insert | Captures land-type during harvest |
| `CSVW/import.py` | Fixed imports, `SCHEMA` namespace, `sys.exit(1)`, and the record loop | Upstream referenced undefined variables — crashed on first run |
| `mcf-from-csv/import.py` | Same class of fixes | Same — was non-runnable upstream |
| `.gitignore` | Reorganised; added `*.env`, `soilwise_backup*`, data folders | Prevents committing secrets and large backups |

---

## Housekeeping / notes

A few files in this fork are working artefacts rather than part of the pipeline, and should be
removed before this is used seriously:

| File | Reason |
|------|--------|
| `tempCodeRunnerFile.py` | One-line editor scratch file left by accident |
| `s123 psql -h localhost -U ahmad -d soilwise` | Captured psql output saved under a command-shaped filename (no secrets, but looks accidental) |
| `csv_out/*.csv` | ~22k rows in git — keep a small sample, gitignore the rest |

No `.env` file is committed — credentials are read from the environment, as upstream intended.

---

## Setup

```bash
# from the repo root
python -m venv .venv && source .venv/bin/activate
pip install -r csw/requirements.txt        # per-harvester requirements
pip install python-dotenv psycopg2-binary   # shared

# create a .env (never commit it)
cat > .env <<'EOF'
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
POSTGRES_DB=soilwise
POSTGRES_USER=your_user
POSTGRES_PASSWORD=your_password
EOF
```

The database schema (`harvest.*`, `public.records`, views) is defined in the separate SoilWise
`db-migrate` repository and must exist before harvesting.

## Running

```bash
# preview
python run_pipeline.py --list

# full run in dependency order
python run_pipeline.py

# export the results
python export_to_csv.py     # -> db_csv/
python export_to_json.py    # -> db_json/
```

Always take a dump of `public.records` before the first real publish (stage 7) — it truncates and
rebuilds the live catalogue.

---

## Relationship to upstream

This fork tracks [soilwise-he/harvesters](https://github.com/soilwise-he/harvesters). The harvester
logic, database layout, and CI structure are upstream's. Everything in the two sections above
(orchestration, exports, and the listed fixes) is the delta introduced in this fork.

For how each individual harvester fetches and normalises its source, see the upstream repository and
its per-folder scripts.