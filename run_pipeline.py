#!/usr/bin/env python3
"""
run_pipeline.py - ordered runner for the soilwise-he/harvesters repo.

The repo has no orchestrator: each script is standalone and GitLab CI fires
them independently off a PROJECT variable. The data dependencies between them
are real but unenforced, and getting the order wrong degrades silently rather
than failing. This runner encodes the correct order and adds guards.

Place this file in the repo root (next to csw/, utils/, cordis-projects/).

    python run_pipeline.py --list                 # show the plan, run nothing
    python run_pipeline.py --dry-run              # print every command
    python run_pipeline.py                        # run everything, in order
    python run_pipeline.py --only 4 5             # run stages 4 and 5
    python run_pipeline.py --from 5               # run stage 5 onward
    python run_pipeline.py --skip-job PREPSOIL    # drop one job

Requires: psycopg2 (already a repo dependency). Without database credentials
the runner still works but the guards are skipped - pass --no-db-checks to
silence the warning.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import logging
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

try:
    import psycopg2
except ImportError:  # guards degrade to no-ops
    psycopg2 = None


# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------

REPO_ROOT = Path(os.environ.get("HARVESTERS_ROOT", Path(__file__).resolve().parent))
PYTHON = os.environ.get("PIPELINE_PYTHON", sys.executable)

# One CSW catalogue per entry. csw/metadata.py is generic: only the env vars
# differ between INSPIRE, EEA, FAO and the rest.
#
# The real URLs and filters live in the CI/.<source>.yaml files - copy them in
# here, or supply a JSON file with the same shape via --catalogues.
# Entries with an empty url are skipped with a warning rather than run blindly.
CSW_CATALOGUES: dict[str, dict[str, str]] = {
    "INSPIRE":  {"url": "", "filter": ""},
    "EEA":      {"url": "", "filter": ""},
    "FAO":      {"url": "", "filter": ""},
    "BONARES":  {"url": "", "filter": ""},
    "IT-ER":    {"url": "", "filter": ""},
    "EJPSOIL":  {"url": "", "filter": ""},
    "ISLANDR":  {"url": "", "filter": ""},
}

# Counting publishable records: the exact predicate record-to-pycsw uses to
# decide what reaches the catalogue. Anything failing this is silently dropped.
SQL_PUBLISHABLE = """
    SELECT count(*) FROM harvest.items
    WHERE coalesce(identifier, '') <> ''
      AND (lower(resulttype) = 'iso19139:2007' OR coalesce(turtle, '') <> '')
"""

# DOI-completer progress = matches inserted + errors stamped. Counting only
# the OPENAIRE rows misses the "all misses this pass" case, which stops the
# drain loop early while candidates remain. This counts both outcomes, so the
# loop only stops when a full pass produces neither.
SQL_DOI_PROGRESS = """
    SELECT (SELECT count(*) FROM harvest.items WHERE source = 'OPENAIRE')
         + (SELECT count(*) FROM harvest.items WHERE coalesce(error, '') <> '')
"""

log = logging.getLogger("pipeline")


# --------------------------------------------------------------------------
# Model
# --------------------------------------------------------------------------

@dataclass
class Job:
    """One script invocation."""
    name: str
    script: str
    env: dict[str, str] = field(default_factory=dict)
    timeout: int = 3 * 3600
    note: str = ""
    # Table or view whose row count is sampled before and after. A job that
    # adds nothing is reported - most of this repo's failure modes are silent.
    watch: str | None = None
    # Some scripts process a capped batch per run (doi-completer takes 500).
    # Repeat while rows keep appearing, up to this many passes.
    max_passes: int = 1
    # Wall-clock budget for the WHOLE drain loop (all passes combined), in
    # seconds. Checked between passes: once exceeded, no new pass starts. 0 or
    # None means no limit. Distinct from `timeout`, which caps ONE pass.
    max_seconds: int | None = None
    # For batch jobs whose progress is not just "rows added to watch". The
    # doi-completer both inserts matches AND stamps errors, so a pass that is
    # all misses adds no rows but is still progress. When set, this scalar
    # query measures progress instead of counting `watch`; the drain loop
    # stops when it stops climbing. Overrides `watch` for the stop decision.
    progress_sql: str | None = None

    @property
    def path(self) -> Path:
        return REPO_ROOT / self.script


@dataclass
class Stage:
    number: int
    name: str
    jobs: list[Job]
    # Jobs within a stage may run concurrently only when they touch disjoint
    # data. The CORDIS chain must stay sequential.
    parallel: bool = False
    # (description, sql) pairs. The stage refuses to start unless each returns
    # a non-zero count. This is what turns a silent no-op into a loud failure.
    requires: list[tuple[str, str]] = field(default_factory=list)
    note: str = ""


# --------------------------------------------------------------------------
# Pipeline definition - this is the part that encodes the ordering
# --------------------------------------------------------------------------

def build_pipeline(catalogues: dict[str, dict[str, str]]) -> list[Stage]:
    csw_jobs = [
        Job(
            name=f"CSW-{label}",
            script="csw/metadata.py",
            env={
                "HARVEST_URL": cfg.get("url", ""),
                "HARVEST_LABEL": label,
                "HARVEST_FILTER": cfg.get("filter", ""),
            },
            watch="harvest.items",
            note="generic OGC CSW harvester",
        )
        for label, cfg in catalogues.items()
    ]

    return [
        Stage(
            number=1,
            name="Collect from sources",
            parallel=True,
            note="No interdependencies. Each writes to harvest.items only.",
            jobs=csw_jobs + [
                Job("DATA.EUROPA.EU", "data.europa.eu/fetch.py", watch="harvest.items"),
                Job("PREPSOIL", "prepsoil/fetch.py", watch="harvest.items"),
                Job("IMPACT4SOIL", "impact4soil/metadata.py", watch="harvest.items"),
                Job("ISRIC-LIB", "isric-library/fetch.py", watch="harvest.items"),
            ],
        ),

        Stage(
            number=2,
            name="Build the project list",
            parallel=False,
            note=(
                "Strictly sequential. Steps 2 and 3 SELECT from harvest.projects; "
                "run them first and they loop over an empty set and exit clean."
            ),
            jobs=[
                Job("ESDAC-PROJECTS", "cordis-projects/esdac-projects.py",
                    watch="harvest.projects",
                    note="scrapes the project tables - must be first"),
                # Note: CI/.cordis-projects.yaml invokes 'projects-metadata.py'
                # (plural) but the file on disk is singular. That typo aborts
                # the CI job. The correct name is used here.
                Job("CORDIS-METADATA", "cordis-projects/project-metadata.py",
                    watch="harvest.items"),
                Job("CORDIS-OUTPUTS", "cordis-projects/records-from-projects.py",
                    watch="harvest.items"),
            ],
        ),

        Stage(
            number=3,
            name="Discover project news",
            requires=[("projects with a website",
                       "SELECT count(*) FROM harvest.projects WHERE website IS NOT NULL")],
            jobs=[
                Job("NEWSFEEDS", "newsfeeds/feeder.py", watch="harvest.feeds",
                    note="RSS autodiscovery from each project homepage"),
            ],
        ),

        Stage(
            number=4,
            name="Enrich what you have",
            parallel=True,
            note="Both work off rows already in harvest.items.",
            requires=[("harvested records", "SELECT count(*) FROM harvest.items")],
            jobs=[
                Job("DOI-COMPLETER", "doi-completer/doi-completer.py",
                    watch="harvest.items",
                    max_passes=20,
                    progress_sql=SQL_DOI_PROGRESS,
                    note="capped at 500 DOIs per run - repeats until drained"),
                Job("LAND-TYPE", "impact4soil/add_land_type.py",
                    note="backfills land_type on Impact4Soil rows"),
            ],
        ),

        Stage(
            number=5,
            name="Convert to turtle",
            parallel=True,
            note=(
                "Must precede publishing. record-to-pycsw only accepts ISO XML "
                "or rows that already have turtle - everything else is dropped."
            ),
            jobs=[
                Job("ISO-TRIPLIFY", "iso-triplify/triplify.py",
                    note="ISO 19139 -> DCAT-AP via the SEMICeu stylesheet"),
                Job("ISRIC-PARSE", "isric-library/parse.py",
                    note="citation JSON -> turtle"),
                # mcf-triplify/triplify.py is deliberately excluded: it feeds
                # the wrong variable to the graph parser and would write empty
                # turtle over good rows.
            ],
        ),

        Stage(
            number=6,
            name="External enrichment",
            note=(
                "Not in this repo. md-harmonization, md-augmentation and the "
                "keyword classifier fill harvest.translations, "
                "harvest.augmentation and public.keywords_temp - all three are "
                "joined in by the publish step. Running publish before them "
                "succeeds but leaves the soil classification columns empty."
            ),
            jobs=[],
        ),

        Stage(
            number=7,
            name="Publish the catalogue",
            note="Truncates and rebuilds public.records. Always last.",
            requires=[("publishable records", SQL_PUBLISHABLE)],
            jobs=[
                Job("RECORD-TO-PYCSW", "record-to-pycsw/metadata.py",
                    timeout=6 * 3600),
            ],
        ),
    ]


# --------------------------------------------------------------------------
# Database helpers
# --------------------------------------------------------------------------

class Db:
    """Thin read-only helper. Silently inert when unconfigured."""

    def __init__(self, enabled: bool = True):
        self.conn = None
        if not enabled or psycopg2 is None:
            return
        if not os.getenv("POSTGRES_DB"):
            return
        try:
            self.conn = psycopg2.connect(
                host=os.getenv("POSTGRES_HOST", "localhost"),
                port=os.getenv("POSTGRES_PORT", 5432),
                dbname=os.getenv("POSTGRES_DB"),
                user=os.getenv("POSTGRES_USER"),
                password=os.getenv("POSTGRES_PASSWORD"),
            )
            self.conn.autocommit = True
        except Exception as err:
            log.warning("No database connection, guards disabled: %s", err)

    @property
    def live(self) -> bool:
        return self.conn is not None

    def scalar(self, sql: str) -> int | None:
        if not self.live:
            return None
        try:
            with self.conn.cursor() as cur:
                cur.execute(sql)
                row = cur.fetchone()
                return int(row[0]) if row else 0
        except Exception as err:
            log.warning("Guard query failed: %s", err)
            return None

    def count(self, table: str) -> int | None:
        return self.scalar(f"SELECT count(*) FROM {table}")

    def close(self):
        if self.conn:
            self.conn.close()


def check_publish_safety(db: Db, force: bool) -> bool:
    """
    The publish step truncates the live catalogue before refilling it. If the
    turtle conversion has not run, the new catalogue is far smaller than the
    old one and yesterday's records are gone. Refuse a large shrink.
    """
    if not db.live:
        return True
    incoming = db.scalar(SQL_PUBLISHABLE)
    current = db.count("public.records")
    if incoming is None or current is None:
        return True
    log.info("Publish check: %s publishable vs %s currently live", incoming, current)
    if current > 0 and incoming < current * 0.9:
        pct = 100 * (1 - incoming / current)
        msg = (f"publishable records are {pct:.0f}% below the live catalogue "
               f"({incoming} vs {current}) - stage 5 probably has not run")
        if force:
            log.warning("OVERRIDE: %s", msg)
            return True
        log.error("Refusing to publish: %s. Re-run with --force to override.", msg)
        return False
    return True


# --------------------------------------------------------------------------
# Execution
# --------------------------------------------------------------------------

@dataclass
class Result:
    job: str
    ok: bool
    seconds: float
    delta: int | None = None
    detail: str = ""


def run_job(job: Job, db: Db, dry_run: bool) -> Result:
    if not job.path.exists():
        return Result(job.name, False, 0.0, detail=f"script not found: {job.script}")

    missing = [k for k, v in job.env.items() if k == "HARVEST_URL" and not v]
    if missing:
        return Result(job.name, True, 0.0,
                      detail="skipped: no URL configured (fill in CSW_CATALOGUES)")

    env = os.environ.copy()
    env.update({k: v for k, v in job.env.items() if v is not None})
    cmd = [PYTHON, job.script]

    if dry_run:
        shown = " ".join(f"{k}={v!r}" for k, v in job.env.items() if v)
        log.info("[dry-run] %s  (cwd=%s) %s", " ".join(cmd), REPO_ROOT, shown)
        return Result(job.name, True, 0.0, detail="dry-run")

    started = time.time()
    before = db.count(job.watch) if job.watch else None
    # Separate signal for the drain decision: progress may not equal rows added.
    prog_before = db.scalar(job.progress_sql) if job.progress_sql else None
    total_delta = 0
    last_watch = before
    passes = 0

    while passes < job.max_passes:
        # Wall-clock budget for the whole loop: stop before starting a new pass.
        if job.max_seconds and (time.time() - started) >= job.max_seconds:
            log.info("  time budget reached (%ss) after %s pass(es) - stopping",
                     job.max_seconds, passes)
            break
        passes += 1
        if job.max_passes > 1:
            log.info("  pass %s/%s", passes, job.max_passes)
        try:
            proc = subprocess.run(cmd, cwd=REPO_ROOT, env=env,
                                  timeout=job.timeout, check=False)
        except subprocess.TimeoutExpired:
            return Result(job.name, False, time.time() - started,
                          detail=f"timed out after {job.timeout}s")
        if proc.returncode != 0:
            return Result(job.name, False, time.time() - started,
                          detail=f"exit code {proc.returncode}")

        # Track rows added to `watch` for reporting, regardless of stop metric.
        after = db.count(job.watch) if job.watch else None
        if after is not None and before is not None:
            total_delta = after - before

        # Decide whether to loop again.
        if job.max_passes <= 1:
            break
        if job.progress_sql and prog_before is not None:
            prog_after = db.scalar(job.progress_sql)
            if prog_after is None:
                break
            made = prog_after - prog_before
            log.info("  progress this pass: %+d (matched + errored)", made)
            prog_before = prog_after
            if made <= 0:
                log.info("  drained - no progress this pass")
                break
        elif after is not None and last_watch is not None:
            gained = after - last_watch     # rows added by THIS pass only
            last_watch = after
            if gained <= 0:
                break
        else:
            break

    elapsed = time.time() - started
    delta = total_delta if job.watch and before is not None else None
    detail = ""
    if delta == 0:
        detail = f"WARNING: added no rows to {job.watch}"
    return Result(job.name, True, elapsed, delta, detail)


def run_stage(stage: Stage, db: Db, args) -> list[Result]:
    log.info("")
    log.info("=" * 72)
    log.info("STAGE %s - %s", stage.number, stage.name)
    if stage.note:
        log.info("%s", stage.note)
    log.info("=" * 72)

    for label, sql in stage.requires:
        n = db.scalar(sql)
        if n is None:
            continue
        if n == 0:
            log.error("Precondition failed: no %s. Earlier stage did not run.", label)
            if not args.force:
                raise SystemExit(f"stage {stage.number} aborted")
            log.warning("OVERRIDE: continuing despite empty %s", label)
        else:
            log.info("Precondition ok: %s %s", n, label)

    jobs = [j for j in stage.jobs if j.name not in args.skip_job]
    if not jobs:
        log.info("(nothing to run)")
        return []

    if stage.number == 7 and not check_publish_safety(db, args.force):
        raise SystemExit("publish aborted")

    results: list[Result] = []
    if stage.parallel and len(jobs) > 1 and args.workers > 1:
        log.info("Running %s jobs, up to %s at a time", len(jobs), args.workers)
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = {pool.submit(run_job, j, db, args.dry_run): j for j in jobs}
            for fut in as_completed(futures):
                results.append(report(fut.result()))
    else:
        for job in jobs:
            log.info("-> %s (%s)", job.name, job.script)
            res = report(run_job(job, db, args.dry_run))
            results.append(res)
            if not res.ok and not args.continue_on_error:
                raise SystemExit(f"{job.name} failed - stopping")

    if stage.parallel:
        failed = [r for r in results if not r.ok]
        if failed and not args.continue_on_error:
            raise SystemExit(f"{len(failed)} job(s) failed in stage {stage.number}")
    return results


def report(res: Result) -> Result:
    mark = "ok  " if res.ok else "FAIL"
    parts = [f"[{mark}] {res.job}", f"{res.seconds:.1f}s"]
    if res.delta is not None:
        parts.append(f"{res.delta:+d} rows")
    if res.detail:
        parts.append(res.detail)
    line = "  ".join(parts)
    (log.info if res.ok and "WARNING" not in res.detail else log.warning)(line)
    return res


# --------------------------------------------------------------------------
# Run lock
# --------------------------------------------------------------------------

EXIT_ALREADY_RUNNING = 3


class RunLock:
    """
    Prevents overlapping runs. Under a scheduler this matters: a weekly full
    collection can still be going when the nightly job fires, and two copies
    of the publish step racing on public.records is not something to find out
    about afterwards. Exits with a distinct code so alerting can tell an
    overlap apart from a real failure.
    """

    def __init__(self, path: Path | None):
        self.path = path
        self.handle = None

    def __enter__(self):
        if self.path is None:
            return self
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = open(self.path, "w")
        try:
            fcntl.flock(self.handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            log.error("Another run holds %s - exiting without doing anything.", self.path)
            self.handle.close()
            raise SystemExit(EXIT_ALREADY_RUNNING)
        self.handle.write(f"{os.getpid()}\n")
        self.handle.flush()
        return self

    def __exit__(self, *exc):
        if self.handle:
            fcntl.flock(self.handle, fcntl.LOCK_UN)
            self.handle.close()
            try:
                self.path.unlink()
            except OSError:
                pass
        return False


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def print_plan(pipeline: list[Stage]) -> None:
    for stage in pipeline:
        mode = "parallel" if stage.parallel else "sequential"
        print(f"\nStage {stage.number}: {stage.name}  ({mode})")
        if stage.note:
            for line in _wrap(stage.note, 70):
                print(f"    {line}")
        for req, _ in stage.requires:
            print(f"    requires: {req}")
        for job in stage.jobs:
            suffix = f"  # {job.note}" if job.note else ""
            print(f"    - {job.name:<18} {job.script}{suffix}")
        if not stage.jobs:
            print("    - (manual / other repos)")
    print()


def _wrap(text: str, width: int) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > width:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(cur)
    return lines


def main() -> int:
    p = argparse.ArgumentParser(
        description="Run the harvesters repo in dependency order.")
    p.add_argument("--list", action="store_true", help="print the plan and exit")
    p.add_argument("--dry-run", action="store_true", help="print commands, run nothing")
    p.add_argument("--only", type=int, nargs="+", metavar="N", help="run only these stages")
    p.add_argument("--from", dest="from_stage", type=int, metavar="N",
                   help="start at this stage")
    p.add_argument("--skip-job", nargs="+", default=[], metavar="NAME",
                   help="job names to skip")
    p.add_argument("--workers", type=int, default=4,
                   help="max concurrent jobs in parallel stages (default 4)")
    p.add_argument("--continue-on-error", action="store_true",
                   help="keep going after a job fails")
    p.add_argument("--force", action="store_true",
                   help="override precondition and shrink guards")
    p.add_argument("--no-db-checks", action="store_true",
                   help="skip all database guards")
    p.add_argument("--catalogues", type=Path,
                   help="JSON file of CSW catalogues, overrides the built-in list")
    p.add_argument("--lock", type=Path, default=Path("/var/lock/harvesters.lock"),
                   help="lock file preventing overlapping runs")
    p.add_argument("--no-lock", action="store_true",
                   help="allow concurrent runs (not advised under a scheduler)")
    p.add_argument("--doi-passes", type=int, metavar="N",
                   help="override the DOI-completer pass cap (default 20)")
    p.add_argument("--doi-minutes", type=int, metavar="M",
                   help="stop the DOI-completer drain after about M minutes")
    args = p.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s",
                        datefmt="%H:%M:%S")

    catalogues = CSW_CATALOGUES
    if args.catalogues:
        catalogues = json.loads(args.catalogues.read_text())

    pipeline = build_pipeline(catalogues)

    # Apply DOI drain overrides from the command line, if given.
    if args.doi_passes or args.doi_minutes:
        for stage in pipeline:
            for job in stage.jobs:
                if job.name == "DOI-COMPLETER":
                    if args.doi_passes:
                        job.max_passes = args.doi_passes
                    if args.doi_minutes:
                        job.max_seconds = args.doi_minutes * 60

    if args.list:
        print_plan(pipeline)
        return 0

    if args.only:
        pipeline = [s for s in pipeline if s.number in args.only]
    elif args.from_stage:
        pipeline = [s for s in pipeline if s.number >= args.from_stage]

    db = Db(enabled=not args.no_db_checks)
    if not db.live and not args.no_db_checks:
        log.warning("Database guards are OFF - a mis-ordered run will not be caught.")

    started = time.time()
    all_results: list[Result] = []
    lock_path = None if (args.no_lock or args.dry_run) else args.lock
    try:
        with RunLock(lock_path):
            for stage in pipeline:
                all_results.extend(run_stage(stage, db, args))
    finally:
        db.close()

    log.info("")
    log.info("=" * 72)
    failed = [r for r in all_results if not r.ok]
    empty = [r for r in all_results if r.ok and r.delta == 0]
    log.info("Finished %s job(s) in %.1f min", len(all_results), (time.time() - started) / 60)
    if empty:
        log.warning("Added no rows: %s", ", ".join(r.job for r in empty))
    if failed:
        log.error("Failed: %s", ", ".join(r.job for r in failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())