import requests
from dotenv import load_dotenv
import sys, time, hashlib, os, json
from csvwlib import CSVWConverter
from rdflib import Graph, Namespace, BNode, URIRef, Literal
from rdflib import Graph, Namespace, BNode, URIRef, Literal
from rdflib.namespace import RDF, RDFS, XSD, SKOS, DCTERMS

DCAT = Namespace('http://www.w3.org/ns/dcat#')
SCHEMA = Namespace('https://schema.org/')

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

records = CSVWConverter.to_rdf(None, url, mode='standard')

if records:
    for s, p, o in records.triples((None, RDF.type, None)):
        if o not in (DCAT.Dataset, DCAT.DataService, DCAT.Resource, SCHEMA.Dataset, SCHEMA.Article, DCTERMS.Resource):
            continue

        title = ''
        for _, _, t in records.triples((s, DCTERMS.title, None)):
            title = str(t)
            break

        sg = Graph()
        for triple in records.triples((s, None, None)):
            sg.add(triple)
        ttl_out = sg.serialize(format="ttl")

        identifier = str(s)
        hashcode = hashlib.md5(ttl_out.encode("utf-8")).hexdigest()

        insertRecord(   identifier=identifier,
                        identifiertype='uri' if identifier.startswith('http') else 'uuid',
                        title=title,
                        resulttype='ttl',
                        resultobject=ttl_out,
                        hashcode=hashcode,
                        source=label,
                        itemtype='dataset')
    print('Done')
else:
    print('No records returned — check that HARVEST_URL is a real CSVW-metadata.json file')