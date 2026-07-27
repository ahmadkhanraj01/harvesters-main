import csv, requests, os, yaml, sys, hashlib, json
from dotenv import load_dotenv
from yaml.loader import SafeLoader
from jinja2 import Environment
sys.path.append('utils')
from database import insertRecord, dbQuery, hasSource
load_dotenv()

url = os.environ.get("HARVEST_URL")
if not url:
    print('env HARVEST_URL not set')
    sys.exit(1)
print('harvest', url)

label = (os.environ.get("HARVEST_LABEL") or url).upper()
hasSource(label, url, '', label)

CSV_URL = os.getenv('CSV_URL')
JINJA_URL = os.getenv('JINJA_URL')
sep = os.getenv('CSV_SEP') or ','
enc = os.getenv('CSV_ENC') or 'utf-8'

with open(JINJA_URL) as f1:
    map = f1.read()
env = Environment(extensions=['jinja2_time.TimeExtension'])
j2_template = env.from_string(map)

with open(CSV_URL, newline='', encoding=enc) as csvfile:
    rd = csv.reader(csvfile, delimiter=sep)
    cols = None
    count = 0
    for row in rd:
        if not cols:
            cols = row
            continue
        md = {cols[i]: (row[i] if len(row) > i else '') or '' for i in range(len(cols))}

        try:
            mcf = j2_template.render(md=md)
            yaml.load(mcf, Loader=SafeLoader)
        except Exception as e:
            print('Failed rendering/parsing template', e)

        ttl = md.get('title', '')
        identifier = md.get('identifier') or hashlib.md5(json.dumps(md).encode("utf-8")).hexdigest()
        hashcode = hashlib.md5(json.dumps(md).encode("utf-8")).hexdigest()

        insertRecord(
            identifier=identifier,
            identifiertype='uuid',
            title=ttl,
            resulttype='JSON',
            resultobject=yaml.dump(md),
            hashcode=hashcode,
            source=label,
            itemtype='dataset')
        count += 1
    print(f'Done, {count} rows processed')