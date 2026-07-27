"""
Backfill metadata.records.land_type by matching stored records against
Impact4Soil's per-land publication lists, fetched online.

A publication can appear under several land types, so land_type is stored as a
comma-joined list (e.g. "cropland,grassland"). Records under no land stay NULL.
"""

import os
import sys
import requests
import psycopg2
from collections import defaultdict
from dotenv import load_dotenv

sys.path.append('utils')
from utils import to_schema_org, pid_type   # reuse so identifiers match the DB exactly

load_dotenv()

label = "IMPACT4SOIL"                        # confirm against the printed source list
land_use_types = ['cropland', 'forest-land', 'grassland', 'wetlands']
headers = {'Accept': 'application/json', "User-Agent": "Soilwise Harvest v0.1"}
DRY_RUN = False                              # True = roll back instead of commit, to preview

dcmapping = {
    'short_description': 'description',
    'title': 'name',
    'publication_date': 'datePublished',
    'authors': 'creator',
    'year': 'datePublished',
    'created': 'dateCreated',
}


def normalise(r):
    """Reproduce the harvester's identifier + url logic so lookups match the DB."""
    r = to_schema_org(r, dcmapping)
    id = r.get('@id', '') or ''
    if 'doi.org' in id:
        id = id.split('doi.org/').pop()
        if ',' in id:
            id = id.split(',')[0]
    return id.rstrip('.,').lower(), (r.get('url') or '')


# ---- 1. build online lookups: identifier/uri -> set(land types) ----
id_lookup = defaultdict(set)
uri_lookup = defaultdict(set)
base = "https://www.impact4soil.com/scientific-evidence/publicationstojson"

for lut in land_use_types:
    page, count = 1, 20
    print(f'Fetching {lut} ...')
    while count > 0 and page * 20 < 20000:
        try:
            records = requests.get(f"{base}?land={lut}&page={page}", headers=headers).json()
        except requests.exceptions.RequestException as e:
            print(f'  error page {page}: {e}')
            break
        count = len(records)
        for r in records:
            r.pop('_id', None)
            id, uri = normalise(r)
            if id:
                id_lookup[id].add(lut)
            if uri:
                uri_lookup[uri].add(lut)
        page += 1

print(f'{len(id_lookup)} distinct identifiers, {len(uri_lookup)} distinct uris')

# ---- 2. connect + inspect sources + ensure column ----
conn = psycopg2.connect(
    host=os.getenv('POSTGRES_HOST', 'localhost'),
    port=os.getenv('POSTGRES_PORT', 5432),
    dbname=os.getenv('POSTGRES_DB'),
    user=os.getenv('POSTGRES_USER'),
    password=os.getenv('POSTGRES_PASSWORD'),
)
conn.autocommit = False
cur = conn.cursor()

cur.execute("SELECT source, count(*) FROM metadata.records GROUP BY source ORDER BY 2 DESC;")
print('Sources in table:', cur.fetchall())

cur.execute("ALTER TABLE metadata.records ADD COLUMN IF NOT EXISTS land_type text;")

# ---- 3. update matched rows: identifier pass, then uri pass ----
updated = 0
for id, lands in id_lookup.items():
    cur.execute(
        "UPDATE harvest.items SET land_type = %s WHERE lower(identifier) = %s;",
        (",".join(sorted(lands)), id),
    )
    updated += cur.rowcount

for uri, lands in uri_lookup.items():
    cur.execute(
        "UPDATE harvest.items SET land_type = %s WHERE uri = %s AND land_type IS NULL;",
        (",".join(sorted(lands)), uri),
    )
    updated += cur.rowcount

cur.execute("SELECT count(*) FROM harvest.items WHERE land_type IS NOT NULL;")
print(f'Rows updated this run: {updated}. Total tagged: {cur.fetchone()[0]}.')

if DRY_RUN:
    conn.rollback()
    print('DRY_RUN: rolled back, nothing written.')
else:
    conn.commit()
    print('Committed.')

cur.close()
conn.close()