###############################################################################
#                                                                             #
# @file: ontology_extras.py                                                   #
# @description: Files derived from the ontologies, needed by NER and graph    #
# @date: December 2026                                                        #
# @version: 1.0                                                               #
#                                                                             #
# hpo_phenotypes.txt        HPO terms under Phenotypic abnormality            #
#                           (HP:0000118), the only HPO terms NER links         #
# disease_equivalences.tsv  ORDO/HPO -> DO equivalences, used when the graph  #
#                           is built (database/disease_mapping.py)            #
# Before v3 only standalone/fetch_ontologies.py built them, so an Airflow     #
# setup with new ontology releases kept the OLD files. Now the ontology       #
# setup task builds them too (rebuild_derived_files), whenever they are       #
# missing or older than the ontology files they come from.                    #
#                                                                             #
###############################################################################
from __future__ import annotations

import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

HPO_PHENOTYPE_ROOT = 'HP_0000118'   # Phenotypic abnormality
_RDF = '{http://www.w3.org/1999/02/22-rdf-syntax-ns#}'
_RDFS = '{http://www.w3.org/2000/01/rdf-schema#}'
_OWL = '{http://www.w3.org/2002/07/owl#}'


def build_hpo_phenotypes(owl_path, out_path, root=HPO_PHENOTYPE_ROOT) -> int:
    """
    Write the HPO terms under Phenotypic abnormality (HP:0000118), one per
    line as HP:nnnnnnn, using the rdfs:subClassOf links in hp.owl. NER links
    only these HPO terms as diseases; the other HPO branches (clinical
    modifiers such as 'chronic' or 'severe', clinical course, mode of
    inheritance, frequency) are not diseases.
    (Same code as standalone/fetch_ontologies.py.)
    """
    children = {}
    for _, elem in ET.iterparse(str(owl_path), events=('end',)):
        if elem.tag == _OWL + 'Class':
            about = elem.get(_RDF + 'about') or ''
            if 'HP_' in about:
                child = about.rsplit('/', 1)[-1]
                for sub in elem.findall(_RDFS + 'subClassOf'):
                    parent = (sub.get(_RDF + 'resource') or '').rsplit('/', 1)[-1]
                    if parent.startswith('HP_'):
                        children.setdefault(parent, []).append(child)
            elem.clear()
    keep, todo = set(), list(children.get(root, []))
    while todo:
        term = todo.pop()
        if term not in keep:
            keep.add(term)
            todo.extend(children.get(term, []))
    if not keep:
        raise RuntimeError(f"no HPO terms found under {root} in {owl_path}")
    tmp = Path(str(out_path) + '.tmp')
    with open(tmp, 'w', encoding='utf-8') as f:
        for term in sorted(keep):
            f.write(term.replace('_', ':') + '\n')
    tmp.replace(out_path)
    print(f"  {len(keep)} HPO phenotype terms (under {root.replace('_', ':')}) -> {Path(out_path).name}")
    return len(keep)


def _older_than(target: Path, sources) -> bool:
    """True if target is missing or older than any existing source file."""
    if not target.exists() or target.stat().st_size == 0:
        return True
    t = target.stat().st_mtime
    return any(s.exists() and s.stat().st_mtime > t for s in sources)


def rebuild_derived_files(data_dir, names=None, force=False) -> list:
    """
    Build hpo_phenotypes.txt and disease_equivalences.tsv when they are
    missing, empty, or older than the ontology files they come from
    (force=True: always). names: lexicon names, default doid/ordo/hpo.
    Returns the list of files rebuilt; raises on failure.
    """
    data_dir = Path(data_dir)
    names = names or {'doid': 'doid', 'ordo': 'ordo', 'hpo': 'hpo'}
    rebuilt = []

    hpo_owl = data_dir / f"{names.get('hpo', 'hpo')}.owl"
    phen = data_dir / 'hpo_phenotypes.txt'
    if hpo_owl.exists() and (force or _older_than(phen, [hpo_owl])):
        print("\n--- hpo phenotype list ---")
        build_hpo_phenotypes(hpo_owl, phen)
        rebuilt.append(phen.name)
    elif not hpo_owl.exists() and not phen.exists():
        raise RuntimeError(f"{hpo_owl} not found: cannot build {phen.name} "
                           "(NER would keep ALL HPO terms, e.g. 'chronic', 'severe')")

    # ORDO/HPO -> DO equivalences (database/disease_mapping.py writes the cache)
    mapping_code = Path(__file__).resolve().parents[1] / 'database' / 'disease_mapping.py'
    cache = data_dir / 'disease_equivalences.tsv'
    sources = [data_dir / f"{names.get(k, k)}.owl" for k in ('doid', 'ordo', 'hpo')]
    if mapping_code.exists() and (force or _older_than(cache, sources)):
        print("\n--- disease equivalences (ORDO/HPO -> DO) ---")
        result = subprocess.run([sys.executable, str(mapping_code), str(data_dir)],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                universal_newlines=True)
        print('  ' + result.stdout.strip().replace('\n', '\n  '))
        if result.returncode != 0 or not cache.exists() or cache.stat().st_size == 0:
            raise RuntimeError(f"building {cache.name} failed (exit {result.returncode})")
        rebuilt.append(cache.name)
    elif not mapping_code.exists():
        print(f"WARNING: {mapping_code} not found: {cache.name} not rebuilt")
    return rebuilt


if __name__ == '__main__':
    print(rebuild_derived_files(sys.argv[1] if len(sys.argv) > 1 else '.',
                                force='--force' in sys.argv))