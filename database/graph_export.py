###############################################################################
#                                                                             #
# @file: graph_export.py                                                      #
# @description: Export Neo4j knowledge graph relationships to CSV files       #
# @date: December 2026                                                        #
# @version: 2.2                                                               #
#                                                                             #
# Exports from the Neo4j knowledge graph:                                     #
#   - indicated.csv        : Drug -[has_indication]-> Disease                 #
#   - contraindicated.csv  : Drug -[has_contraindication]-> Disease           #
#   - indicated_provenance.csv, contraindicated_provenance.csv (v3):          #
#     the same pairs, one row per DailyMed label they were extracted from     #
#     (setId, document id, version, effective time, monthly update)           #
#                                                                             #
###############################################################################

import csv
import logging
import os
from pathlib import Path
from neo4j import GraphDatabase

try:
    from database.ontology_labels import load_labels    # inside Airflow
except ImportError:
    from ontology_labels import load_labels             # standalone run

try:
    from database.knowledge_graph import (EXCLUDED_DISEASE_IDS, DRUG_CANONICAL_IDS,   # inside Airflow
                                          REL_INDICATION, REL_CONTRAINDICATION)
except ImportError:
    from knowledge_graph import (EXCLUDED_DISEASE_IDS, DRUG_CANONICAL_IDS,            # standalone run
                                 REL_INDICATION, REL_CONTRAINDICATION)

ONTOLOGY_SOURCES = Path(__file__).resolve().parents[1] / "NER/ontologies/data/sources"
DRUGBANK_VOCABULARY = Path(__file__).resolve().parents[1] / "NER/data/drugbank_vocabulary.csv"

# ---------------------------------------------------------------------------- #
# Queries
# ---------------------------------------------------------------------------- #

QUERY_INDICATED = f"""
MATCH (d:Drug)-[:{REL_INDICATION}]->(dis:Disease)
WHERE NOT dis.id IN $excluded
  // contraindication veto: a drug-disease pair that is also contraindicated is not exported as indicated
  AND NOT (d)-[:{REL_CONTRAINDICATION}]->(dis)
RETURN d.id AS drug_code, dis.id AS disease_code
ORDER BY d.id, dis.id
"""

# Provenance: the same filters as above, one row per (pair, label)
_PROVENANCE_RETURN = """
WITH d, dis, CASE WHEN size(coalesce(r.set_ids, [])) = 0 THEN [null] ELSE r.set_ids END AS sids
UNWIND sids AS sid
OPTIONAL MATCH (l:Label {set_id: sid})
RETURN d.id AS drug_code, dis.id AS disease_code, sid AS set_id,
       l.document_id AS document_id, l.version AS version,
       l.effective_time AS effective_time, l.source_update AS source_update
ORDER BY drug_code, disease_code, set_id
"""

QUERY_INDICATED_PROVENANCE = f"""
MATCH (d:Drug)-[r:{REL_INDICATION}]->(dis:Disease)
WHERE NOT dis.id IN $excluded
  AND NOT (d)-[:{REL_CONTRAINDICATION}]->(dis)
""" + _PROVENANCE_RETURN

QUERY_CONTRAINDICATED_PROVENANCE = f"""
MATCH (d:Drug)-[r:{REL_CONTRAINDICATION}]->(dis:Disease)
WHERE NOT dis.id IN $excluded
""" + _PROVENANCE_RETURN

PROVENANCE_FIELDS = ['drug_code', 'disease_code', 'set_id', 'document_id', 'version',
                     'effective_time', 'source_update']

QUERY_CONTRAINDICATED = f"""
MATCH (d:Drug)-[:{REL_CONTRAINDICATION}]->(dis:Disease)
WHERE NOT dis.id IN $excluded
RETURN d.id AS drug_code, dis.id AS disease_code
ORDER BY d.id, dis.id
"""

# v3.1 (2026-12-05): drug and disease attribute tables for the drugs/diseases in the exports
QUERY_DRUG_ATTRIBUTES = """
MATCH (d:Drug) WHERE d.id IN $ids
OPTIONAL MATCH (d)-[:has_approved_year]->(y:ApprovalYear)
WITH d, collect(DISTINCT y.year) AS years
OPTIONAL MATCH (d)-->(r:AdminRoute)
RETURN d.id AS code, properties(d) AS props, years, collect(DISTINCT r.name) AS routes
"""
QUERY_DISEASE_ATTRIBUTES = """
MATCH (x:Disease) WHERE x.id IN $ids
RETURN x.id AS code, properties(x) AS props, [] AS years
"""


def _write_attributes(path: str, rows: list, drug_columns: bool = True):
    """One row per node: code, then every node property as a column (lists joined
    with '|'), then the linked approval year(s) if any. Header included."""

    keys = sorted({k for r in rows for k in (r['props'] or {}) if k != 'id'})
    with open(path, 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['code'] + keys + (['approval_year', 'routes'] if drug_columns else []))
        for r in sorted(rows, key=lambda r: str(r['code'])):
            props = r['props'] or {}
            cells = ['|'.join(map(str, v)) if isinstance(v, list) else ('' if v is None else v)
                     for v in (props.get(k) for k in keys)]
            years = '|'.join(sorted(str(v) for v in r['years'] if v is not None))
            routes = '|'.join(sorted(str(v) for v in r.get('routes') or [] if v))
            w.writerow([r['code']] + cells + ([years, routes] if drug_columns else []))
    return len(rows)

def _relabel_diseases(path):
    """v3.2 (10 Dec 2026): name = ontology label from the pinned NER files; the label text that
    was matched is kept in matched_text; no drug-only columns."""
    owl = [_one(p) for p in ("*_doid.owl", "*_hp.owl", "*_ORDO_en_*.owl")]
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    lab = load_labels([r["code"] for r in rows], owl)
    missing = [r["code"] for r in rows if r["code"] not in lab]
    if missing:
        raise RuntimeError(f"{len(missing)} diseases without an ontology label: {missing[:10]}")
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["code", "name", "matched_text"])
        for r in rows:
            w.writerow([r["code"], lab[r["code"]], r["name"]])
    print(f"diseases.csv: {len(rows)} names from the ontologies, "
          f"{sum(lab[r['code']] != r['name'] for r in rows)} differ from the matched text")
    
def _one(pattern):
    found = sorted(ONTOLOGY_SOURCES.glob(pattern))
    if len(found) != 1:
        raise RuntimeError(f"expected one {pattern} in {ONTOLOGY_SOURCES}, found {found}")
    return str(found[0])


def _relabel_drugs(path):
    """v3.2 (10 Dec 2026): name = DrugBank common name (pinned vocabulary used by NER) or, for
    ChEBI drugs, the ChEBI label; the name from the source label is kept as label_name.
    organization and effectiveTime are dropped: they described one arbitrary label, and the
    provenance files list every label. approval_year, approved_before_1982, routes are kept."""
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    names = {}
    with open(DRUGBANK_VOCABULARY, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            names[r["DrugBank ID"]] = r["Common name"]
    chebi = [r["code"] for r in rows if r["code"].startswith("CHEBI:")]
    if chebi:
        names.update(load_labels(chebi, [_one("*_chebi_lite.owl")]))
    missing = [r["code"] for r in rows if not names.get(r["code"])]
    if missing:
        raise RuntimeError(f"{len(missing)} drugs without a DrugBank or ChEBI name: {missing[:10]}")
    cols = ["code", "name", "label_name", "approval_year", "approved_before_1982", "routes"]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(cols)
        for r in rows:
            w.writerow([r["code"], names[r["code"]], r.get("name", ""), r.get("approval_year", ""),
                        r.get("approved_before_1982", ""), r.get("routes", "")])
    print(f"drugs.csv: {len(rows)} names from DrugBank 5.1.13 / ChEBI ({len(chebi)} ChEBI); "
          f"columns {', '.join(cols)}")


# ---------------------------------------------------------------------------- #
# Export function
# ---------------------------------------------------------------------------- #

def export_graph_to_csv(uri: str,
                        user: str,
                        password: str,
                        output_dir: str) -> dict:
    """
    Export drug-disease relationships from Neo4j to CSV files.

    v3.2 (2026-12-06): ChEBI forms of DrugBank drugs (DRUG_CANONICAL_IDS) are mapped to
    the DrugBank ID, and the contraindication veto is applied again after the merge.

    Returns a dictionary with output file paths and row counts.
    """
    os.makedirs(output_dir, exist_ok=True)

    indicated_path       = os.path.join(output_dir, 'indicated.csv')
    contraindicated_path = os.path.join(output_dir, 'contraindicated.csv')

    driver = GraphDatabase.driver(uri, auth=(user, password))
    results = {}

    try:
        with driver.session() as session:
            excl = sorted(EXCLUDED_DISEASE_IDS)
            canon = lambda x: DRUG_CANONICAL_IDS.get(x, x)

            # --- pairs: ChEBI forms mapped to the DrugBank drug, then the veto again ---
            ind = {(canon(r['drug_code']), r['disease_code'])
                   for r in session.run(QUERY_INDICATED, excluded=excl).data()}
            ci = {(canon(r['drug_code']), r['disease_code'])
                  for r in session.run(QUERY_CONTRAINDICATED, excluded=excl).data()}
            vetoed = ind & ci
            ind -= vetoed
            results['veto_after_merge'] = {'path': indicated_path, 'rows': len(vetoed),
                                           'pairs': sorted(vetoed)}
            logging.info(f"  Veto after the drug-ID merge: {len(vetoed)} pair(s) removed "
                         f"from indicated {sorted(vetoed)}")
            for name, path, pairs in (('indicated', indicated_path, ind),
                                      ('contraindicated', contraindicated_path, ci)):
                rows = [{'drug:code': d, 'disease:code': x} for d, x in sorted(pairs)]
                _write_csv(path, fieldnames=['drug:code', 'disease:code'], rows=rows, header=True)
                results[name] = {'path': path, 'rows': len(rows)}
                logging.info(f"  Wrote {len(rows)} rows -> {path}")
            drug_ids = {d for d, _ in ind | ci}
            disease_ids = {x for _, x in ind | ci}

            # --- provenance (with a header row: these files are for people and audits) ---
            for name, query, keep in (('indicated_provenance', QUERY_INDICATED_PROVENANCE, ind),
                                      ('contraindicated_provenance', QUERY_CONTRAINDICATED_PROVENANCE, ci)):
                path = os.path.join(output_dir, f'{name}.csv')
                rows, seen = [], set()
                for r in session.run(query, excluded=excl).data():
                    r['drug_code'] = canon(r['drug_code'])
                    key = tuple(r.get(f) for f in PROVENANCE_FIELDS)
                    if (r['drug_code'], r['disease_code']) in keep and key not in seen:
                        seen.add(key)
                        rows.append(r)
                rows.sort(key=lambda r: (r['drug_code'], r['disease_code'], str(r['set_id'])))
                _write_csv(path, fieldnames=PROVENANCE_FIELDS, rows=rows, header=True)
                pairs = {(r['drug_code'], r['disease_code']) for r in rows}
                no_label = sum(1 for r in rows if not r['set_id'])
                results[name] = {'path': path, 'rows': len(rows), 'pairs': len(pairs),
                                 'without_label': no_label}
                logging.info(f"  Wrote {len(rows)} rows ({len(pairs)} pairs, "
                             f"{no_label} without a label) -> {path}")

            # --- drugs.csv, diseases.csv (merged ChEBI forms: DrugBank row kept, else renamed) ---
            src = {s for s, t in DRUG_CANONICAL_IDS.items() if t in drug_ids}
            drug_rows = session.run(QUERY_DRUG_ATTRIBUTES, ids=sorted(drug_ids | src)).data()
            have = {r['code'] for r in drug_rows}
            kept = []
            for r in drug_rows:
                if r['code'] in DRUG_CANONICAL_IDS:
                    if DRUG_CANONICAL_IDS[r['code']] in have:
                        continue
                    r = dict(r, code=DRUG_CANONICAL_IDS[r['code']])
                kept.append(r)
            n = _write_attributes(os.path.join(output_dir, 'drugs.csv'), kept)
            print(f"drugs.csv: {n} rows (of {len(drug_ids)} codes in the exports)")
            _relabel_drugs(os.path.join(output_dir, 'drugs.csv'))
            rows = session.run(QUERY_DISEASE_ATTRIBUTES, ids=sorted(disease_ids)).data()
            n = _write_attributes(os.path.join(output_dir, 'diseases.csv'), rows, drug_columns=False)
            print(f"diseases.csv: {n} rows (of {len(disease_ids)} codes in the exports)")
            _relabel_diseases(os.path.join(output_dir, 'diseases.csv'))

    finally:
        driver.close()

    return results



# ---------------------------------------------------------------------------- #
# Helper
# ---------------------------------------------------------------------------- #

def _write_csv(path: str, fieldnames: list, rows: list, header: bool = False):
    """Write a list of dicts to a CSV file (no header row unless header=True)."""
    with open(path, 'w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, lineterminator='\n')
        if header:
            writer.writeheader()
        writer.writerows(rows)


# ---------------------------------------------------------------------------- #
# Standalone usage
# ---------------------------------------------------------------------------- #

if __name__ == '__main__':
    import configparser

    logging.basicConfig(level=logging.INFO)

    cfg = configparser.ConfigParser()
    cfg.read(os.path.join(os.path.dirname(__file__), 'neo4j.ini'))

    results = export_graph_to_csv(
        uri=cfg['neo4j']['uri'],
        user=cfg['neo4j']['user'],
        password=cfg['neo4j']['password'],
        output_dir=os.path.join(os.path.dirname(__file__), 'output'),
    )

    print("\nExport complete:")
    for name, info in results.items():
        print(f"  {name}: {info['rows']} rows -> {info['path']}")