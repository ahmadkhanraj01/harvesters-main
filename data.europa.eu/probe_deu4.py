import requests, time
ENDPOINT = "https://data.europa.eu/sparql"
JRC = "http://data.europa.eu/88u/catalogue/jrc"

def q(query, label):
    for a in (1,2,3):
        try:
            r = requests.post(ENDPOINT, data={"query": query, "locale": "en"},
                headers={"Accept": "application/sparql-results+json,*/*;q=0.9",
                         "Content-Type": "application/x-www-form-urlencoded"}, timeout=300)
            r.raise_for_status()
            return r.json()["results"]["bindings"]
        except Exception as e:
            print(f"   [{label}] attempt {a}: {e}"); time.sleep(10)
    return None

PRE = """PREFIX dcat: <http://www.w3.org/ns/dcat#>
PREFIX dct:  <http://purl.org/dc/terms/>
"""
VALS = """VALUES ?soilConcept {
      <http://inspire.ec.europa.eu/theme/so> <http://eurovoc.europa.eu/100277>
      <http://data.europa.eu/cpv/cpv/14212400> <http://data.europa.eu/bna/c_87a129d9>
      <http://www.eionet.europa.eu/gemet/concept/7843> <http://aims.fao.org/aos/agrovoc/c_7156>
      "Soil" "soil" }"""
def n(r): return r[0]["n"]["value"] if r else "TIMEOUT"

print("harvestable JRC soil datasets (typed + identifier):",
  n(q(PRE + f"""SELECT (COUNT(DISTINCT ?URI) AS ?n) WHERE {{
  <{JRC}> dcat:dataset ?URI . ?URI a dcat:Dataset ; dct:identifier ?i ; dcat:keyword ?k .
  FILTER(CONTAINS(LCASE(STR(?k)), "soil")) }}""", "tight")))

print("PROPOSED query total:",
  n(q(PRE + f"""SELECT (COUNT(DISTINCT ?URI) AS ?n) WHERE {{
  ?URI a dcat:Dataset ; dct:identifier ?identifier .
  {{ {VALS} ?URI dcat:theme | dct:subject | dcat:keyword ?soilConcept . }}
  UNION
  {{ <{JRC}> dcat:dataset ?URI . ?URI dcat:keyword ?kw .
     FILTER(CONTAINS(LCASE(STR(?kw)), "soil")) }}
}}""", "proposed")))
