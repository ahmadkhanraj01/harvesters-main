import requests, time
ENDPOINT = "https://data.europa.eu/sparql"

def q(query, label):
    for a in (1,2,3):
        try:
            r = requests.post(ENDPOINT, data={"query": query, "locale": "en"},
                headers={"Accept": "application/sparql-results+json,*/*;q=0.9",
                         "Content-Type": "application/x-www-form-urlencoded"}, timeout=300)
            r.raise_for_status()
            return r.json()["results"]["bindings"]
        except Exception as e:
            print(f"   [{label}] attempt {a}: {e}"); time.sleep(8)
    return None
def n(r): return r[0]["n"]["value"] if r else "TIMEOUT"

PRE = """PREFIX dcat: <http://www.w3.org/ns/dcat#>
PREFIX dct:  <http://purl.org/dc/terms/>
"""
CUR = """{ VALUES ?c { <http://inspire.ec.europa.eu/theme/so> <http://eurovoc.europa.eu/100277>
      <http://data.europa.eu/cpv/cpv/14212400> <http://data.europa.eu/bna/c_87a129d9>
      <http://www.eionet.europa.eu/gemet/concept/7843> <http://aims.fao.org/aos/agrovoc/c_7156>
      "Soil" "soil" }
    ?URI dcat:theme | dct:subject | dcat:keyword ?c . }
  UNION { ?URI dct:isPartOf <https://data.jrc.ec.europa.eu/collection/esdac> . }"""

print("NET NEW over the current 2051, per addition:\n")
for lit in ['"soil"@en','"Soil"@en','"soils"@en','"Soils"@en',
            '"Boden"@de','"sol"@fr','"suelo"@es','"suolo"@it','"bodem"@nl']:
    print(f'  {lit:14}', n(q(PRE + f"""SELECT (COUNT(DISTINCT ?URI) AS ?n) WHERE {{
      ?URI a dcat:Dataset ; dct:identifier ?i .
      ?URI dcat:theme | dct:subject | dcat:keyword {lit} .
      FILTER NOT EXISTS {{ {CUR} }} }}""", lit)))

print("\n  JRC-catalogue branch:", n(q(PRE + f"""SELECT (COUNT(DISTINCT ?URI) AS ?n) WHERE {{
  <http://data.europa.eu/88u/catalogue/jrc> dcat:dataset ?URI .
  ?URI a dcat:Dataset ; dct:identifier ?i ; dcat:keyword ?kw .
  FILTER(CONTAINS(LCASE(STR(?kw)), "soil"))
  FILTER NOT EXISTS {{ {CUR} }} }}""", "jrc")))

print("\n=== sample of NET-NEW 'Boden'@de records (check for false positives) ===")
for b in q(PRE + f"""SELECT DISTINCT ?URI ?t WHERE {{
  ?URI a dcat:Dataset ; dct:identifier ?i ; dcat:keyword "Boden"@de ; dct:title ?t .
  FILTER(LANG(?t) = "de")
  FILTER NOT EXISTS {{ {CUR} }} }} LIMIT 40""", "boden-sample") or []:
    print("  ", b["t"]["value"][:95])
