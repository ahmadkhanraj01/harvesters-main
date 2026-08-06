import requests
ENDPOINT = "https://data.europa.eu/sparql"
U = "http://data.europa.eu/88u/dataset/dd8b6b5a-d822-4ad1-ace5-c9758f133c7d"

def q(query):
    r = requests.post(ENDPOINT, data={"query": query, "locale": "en"},
        headers={"Accept": "application/sparql-results+json,*/*;q=0.9",
                 "Content-Type": "application/x-www-form-urlencoded"}, timeout=180)
    r.raise_for_status()
    j = r.json()
    return j.get("boolean", j.get("results", {}).get("bindings"))

PRE = """PREFIX dcat: <http://www.w3.org/ns/dcat#>
PREFIX dct:  <http://purl.org/dc/terms/>
"""

print("== every predicate on this record ==")
for b in q(PRE + f"SELECT DISTINCT ?p WHERE {{ <{U}> ?p ?o }}"):
    print("  ", b["p"]["value"])

print("\n== catalogs that list this record ==")
rows = q(PRE + f"SELECT ?cat ?p WHERE {{ ?cat ?p <{U}> }}")
for b in rows or []:
    print(f'   {b["p"]["value"]}  <-  {b["cat"]["value"]}')

print("\n== does ANY record use the esdac isPartOf branch ==")
print("  https:", q(PRE + "SELECT (COUNT(DISTINCT ?s) AS ?n) WHERE { ?s dct:isPartOf <https://data.jrc.ec.europa.eu/collection/esdac> }")[0]["n"]["value"])
print("  http :", q(PRE + "SELECT (COUNT(DISTINCT ?s) AS ?n) WHERE { ?s dct:isPartOf <http://data.jrc.ec.europa.eu/collection/esdac> }")[0]["n"]["value"])

print("\n== current query total ==")
print(q(PRE + """SELECT (COUNT(DISTINCT ?URI) AS ?n) WHERE {
  ?URI a dcat:Dataset ; dct:identifier ?identifier .
  { VALUES ?soilConcept {
      <http://inspire.ec.europa.eu/theme/so> <http://eurovoc.europa.eu/100277>
      <http://data.europa.eu/cpv/cpv/14212400> <http://data.europa.eu/bna/c_87a129d9>
      <http://www.eionet.europa.eu/gemet/concept/7843> <http://aims.fao.org/aos/agrovoc/c_7156>
      "Soil" "soil" }
    ?URI dcat:theme | dct:subject | dcat:keyword ?soilConcept . }
  UNION { ?URI dct:isPartOf <https://data.jrc.ec.europa.eu/collection/esdac> . }
}""")[0]["n"]["value"])

print("\n== +CONTAINS 'soil' on keyword (adds this record) ==")
print(q(PRE + """SELECT (COUNT(DISTINCT ?URI) AS ?n) WHERE {
  ?URI a dcat:Dataset ; dct:identifier ?identifier ; dcat:keyword ?k .
  FILTER(CONTAINS(LCASE(STR(?k)), "soil"))
}""")[0]["n"]["value"])

print("\n== keyword 'soil' exact but language-tag-insensitive ==")
print(q(PRE + """SELECT (COUNT(DISTINCT ?URI) AS ?n) WHERE {
  ?URI a dcat:Dataset ; dct:identifier ?identifier ; dcat:keyword ?k .
  FILTER(LCASE(STR(?k)) = "soil")
}""")[0]["n"]["value"])
