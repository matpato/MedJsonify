#!/usr/bin/env python3
"""Pairs removed from *is indicated* by the contraindication veto (MedJsonify 3.2, 10 Dec 2026).

The veto removes these pairs from every exported file, so they are read from the graph: pairs with
both has_indication and has_contraindication (excluded terms left out, as in the export), after mapping the
ChEBI salt forms to their DrugBank drug (DRUG_CANONICAL_IDS), as graph_export.py does. Expected for v3: 170.

Writes (in --out):
  vetoed_pairs.csv         one row per pair: codes, names, number and set IDs of the indication and
                           contraindication labels  (candidate release file: lets users recover the pairs)
  vetoed_pairs_sample.csv  a random sample with the text of both sections around the disease name,
                           for a manual characterisation (column `kind` to fill)

Run in the MedJsonify standalone image (it has the Neo4j driver and reaches the graph):
  bash standalone/run_medjsonify.sh --shell 'python3 /opt/airflow/dags/database/vetoed_pairs.py \
       --out /opt/airflow/dags/database/output/veto --n 20'
"""
import argparse
import configparser
import csv
import json
import os
import random
from pathlib import Path

from neo4j import GraphDatabase

try:
    from database.knowledge_graph import (EXCLUDED_DISEASE_IDS, DRUG_CANONICAL_IDS,
                                          REL_INDICATION, REL_CONTRAINDICATION)
except ImportError:
    from knowledge_graph import (EXCLUDED_DISEASE_IDS, DRUG_CANONICAL_IDS,
                                 REL_INDICATION, REL_CONTRAINDICATION)

HERE = Path(__file__).resolve().parent
QUERY = """
MATCH (d:Drug)-[r:{rel}]->(x:Disease)
RETURN d.id AS drug, x.id AS disease, coalesce(r.set_ids, []) AS set_ids
"""
KINDS = ("S = subgroup / population (indicated in general, contraindicated in a subgroup); "
         "F = formulation or route; H = history of the condition vs active condition; "
         "R = risk text read as an indication (NER error); C = combination product (indication of another ingredient); "
         "M = mapping/normalisation merges two different conditions; O = other")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(HERE / "output" / "veto"))
    ap.add_argument("--n", type=int, default=20)
    ap.add_argument("--seed", type=int, default=20261210)
    ap.add_argument("--records", default=str(HERE.parent / "jsonify" / "output" / "xml_files"))
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    cfg = configparser.ConfigParser()
    cfg.read(HERE / "neo4j.ini")
    drv = GraphDatabase.driver(cfg["neo4j"]["uri"], auth=(cfg["neo4j"]["user"], cfg["neo4j"]["password"]))
    excl = sorted(EXCLUDED_DISEASE_IDS)
    canon = lambda x: DRUG_CANONICAL_IDS.get(x, x)
    rel, raw, allp = {}, {}, {}
    with drv.session() as s:
        for name, r in (("ind", REL_INDICATION), ("ci", REL_CONTRAINDICATION)):
            m, n, every = {}, set(), set()
            for row in s.run(QUERY.format(rel=r)).data():
                every.add((row["drug"], row["disease"]))
                if row["disease"] in EXCLUDED_DISEASE_IDS:
                    continue
                n.add((row["drug"], row["disease"]))
                k = (canon(row["drug"]), row["disease"])
                m.setdefault(k, set()).update(row["set_ids"])
            rel[name], raw[name], allp[name] = m, n, every
    drv.close()
    both = sorted(rel["ind"].keys() & rel["ci"].keys())
    raw_both = raw["ind"] & raw["ci"]
    salt = sorted(p for p in raw_both if p[0] in DRUG_CANONICAL_IDS)
    dup = [p for p in salt if (DRUG_CANONICAL_IDS[p[0]], p[1]) in raw_both]
    new = [p for p in both if p not in {(canon(d), x) for d, x in raw_both}]
    all_both = allp["ind"] & allp["ci"]
    ex_both = sorted(p for p in all_both if p[1] in EXCLUDED_DISEASE_IDS)
    print(f"in the graph, excluded terms included: {len(all_both)} pairs in both relations; "
          f"with an excluded disease: {len(ex_both)} {ex_both}")
    print(f"before salt merge (graph node ids): {len(raw_both)} pairs in both relations; "
          f"on a ChEBI salt node: {len(salt)}, of which the DrugBank drug has the same pair: {len(dup)}")
    for d, x in salt:
        print(f"    {d} -> {DRUG_CANONICAL_IDS[d]}  {x}  {'(also on the DrugBank node)' if (d, x) in dup else ''}")
    print(f"pairs that appear only after the merge: {len(new)} {new}")
    print(f"pairs indicated and contraindicated (after salt merge): {len(both)}  "
          f"(= {len(raw_both)} - {len(dup)} duplicates + {len(new)} new)")

    names = {}
    for f in ("drugs.csv", "diseases.csv"):
        p = HERE / "output" / f
        if p.exists():
            with open(p, encoding="utf-8") as fh:
                for r in csv.DictReader(fh):
                    names[r["code"]] = (r.get("name", ""), r.get("matched_text", "") or r.get("label_name", ""))
    rows = []
    for d, x in both:
        si, sc = sorted(rel["ind"][(d, x)]), sorted(rel["ci"][(d, x)])
        rows.append({"drug": d, "drug_name": names.get(d, ("", ""))[0], "disease": x,
                     "disease_name": names.get(x, ("", ""))[0], "matched_text": names.get(x, ("", ""))[1],
                     "n_ind_labels": len(si), "n_ci_labels": len(sc),
                     "same_label": len(set(si) & set(sc)),
                     "ind_set_ids": "|".join(si), "ci_set_ids": "|".join(sc)})
    with open(out / "vetoed_pairs.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print(f"written {out / 'vetoed_pairs.csv'}; pairs whose indication and contraindication come from the same label: "
          f"{sum(r['same_label'] > 0 for r in rows)}")

    recs = {}
    for f in Path(a.records).rglob("*.json"):
        try:
            r = json.loads(f.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        for x in (r if isinstance(r, list) else [r]):
            if isinstance(x, dict) and x.get("setId"):
                recs[x["setId"]] = x

    def snippet(sids, field, terms):
        for sid in sids:
            t = recs.get(sid, {}).get(field) or ""
            t = t if isinstance(t, str) else " ".join(map(str, t))
            for term in terms:
                i = t.lower().find(term)
                if term and i >= 0:
                    return f"[{sid[:8]}] …{t[max(0, i - 250):i + 250]}…"
        return ""

    sample = random.Random(a.seed).sample(rows, min(a.n, len(rows)))
    for r in sample:
        terms = [r["matched_text"].lower(), r["disease_name"].lower()]
        r["indication_text"] = snippet(r["ind_set_ids"].split("|"), "indications", terms)
        r["contraindication_text"] = snippet(r["ci_set_ids"].split("|"), "contraindications", terms)
        r["kind"], r["notes"] = "", ""
    with open(out / "vetoed_pairs_sample.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(sample[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(sample)
    print(f"written {out / 'vetoed_pairs_sample.csv'} ({len(sample)} pairs); kind codes: {KINDS}")


if __name__ == "__main__":
    main()