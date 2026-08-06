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

# pass 1: URIs only, no title in the query at all
uris = [b["URI"]["value"] for b in q(PRE + f"""SELECT DISTINCT ?URI WHERE {{
  <{JRC}> dcat:dataset ?URI .
  ?URI a dcat:Dataset ; dct:identifier ?ident ; dcat:keyword ?kw .
  FILTER(CONTAINS(LCASE(STR(?kw)), "soil") || CONTAINS(LCASE(STR(?kw)), "lucas"))
  FILTER NOT EXISTS {{ {CURRENT} }}
}}""", "uris")]
print(f"{len(uris)} candidate URIs\n")

# pass 2: English title + keywords per URI, in batches
def batch(seq, n):
    for i in range(0, len(seq), n): yield seq[i:i+n]

meta = {}
for i, chunk in enumerate(batch(uris, 25), 1):
    vals = " ".join(f"<{u}>" for u in chunk)
    for b in q(PRE + f"""SELECT ?URI ?title WHERE {{
      VALUES ?URI {{ {vals} }}
      ?URI dct:title ?title .
      FILTER(LANG(?title) = "en")
    }}""", f"titles-{i}"):
        meta.setdefault(b["URI"]["value"], {})["title"] = b["title"]["value"]
    for b in q(PRE + f"""SELECT ?URI (GROUP_CONCAT(DISTINCT STR(?kw); separator=" | ") AS ?kws) WHERE {{
      VALUES ?URI {{ {vals} }}
      ?URI dcat:keyword ?kw .
    }} GROUP BY ?URI""", f"kws-{i}"):
        meta.setdefault(b["URI"]["value"], {})["kws"] = b["kws"]["value"]

conn = dbInit(); cur = conn.cursor()
out = []
for u in uris:
    cur.execute("SELECT count(*) FROM harvest.items WHERE uri = %s", (u,))
    out.append({"in_db": "YES" if cur.fetchone()[0] > 0 else "NO",
                "title": meta.get(u, {}).get("title", "(no en title)"),
                "uri": u, "keywords": meta.get(u, {}).get("kws", "")})
cur.close(); conn.close()

out.sort(key=lambda x: (x["in_db"], x["title"]))
for o in out:
    print(f'  [{o["in_db"]:3}] {o["title"][:70]:70} {o["uri"].split("/")[-1]}')

with open(OUT, "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=["in_db","title","uri","keywords"])
    w.writeheader(); w.writerows(out)

print(f'\n{sum(1 for o in out if o["in_db"]=="NO")} of {len(out)} absent from harvest.items')
print(f"written to {OUT}")
