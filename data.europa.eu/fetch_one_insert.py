# single-record harvest from data.europa.eu -- writes to harvest.items
import sys, json, hashlib
import requests
from dotenv import load_dotenv
sys.path.append('utils')
from database import insQry, dbInit, hasSource
from utils import doi_from_url, pid_type, to_schema_org

load_dotenv()

BASE = "https://data.europa.eu/api/hub/search/datasets"
label = 'DATA.EUROPA.EU'
session = requests.Session()

def get_label_or_trans(tk_):
  if isinstance(tk_, list):
    no_empties = [j for j in tk_ if j not in [None,'']]
    if len(no_empties) < 2:
      return get_label_or_trans(next(iter(no_empties),''))
    return [get_label_or_trans(i) for i in no_empties]
  elif isinstance(tk_, dict):
    for z in ['en','resource','id','label']:
      if z in tk_ and tk_[z] not in [None,'']:
        return tk_[z]
      else:
        return next(iter([f for f in tk_.values() if f not in [None,'']]),'')
  else:
    return tk_

def extract_id(uri):
    return uri.rstrip("/").split("/")[-1]

did = sys.argv[1]
r2 = session.get(f"{BASE}/{extract_id(did)}", timeout=30)
r2.raise_for_status()
r = r2.json().get('result')

if not r:
    print("No 'result' in response -- nothing to insert")
    sys.exit(1)

transkeys = "title,description,license,categories,spatial_resource,country,rights,format,access_right,landing_page,accrual_periodicity,keywords,provenance".split(',')
r['catalog'] = r.get('catalog',{}).get('homepage', r.get('catalog',{}).get('id'))
for k in transkeys:
    if k in r and r[k] is not None:
        r[k] = get_label_or_trans(r[k])

mapping = {
    "id": "identifier", "resource": "@id", "catalog": "includedInDataCatalog",
    "categories": "keywords", "title": "name", "spatial_resource": "spatial",
    "country": "countryOfOrigin", "rights": "usageInfo", "format": "encodingFormat",
    "access_right": "conditionsOfAccess", "language": "inLanguage",
    "landing_page": "mainEntityOfPage"
}

if 'distributions' in r:
    dsts = []
    for d in r.pop("distributions"):
        dsts.append({
            "@type": "DataDownload",
            "contentUrl": ",".join(d.get('access_url','')),
            "name": get_label_or_trans(d.get('title','')),
            "encodingFormat": "https://www.iana.org/assignments/media-types/application/gml%2Bxml",
            "license": get_label_or_trans(d.get("license",''))
        })
    r['distribution'] = dsts

if 'keywords' in r:
    for k in r['keywords']:
        if isinstance(k, dict):
            if 'language' in k: k['@language'] = k.pop('language')
            if 'label' in k:    k['@value'] = k.pop('label')
            if 'id' in k:
                if k['id'].startswith('http'): k['@id'] = k.pop('id')
                else: k.pop('id')

if 'inLanguage' in r and isinstance(r['inLanguage'], list):
    r['inLanguage'] = next(iter(r['inLanguage']),'')

if 'temporal' in r or "temporalCoverage" in r:
    tmp = r.get('temporalCoverage', r.get('temporal',[]))
    if isinstance(tmp, list): tmp = next(iter(tmp),{})
    if isinstance(tmp, dict): tmp = f"{tmp.get('gte','...')}/{tmp.get('lte','...')}"
    if "temporal" in r: r.pop('temporal')
    r["temporalCoverage"] = tmp

for ct in ['author','publisher','creator','provider','funder']:
    if not isinstance(r.get(ct), list):
        r[ct] = [r.get(ct)]
    for c in r[ct]:
        if isinstance(c, dict):
            c['@type'] = "Organization" if c.get('type') == 'Agent' else "Person"
            c.pop('type', None)

if 'spatial' in r:
    geom = r['spatial']
    if isinstance(geom, list): geom = next(iter(geom),{})
    if isinstance(geom, dict) and "coordinates" in geom:
        try:
            geom = {"@type": "GeoShape",
                    "polygon": [f'{c[1]} {c[0]}' for c in geom['coordinates'][0]]}
        except Exception as e:
            print(f'{geom} is not an expected geometry, {e}')
    r['spatial'] = geom

r['@type'] = "Dataset"
r.pop('translation_meta', None)
r = to_schema_org(r, mapping)

id_ = r.get('@id')
values = {
    'identifier': doi_from_url(id_),
    'identifiertype': pid_type(doi_from_url(id_)),
    'uri': r.get('@id',''),
    'resultobject': json.dumps(r),
    'resulttype': 'json',
    'hash': hashlib.md5(json.dumps(r).encode("utf-8")).hexdigest(),
    'source': label,
    'itemtype': 'dataset',
    'title': r.get('name','')
}

hasSource(label,'','','SPARQL')
dbconn = dbInit()
with dbconn.cursor() as cur:
    try:
        insQry('harvest.items', values, cur)
        dbconn.commit()
        print(f"INSERTED: {values['title']}")
        print(f"  uri  : {values['uri']}")
        print(f"  hash : {values['hash']}")
    except Exception as e:
        dbconn.rollback()
        print(f"FAILED: {e}")
        sys.exit(1)
dbconn.close()
