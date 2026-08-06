# net-new deltas over the current discovery query, computed locally
# (SPARQL NOT EXISTS around a UNION+VALUES block 500s on Virtuoso)
import requests, time, csv

ENDPOINT = "https://data.europa.eu/sparql"
JRC = "http://data.europa.eu/88u/catalogue/jrc"

def q(query, label):
    for a in (1, 2, 3):
        try:
            r = requests.post(ENDPOINT, data={"query": query, "locale": "en"},
                headers={"Accept": "application/sparql-results+json,*/*;q=0.9",
                         "Content-Type": "application/x-www-form-urlencoded"}, timeout=300)
            r.raise_for_status()
            return r.json()["results"]["bindings"]
        except Exception as e:
            print(f"   [{label}] attempt {a}: {e}")
            time.sleep(8)
    return None

def uris(query, label):
    rows = q(query, label)
    if rows is None:
        return None
    return {b["URI"]["value"] for b in rows}

PRE = """PREFIX dcat: <http://www.w3.org/ns/dcat#>
PREFIX dct:  <http://purl.org/dc/terms/>
"""
CONCEPTS = """<http://inspire.ec.europa.eu/theme/so> <http://eurovoc.europa.eu/100277>
      <http://data.europa.eu/cpv/cpv/14212400> <http://data.europa.eu/bna/c_87a129d9>
      <http://www.eionet.europa.eu/gemet/concept/7843> <http://aims.fao.org/aos/agrovoc/c_7156>"""

# --- baseline: exactly what fetch.py harvests today ---
print("fetching current query URI set ...")
current = uris(PRE + f"""SELECT DISTINCT ?URI WHERE {{
  ?URI a dcat:Dataset ; dct:identifier ?identifier .
  {{ VALUES ?c {{ {CONCEPTS} "Soil" "soil" }}
     ?URI dcat:theme | dct:subject | dcat:keyword ?c . }}
  UNION {{ ?URI dct:isPartOf <https://data.jrc.ec.europa.eu/collection/esdac> . }}
}}""", "current")
if current is None:
    raise SystemExit("could not fetch baseline")
print(f"  baseline = {len(current)}\n")

def literal_set(lit):
    return uris(PRE + f"""SELECT DISTINCT ?URI WHERE {{
      ?URI a dcat:Dataset ; dct:identifier ?identifier .
      ?URI dcat:theme | dct:subject | dcat:keyword {lit} . }}""", lit)

ENGLISH  = ['"soil"@en', '"Soil"@en', '"SOIL"@en', '"soils"@en', '"Soils"@en']
OTHERLNG = ['"Boden"@de', '"sol"@fr', '"suelo"@es', '"suolo"@it', '"bodem"@nl']

sets = {}
print("=== ENGLISH tagged literals ===")
print(f"  {'literal':14} {'total':>6} {'net new':>8}")
eng_union = set()
for lit in ENGLISH:
    s = literal_set(lit)
    if s is None:
        print(f"  {lit:14} {'FAILED':>6}")
        continue
    sets[lit] = s
    eng_union |= (s - current)
    print(f"  {lit:14} {len(s):>6} {len(s - current):>8}")
print(f"  {'-- combined':14} {'':>6} {len(eng_union):>8}")

print("\n=== JRC catalogue branch ===")
jrc = uris(PRE + f"""SELECT DISTINCT ?URI WHERE {{
  <{JRC}> dcat:dataset ?URI .
  ?URI a dcat:Dataset ; dct:identifier ?identifier ; dcat:keyword ?kw .
  FILTER(CONTAINS(LCASE(STR(?kw)), "soil")) }}""", "jrc")
jrc_new = (jrc - current) if jrc else set()
print(f"  total {len(jrc or [])}, net new {len(jrc_new)}")

print("\n=== NON-ENGLISH (measured, but REJECTED: high false-positive rate) ===")
print(f"  {'literal':14} {'total':>6} {'net new':>8}")
oth_union = set()
for lit in OTHERLNG:
    s = literal_set(lit)
    if s is None:
        print(f"  {lit:14} {'FAILED':>6}")
        continue
    oth_union |= (s - current)
    print(f"  {lit:14} {len(s):>6} {len(s - current):>8}")
print(f"  {'-- combined':14} {'':>6} {len(oth_union):>8}")

recommended = eng_union | jrc_new
print(f"""
==================== SUMMARY ====================
  current harvest            {len(current):>6}
  + English tagged literals  {len(eng_union):>6} net new
  + JRC catalogue branch     {len(jrc_new):>6} net new
  overlap between those two  {len(eng_union & jrc_new):>6}
  RECOMMENDED total          {len(current | recommended):>6}  (+{len(recommended)})
  (rejected non-English      {len(oth_union):>6} net new)
=================================================""")

# titles for the recommended additions
print("\nfetching titles for recommended additions ...")
out = []
lst = sorted(recommended)
for i in range(0, len(lst), 25):
    chunk = lst[i:i+25]
    vals = " ".join(f"<{u}>" for u in chunk)
    titles = {}
    for b in q(PRE + f"""SELECT ?URI ?t WHERE {{ VALUES ?URI {{ {vals} }}
      ?URI dct:title ?t . FILTER(LANG(?t) = "en") }}""", f"t{i}") or []:
        titles[b["URI"]["value"]] = b["t"]["value"]
    for u in chunk:
        out.append({"uri": u, "title": titles.get(u, "(no en title)"),
                    "via_english_literal": "Y" if u in eng_union else "",
                    "via_jrc_catalogue": "Y" if u in jrc_new else ""})

out.sort(key=lambda r: r["title"])
with open("data.europa.eu/recommended_additions.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=["title","uri","via_english_literal","via_jrc_catalogue"])
    w.writeheader(); w.writerows(out)

for r in out[:60]:
    tag = ("ENG" if r["via_english_literal"] else "   ") + ("/JRC" if r["via_jrc_catalogue"] else "")
    print(f"  [{tag:7}] {r['title'][:78]}")
if len(out) > 60:
    print(f"  ... and {len(out)-60} more")
print(f"\nwritten to data.europa.eu/recommended_additions.csv ({len(out)} records)")
