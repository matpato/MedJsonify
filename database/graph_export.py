###############################################################################
#                                                                             #
# @file: graph_export.py                                                      #
# @description: Export Neo4j knowledge graph relationships to CSV files       #
# @date: December 2026                                                        #
# @version: 2.0                                                               #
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
from neo4j import GraphDatabase

try:
    from database.knowledge_graph import (EXCLUDED_DISEASE_IDS,      # inside Airflow
                                          REL_INDICATION, REL_CONTRAINDICATION)
except ImportError:
    from knowledge_graph import (EXCLUDED_DISEASE_IDS,               # standalone run
                                 REL_INDICATION, REL_CONTRAINDICATION)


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


def _write_attributes(path: str, rows: list):
    """One row per node: code, then every node property as a column (lists joined
    with '|'), then the linked approval year(s) if any. Header included."""
    import csv
    keys = sorted({k for r in rows for k in (r['props'] or {}) if k != 'id'})
    with open(path, 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['code'] + keys + ['approval_year', 'routes'])
        for r in sorted(rows, key=lambda r: str(r['code'])):
            props = r['props'] or {}
            cells = ['|'.join(map(str, v)) if isinstance(v, list) else ('' if v is None else v)
                     for v in (props.get(k) for k in keys)]
            years = '|'.join(sorted(str(v) for v in r['years'] if v is not None))
            routes = '|'.join(sorted(str(v) for v in r.get('routes') or [] if v))
            w.writerow([r['code']] + cells + [years, routes])
    return len(rows)


# ---------------------------------------------------------------------------- #
# Export function
# ---------------------------------------------------------------------------- #

def export_graph_to_csv(uri: str,
                        user: str,
                        password: str,
                        output_dir: str) -> dict:
    """
    Export drug-disease relationships from Neo4j to CSV files.

    Args:
        uri:        Neo4j connection URI
        user:       Neo4j username
        password:   Neo4j password
        output_dir: Directory where CSVs will be written

    Returns:
        Dictionary with output file paths and row counts, e.g.
        {
            'indicated':       {'path': '...', 'rows': N},
            'contraindicated': {'path': '...', 'rows': N},
        }
    """
    os.makedirs(output_dir, exist_ok=True)

    indicated_path       = os.path.join(output_dir, 'indicated.csv')
    contraindicated_path = os.path.join(output_dir, 'contraindicated.csv')

    driver = GraphDatabase.driver(uri, auth=(user, password))
    results = {}

    try:
        with driver.session() as session:

            # --- indicated.csv ---
            logging.info("Exporting indicated relationships...")
            records = session.run(QUERY_INDICATED, excluded=sorted(EXCLUDED_DISEASE_IDS)).data()
            drug_ids = {r['drug_code'] for r in records}
            disease_ids = {r['disease_code'] for r in records}
            records = [{'drug:code': r['drug_code'], 'disease:code': r['disease_code']} for r in records]
            _write_csv(indicated_path, fieldnames=['drug:code', 'disease:code'], rows=records)
            results['indicated'] = {'path': indicated_path, 'rows': len(records)}
            logging.info(f"  Wrote {len(records)} rows -> {indicated_path}")


            # --- contraindicated.csv ---
            logging.info("Exporting contraindicated relationships...")
            records = session.run(QUERY_CONTRAINDICATED, excluded=sorted(EXCLUDED_DISEASE_IDS)).data()
            drug_ids |= {r['drug_code'] for r in records}
            disease_ids |= {r['disease_code'] for r in records}
            records = [{'drug:code': r['drug_code'], 'disease:code': r['disease_code']} for r in records]
            _write_csv(contraindicated_path, fieldnames=['drug:code', 'disease:code'], rows=records)
            results['contraindicated'] = {'path': contraindicated_path, 'rows': len(records)}
            logging.info(f"  Wrote {len(records)} rows -> {contraindicated_path}")

            # --- provenance (with a header row: these files are for people and audits) ---
            for name, query in (('indicated_provenance', QUERY_INDICATED_PROVENANCE),
                                ('contraindicated_provenance', QUERY_CONTRAINDICATED_PROVENANCE)):
                path = os.path.join(output_dir, f'{name}.csv')
                rows = session.run(query, excluded=sorted(EXCLUDED_DISEASE_IDS)).data()
                _write_csv(path, fieldnames=PROVENANCE_FIELDS, rows=rows, header=True)
                pairs = {(r['drug_code'], r['disease_code']) for r in rows}
                no_label = sum(1 for r in rows if not r['set_id'])
                results[name] = {'path': path, 'rows': len(rows), 'pairs': len(pairs),
                                 'without_label': no_label}
                logging.info(f"  Wrote {len(rows)} rows ({len(pairs)} pairs, "
                             f"{no_label} without a label) -> {path}")
                
            # --- drugs.csv, diseases.csv (v3.1) ---
            for name, query, ids in (('drugs', QUERY_DRUG_ATTRIBUTES, drug_ids),
                                    ('diseases', QUERY_DISEASE_ATTRIBUTES, disease_ids)):
                rows = session.run(query, ids=sorted(ids)).data()
                n = _write_attributes(os.path.join(output_dir, f'{name}.csv'), rows)
                print(f"{name}.csv: {n} rows (of {len(ids)} codes in the exports)")

    finally:
        driver.close()

    return results


# ---------------------------------------------------------------------------- #
# Helper
# ---------------------------------------------------------------------------- #

def _write_csv(path: str, fieldnames: list, rows: list, header: bool = False):
    """Write a list of dicts to a CSV file (no header row unless header=True)."""
    with open(path, 'w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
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