"""
Export all tables in a given Postgres schema to individual JSON files.

Usage:
    python3 export_to_json.py

Reads DB connection info from .env (same variables the harvester scripts use):
    POSTGRES_HOST, POSTGRES_PORT, POSTGRES_DB, POSTGRES_USER, POSTGRES_PASSWORD

Config below lets you change the schema and output folder.
"""

import os
import json
import decimal
import datetime
import psycopg2
from dotenv import load_dotenv

load_dotenv()

SCHEMA = os.environ.get("EXPORT_SCHEMA", "harvest")
OUTPUT_DIR = os.environ.get("EXPORT_DIR", "db_json")


def json_default(o):
    # handles datetime/date/Decimal/etc. that json.dumps can't serialize natively
    if isinstance(o, (datetime.datetime, datetime.date)):
        return o.isoformat()
    if isinstance(o, decimal.Decimal):
        return float(o)
    return str(o)


conn = psycopg2.connect(
    host=os.environ.get("POSTGRES_HOST"),
    port=os.environ.get("POSTGRES_PORT"),
    dbname=os.environ.get("POSTGRES_DB"),
    user=os.environ.get("POSTGRES_USER"),
    password=os.environ.get("POSTGRES_PASSWORD"),
)

os.makedirs(OUTPUT_DIR, exist_ok=True)

with conn.cursor() as cur:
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
        out_path = os.path.join(OUTPUT_DIR, f"{table}.json")
        print(f"Exporting {SCHEMA}.{table} -> {out_path}")

        cur.execute(f'SELECT * FROM "{SCHEMA}"."{table}"')
        colnames = [desc[0] for desc in cur.description]
        rows = [dict(zip(colnames, row)) for row in cur.fetchall()]

        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(rows, f, default=json_default, ensure_ascii=False, indent=2)

conn.close()
print(f"Done. {len(tables)} table(s) exported to '{OUTPUT_DIR}/'")
