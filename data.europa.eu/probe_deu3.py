import requests, time
ENDPOINT = "https://data.europa.eu/sparql"
JRC = "http://data.europa.eu/88u/catalogue/jrc"

def q(query, label):
    for attempt in (1,2,3):
        try:
            r = requests.post(ENDPOINT, data={"query": query, "locale": "en"},
                headers={"Accept": "application/sparql-results+json,*/*;q=0.9",
                         "Content-Type": "application/x-www-form-urlencoded"}, timeout=300)
            r.raise_for_status()
            j = r.json()
            return j.get("boolean", j.get("results", {}).get("bindings"))
        except Exception as e:
            print(f"   [{label}] attempt {attempt} failed: {e}")
            time.sleep(10)
    return None

PRE = """PREFIX dcat: <http://www.w3.org/ns/dcat#>
PREFIX dct:  <http://purl.org/dc/terms/>
"""
def n(rows): return rows[0]["n"]["value"] if rows else "TIMEOUT"

print("== datasets in the JRC catalogue ==")
print(" ", n(q(PRE + f'SELECT (COUNT(DISTINCT ?d) AS ?n) WHERE {{ <{JRC}> dcat:dataset ?d }}', "jrc-total")))

print("== JRC datasets with a keyword containing 'soil' ==")
print(" ", n(q(PRE + f"""SELECT (COUNT(DISTINCT ?d) AS ?n) WHERE {{
  <{JRC}> dcat:dataset ?d . ?d dcat:keyword ?k .
  FILTER(CONTAINS(LCASE(STR(?k)), "soil"))
}}""", "jrc-soil-kw")))

print("== JRC datasets with a keyword containing 'lucas' ==")
print(" ", n(q(PRE + f"""SELECT (COUNT(DISTINCT ?d) AS ?n) WHERE {{
  <{JRC}> dcat:dataset ?d . ?d dcat:keyword ?k .
  FILTER(CONTAINS(LCASE(STR(?k)), "lucas"))
}}""", "jrc-lucas-kw")))

print("== how many of those the CURRENT query already catches ==")
print(" ", n(q(PRE + f"""SELECT (COUNT(DISTINCT ?d) AS ?n) WHERE {{
  <{JRC}> dcat:dataset ?d . ?d a dcat:Dataset ; dct:identifier ?identifier .
  ?d dcat:keyword ?k . FILTER(CONTAINS(LCASE(STR(?k)), "soil"))
  {{ VALUES ?c {{ <http://inspire.ec.europa.eu/theme/so> <http://eurovoc.europa.eu/100277>
       <http://data.europa.eu/cpv/cpv/14212400> <http://data.europa.eu/bna/c_87a129d9>
       <http://www.eionet.europa.eu/gemet/concept/7843> <http://aims.fao.org/aos/agrovoc/c_7156>
       "Soil" "soil" }}
    ?d dcat:theme | dct:subject | dcat:keyword ?c . }}
}}""", "jrc-soil-already")))

print("\n== sample of JRC soil datasets the current query MISSES ==")
rows = q(PRE + f"""SELECT DISTINCT ?d ?t WHERE {{
  <{JRC}> dcat:dataset ?d . ?d a dcat:Dataset ; dct:identifier ?i ; dct:title ?t .
  ?d dcat:keyword ?k . FILTER(CONTAINS(LCASE(STR(?k)), "soil"))
  FILTER NOT EXISTS {{
    VALUES ?c {{ <http://inspire.ec.europa.eu/theme/so> <http://eurovoc.europa.eu/100277>
      <http://data.europa.eu/cpv/cpv/14212400> <http://data.europa.eu/bna/c_87a129d9>
      <http://www.eionet.europa.eu/gemet/concept/7843> <http://aims.fao.org/aos/agrovoc/c_7156>
      "Soil" "soil" }}
    ?d dcat:theme | dct:subject | dcat:keyword ?c . }}
  FILTER(LANG(?t) = "en" || LANG(?t) = "")
}} LIMIT 40""", "jrc-missed")
for b in rows or []:
    print(f'   {b["t"]["value"][:80]:80}  {b["d"]["value"].split("/")[-1]}')
