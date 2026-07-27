import requests
import csv
import sys, hashlib, os, json
from dotenv import load_dotenv

sys.path.append('utils')
from utils import doi_from_url, pid_type, to_schema_org   # your existing helpers

load_dotenv()

label = "IMPACT4SOIL"

dcmapping = {
    'short_description': 'description',
    'title': 'name',
    'publication_date': 'datePublished',
    'authors': 'creator',
    'year': 'datePublished',
    'created': 'dateCreated',
}

# slugs from the site's Land Use Type filter. Confirm 'forest-land' spelling from a probe.
land_use_types = ['cropland', 'forest-land', 'grassland', 'wetlands']

OUTDIR = 'csv_out'
os.makedirs(OUTDIR, exist_ok=True)
headers = {'Accept': 'application/json', "User-Agent": "Soilwise Harvest v0.1"}


def soil_type_of(raw):
    """Pull soil type from a raw record, trying likely key names. Blank if absent."""
    for k in ('soil_type', 'soilType', 'soiltype', 'soil'):
        if raw.get(k):
            return raw[k]
    return ''


# ---------------- publications (filtered by land use type) ----------------
pub_cols = ['identifier', 'identifiertype', 'uri', 'title', 'itemtype',
            'landUseType', 'soilType', 'datePublished', 'type', 'hashcode', 'resultobject']

with open(f'{OUTDIR}/publications.csv', 'w', newline='', encoding='utf-8') as f:
    w = csv.DictWriter(f, fieldnames=pub_cols)
    w.writeheader()
    base = "https://www.impact4soil.com/scientific-evidence/publicationstojson"

    for lut in land_use_types:
        page, count, mx = 1, 20, 20000
        print(f'Publications: {lut}')
        while count > 0 and (page * 20) < mx:
            try:
                resp = requests.get(f"{base}?land={lut}&page={page}", headers=headers)
                records = resp.json()
            except requests.exceptions.RequestException as e:
                print(f'  error page {page}: {e}')
                break
            count = len(records)
            for r in records:
                r.pop('_id', None)
                soil = soil_type_of(r)                 # read before mapping, in case it gets dropped
                r = to_schema_org(r, dcmapping)
                id = r['@id']
                if 'doi.org' in id:
                    id = id.split('doi.org/').pop()
                    if ',' in id:
                        id = id.split(',')[0]
                id = id.rstrip('.,')
                r['@type'] = 'ScholarlyArticle'
                if not r.get('url', '').startswith('http'):
                    continue
                obj = json.dumps(r)
                w.writerow({
                    'identifier': id,
                    'identifiertype': pid_type(id),
                    'uri': r.get('url'),
                    'title': r.get('title', r.get('name', '')),
                    'itemtype': r.get('type', 'document'),
                    'landUseType': lut,
                    'soilType': soil,
                    'datePublished': r.get('datePublished', ''),
                    'type': r.get('@type'),
                    'hashcode': hashlib.md5(obj.encode('utf-8')).hexdigest(),
                    'resultobject': obj,
                })
            page += 1


# ---------------- datasets (no land filter available) ----------------
ds_cols = ['identifier', 'identifiertype', 'uri', 'title', 'itemtype',
           'landUseType', 'soilType', 'hashcode', 'resultobject']

with open(f'{OUTDIR}/datasets.csv', 'w', newline='', encoding='utf-8') as f:
    w = csv.DictWriter(f, fieldnames=ds_cols)
    w.writeheader()
    url = "https://www.impact4soil.com/datasets-api/datasets"
    page, size, mx, count = 1, 50, 50, 10
    print('Datasets')
    while count > 0 and ((page - 1) * size < mx):      # fixed precedence bug from the original
        try:
            resp = requests.get(f"{url}?page={page}&size={size}", headers=headers)
            body = resp.json()
            records = body.get('data') or []
            mx = body.get('meta', {}).get('total_records', mx)
        except requests.exceptions.RequestException as e:
            print(f'  error page {page}: {e}')
            break
        count = len(records)
        for r in records:
            soil = soil_type_of(r)
            r = to_schema_org(r, dcmapping)
            id = r['@id']
            r['@type'] = 'Dataset'
            obj = json.dumps(r)
            w.writerow({
                'identifier': id,
                'identifiertype': pid_type(id),
                'uri': r.get('url'),
                'title': r.get('title', r.get('name', '')),
                'itemtype': 'dataset',
                'landUseType': '',
                'soilType': soil,
                'hashcode': hashlib.md5(obj.encode('utf-8')).hexdigest(),
                'resultobject': obj,
            })
        page += 1


# ---------------- evidence charts (SOC change %, aggregate) ----------------
chart_cols = ['identifier', 'landUseType', 'dimension', 'intervention', 'parentType',
              'title', 'metric', 'value', 'low', 'high', 'publicationCount',
              'uri', 'hashcode', 'resultobject']

def walk(interventions, parent=None):
    for iv in interventions:
        yield parent, iv
        if iv.get('subTypes'):
            yield from walk(iv['subTypes'], parent=iv.get('slug'))

with open(f'{OUTDIR}/charts.csv', 'w', newline='', encoding='utf-8') as f:
    w = csv.DictWriter(f, fieldnames=chart_cols)
    w.writeheader()
    base = "https://www.impact4soil.com/scientific-evidence/mocks/data/charts"
    dimensions = ['management', 'land-use', 'climate-change']
    print('Charts')
    for lut in land_use_types:
        for dim in dimensions:
            url = f"{base}/{lut}/{dim}/index.json"
            try:
                resp = requests.get(url, headers=headers)
                if resp.status_code != 200:
                    continue
                chart = resp.json()
            except requests.exceptions.RequestException as e:
                print(f'  error {url}: {e}')
                continue
            dim_slug = chart.get('slug', dim)
            metric = chart.get('description', '')
            for parent, iv in walk(chart.get('interventions', [])):
                id = f"impact4soil:{lut}:{dim_slug}:{iv.get('slug')}"
                if parent:
                    id = f"{id}:{parent}"
                row = {
                    'identifier': id,
                    'landUseType': lut,
                    'dimension': dim_slug,
                    'intervention': iv.get('slug'),
                    'parentType': parent or '',
                    'title': iv.get('title', ''),
                    'metric': metric,
                    'value': iv.get('value'),
                    'low': iv.get('low'),
                    'high': iv.get('high'),
                    'publicationCount': iv.get('publications'),
                    'uri': url,
                }
                obj = json.dumps(row)
                row['hashcode'] = hashlib.md5(obj.encode('utf-8')).hexdigest()
                row['resultobject'] = obj
                w.writerow(row)

print('Done. CSVs in', OUTDIR)