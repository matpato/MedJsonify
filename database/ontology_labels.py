"""Ontology labels for disease (and ChEBI drug) identifiers (MedJsonify v3.2, 10 Dec 2026). Standard library only.

diseases.csv took `name` from the graph node, which is the text matched in the label (often a
synonym: DOID:1205 "hypersensitivity" instead of the DO label "allergic disease"). This reads
rdfs:label from the pinned OWL files used by NER, for the identifier forms of the export:
DOID:0040084, HP:0000752, Orphanet_537.

    from database.ontology_labels import load_labels
    labels = load_labels(codes, [doid_owl, hp_owl, ordo_owl])   # {code: label}
"""
import re
import xml.etree.ElementTree as ET

RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
RDFS = "{http://www.w3.org/2000/01/rdf-schema#}"
OWL = "{http://www.w3.org/2002/07/owl#}"
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"


def code_from_iri(iri):
    """http://purl.obolibrary.org/obo/DOID_1205 -> DOID:1205; http://www.orpha.net/ORDO/Orphanet_537 ->
    Orphanet_537 (the form used in the export)."""
    local = re.split(r"[/#]", iri)[-1]
    m = re.fullmatch(r"(DOID|HP|MONDO|CHEBI)_(\d+)", local)
    return f"{m.group(1)}:{m.group(2)}" if m else local


def load_labels(codes, owl_files):
    wanted, out = set(codes), {}
    for path in owl_files:
        for _, el in ET.iterparse(path, events=("end",)):
            if el.tag != OWL + "Class":
                continue
            code = code_from_iri(el.get(RDF + "about", ""))
            if code in wanted and code not in out:
                labels = [(l.get(XML_LANG) or "", (l.text or "").strip()) for l in el.findall(RDFS + "label")]
                labels = [x for x in labels if x[1]]
                if labels:  # English or untagged first
                    out[code] = sorted(labels, key=lambda x: x[0] not in ("", "en"))[0][1]
            el.clear()
    return out


if __name__ == "__main__":  # check: python3 ontology_labels.py diseases.csv doid.owl hp.owl ordo.owl
    import csv
    import sys
    with open(sys.argv[1], encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    lab = load_labels([r["code"] for r in rows], sys.argv[2:])
    diff = [(r["code"], r["name"], lab.get(r["code"])) for r in rows if lab.get(r["code"]) != r["name"]]
    print(f"{len(rows)} diseases; label found {len(lab)}; missing {len(rows) - len(lab)}; "
          f"name differs from label {len(diff)}")
    for c, n, l in diff[:40]:
        print(f"  {c:16} name: {n!r:40} label: {l!r}")