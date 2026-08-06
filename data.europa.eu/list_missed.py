# lists data.europa.eu datasets with soil-ish keywords that the current
# discovery query misses, and flags which are already in harvest.items
import sys, csv, time, requests
from dotenv import load_dotenv
sys.path.append('utils')
from database import dbInit

load_dotenv()
ENDPOINT = "https://data.europa.eu/sparql"
JRC = "http://data.europa.eu/88u/catalogue/jrc"
OUT = "data.europa.eu/missed_records.csv"

def q(query, label):
    for a in (1,2,3):
        try:
            r = requests.post(ENDPOINT, data={"query": query, "locale": "en"},
                headers={"Accept": "application/sparql-results+json,*/*;q=0.9",
                         "Content-Type": "application/x-www-form-urlencoded"}, timeout=300)
            r.raise_for_status()
            return r.json()["results"]["bindings"]
        except Exception as e:
            print(f"  [{label}] attempt {a}: {e}"); time.sleep(10)
    return []

PRE = """PREFIX dcat: <http://www.w3.org/ns/dcat#>
PREFIX dct:  <http://purl.org/dc/terms/>
"""
CURRENT = """VALUES ?soilConcept {
      <http://inspire.ec.europa.eu/theme/so> <http://eurovoc.europa.eu/100277>
      <http://data.europa.eu/cpv/cpv/14212400> <http://data.europa.eu/bna/c_87a129d9>
      <http://www.eionet.europa.eu/gemet/concept/7843> <http://aims.fao.org/aos/agrovoc/c_7156>
      "Soil" "soil" }
    ?URI dcat:theme | dct:subject | dcat:keyword ?soilConcept ."""

rows = q(PRE + f"""SELECT DISTINCT ?URI ?title
  (GROUP_CONCAT(DISTINCT STR(?kw); separator=" | ") AS ?kws) WHERE {{
  <{JRC}> dcat:dataset ?URI .
  ?URI a dcat:Dataset ; dct:identifier ?ident ; dct:title ?title ; dcat:keyword ?kw .
  FILTER(CONTAINS(LCASE(STR(?kw)), "soil") || CONTAINS(LCASE(STR(?kw)), "lucas"))
  FILTER(LANG(?title) = "en" || LANG(?title) = "")
  FILTER NOT EXISTS {{ {CURRENT} }}
}} GROUP BY ?URI ?title""", "missed")

print(f"SPARQL returned {len(rows)} candidate records not caught by current query\n")

conn = dbInit()
cur = conn.cursor()
out = []
for b in rows:
    uri = b["URI"]["value"]
    title = b["title"]["value"]
    kws = b.get("kws", {}).get("value", "")
    cur.execute("SELECT count(*) FROM harvest.items WHERE uri = %s", (uri,))
    in_db = cur.fetchone()[0] > 0
    out.append({"in_db": "YES" if in_db else "NO", "title": title,
                "uri": uri, "keywords": kws})
cur.close(); conn.close()

out.sort(key=lambda x: (x["in_db"], x["title"]))
missing = [o for o in out if o["in_db"] == "NO"]

for o in out:
    print(f'  [{o["in_db"]:3}] {o["title"][:72]:72} {o["uri"].split("/")[-1]}')

with open(OUT, "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=["in_db","title","uri","keywords"])
    w.writeheader(); w.writerows(out)

print(f"\n{len(missing)} of {len(out)} are absent from harvest.items")
print(f"written to {OUT}")
