"""
Export all tables in a given Postgres schema to individual CSV files.

Usage:
    python3 export_to_csv.py

Reads DB connection info from .env (same variables the harvester scripts use):
    POSTGRES_HOST, POSTGRES_PORT, POSTGRES_DB, POSTGRES_USER, POSTGRES_PASSWORD

Config below lets you change the schema and output folder.
"""

import os
import csv
import psycopg2
from dotenv import load_dotenv

load_dotenv()

SCHEMA = os.environ.get("EXPORT_SCHEMA", "harvest")
OUTPUT_DIR = os.environ.get("EXPORT_DIR", "db_csv")

conn = psycopg2.connect(
    host=os.environ.get("POSTGRES_HOST"),
    port=os.environ.get("POSTGRES_PORT"),
    dbname=os.environ.get("POSTGRES_DB"),
    user=os.environ.get("POSTGRES_USER"),
    password=os.environ.get("POSTGRES_PASSWORD"),
)

os.makedirs(OUTPUT_DIR, exist_ok=True)

with conn.cursor() as cur:
    # get all tables in the schema (skip views to avoid duplicating data,
    # since vw_unique_harvest_items just mirrors harvest.items)
    cur.execute(
        """
        SELECT table_name
        FROM information_schema.tables
        WHERE table_schema = %s AND table_type = 'BASE TABLE'
        ORDER BY table_name
        """,
        (SCHEMA,),
    )
    tables = [row[0] for row in cur.fetchall()]

    if not tables:
        print(f"No tables found in schema '{SCHEMA}'")

    for table in tables:
        out_path = os.path.join(OUTPUT_DIR, f"{table}.csv")
        print(f"Exporting {SCHEMA}.{table} -> {out_path}")

        # use server-side COPY for speed and correct CSV/NULL/escaping handling
        with open(out_path, "w", newline="", encoding="utf-8") as f:
            cur.copy_expert(
                f'COPY "{SCHEMA}"."{table}" TO STDOUT WITH CSV HEADER', f
            )

conn.close()
print(f"Done. {len(tables)} table(s) exported to '{OUTPUT_DIR}/'")
