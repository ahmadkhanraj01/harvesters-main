import sys, json, requests

ENDPOINT = "https://data.europa.eu/sparql"
URIS = ["http://data.europa.eu/88u/dataset/dd8b6b5a-d822-4ad1-ace5-c9758f133c7d",
        "http://data.europa.eu/89h/dd8b6b5a-d822-4ad1-ace5-c9758f133c7d"]

def q(query):
    r = requests.post(ENDPOINT, data={"query": query, "locale": "en"},
        headers={"Accept": "application/sparql-results+json,*/*;q=0.9",
                 "Content-Type": "application/x-www-form-urlencoded"}, timeout=60)
    r.raise_for_status()
    j = r.json()
    return j.get("boolean", j.get("results", {}).get("bindings"))

PRE = """PREFIX dcat: <http://www.w3.org/ns/dcat#>
PREFIX dct:  <http://purl.org/dc/terms/>
"""

for U in URIS:
    print(f"\n########## {U}")

    print("-- exists at all:", q(PRE + f"ASK {{ <{U}> ?p ?o }}"))
    print("-- a dcat:Dataset:", q(PRE + f"ASK {{ <{U}> a dcat:Dataset }}"))
    print("-- has dct:identifier:", q(PRE + f"ASK {{ <{U}> dct:identifier ?i }}"))

    print("-- theme / subject / keyword / isPartOf triples:")
    rows = q(PRE + f"""SELECT ?p ?o WHERE {{
      <{U}> ?p ?o .
      FILTER(?p IN (dcat:theme, dct:subject, dcat:keyword, dct:isPartOf))
    }}""")
    if not rows:
        print("     (none)")
    for b in rows or []:
        o = b["o"]
        tag = f'@{o["xml:lang"]}' if "xml:lang" in o else ""
        print(f'     {b["p"]["value"].split("#")[-1].split("/")[-1]:12} {o["type"]:7} {o["value"]}{tag}')

    print("-- would the harvest query return it:", q(PRE + f"""ASK {{
      <{U}> a dcat:Dataset ; dct:identifier ?identifier .
      {{
        VALUES ?soilConcept {{
          <http://inspire.ec.europa.eu/theme/so>
          <http://eurovoc.europa.eu/100277>
          <http://data.europa.eu/cpv/cpv/14212400>
          <http://data.europa.eu/bna/c_87a129d9>
          <http://www.eionet.europa.eu/gemet/concept/7843>
          <http://aims.fao.org/aos/agrovoc/c_7156>
          "Soil" "soil"
        }}
        <{U}> dcat:theme | dct:subject | dcat:keyword ?soilConcept .
      }} UNION {{
        <{U}> dct:isPartOf <https://data.jrc.ec.europa.eu/collection/esdac> .
      }}
    }}"""))

    print("-- isPartOf with http (not https) esdac:", q(PRE + f'ASK {{ <{U}> dct:isPartOf <http://data.jrc.ec.europa.eu/collection/esdac> }}'))
    print("-- any lang-tagged soil keyword:", q(PRE + f'ASK {{ <{U}> dcat:keyword ?k FILTER(LCASE(STR(?k)) = "soil") }}'))
