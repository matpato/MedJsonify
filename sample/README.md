# Test sample

A small extract of DailyMed, Orange Book and Purple Book data that runs through the whole pipeline (extraction,
conversion, NER, graph, export) in about 15 minutes, with the output it must produce. Use it to check an
installation or a code change. The counts of the PharmaLinkDB releases come from the full data, not from this sample.

## Contents

| Folder / file | What it holds |
|---|---|
| `input/xml_files/` | 50 DailyMed labels (FDA, public domain), flat (one SPL file per label) |
| `input/txt_files/products.txt` | 375 Orange Book rows |
| `input/csv_files/purplebook-search-may-data-download.csv` | 64 Purple Book rows (full product list format) |
| `SAMPLE_CONTENTS.md` | Which labels and rows were chosen, and why |
| `make_sample.py` | Script that builds a sample from the full downloads (version 3.1, see below) |
| `flat_to_downloads.py` | Puts the flat labels into the DailyMed download layout (one update), as the pipeline expects |
| `BUILDING_THE_SAMPLE.md` | How to run the sample in a temporary copy and publish new expected outputs |
| `expected_v3/` | Output of the v3.0.0 code with the v2 ontology releases (2 Dec 2026) |
| `expected_v3.2/` | Output of the v3.2.0 code with the pinned v3 ontology releases (10 Dec 2026): **the reference** |

The labels cover the drugs discussed in the papers: ciprofloxacin (shortest paths), posaconazole (ego network),
doxycycline and minocycline (UC2), the NSAIDs and misoprostol (UC1), the corticosteroid hubs, sodium bicarbonate
(combination product), lidocaine and dexamethasone (several routes), and one label with lactose as an inactive
ingredient (excipient filter).

## Run it

In a fresh clone or a temporary copy, never in a folder that holds other data: the run fills the data folders, and
the graph step **clears Neo4j** before loading.

```bash
git clone https://github.com/matpato/MedJsonify.git MedJsonify_sample
cd MedJsonify_sample
mkdir -p upload/downloads jsonify/input/xml_files jsonify/data NER/data NER/ontologies/data database/output
python3 sample/flat_to_downloads.py --xml sample/input/xml_files --out upload/downloads --update dm_spl_sample_jun2026
cp -r sample/input/txt_files sample/input/csv_files jsonify/input/      # NOT xml_files: it must stay empty
```

In `jsonify/jsonify.ini`, section `[dailymed_updates]`, the sample update needs a download date (comment on its own
line, not after the value):

```ini
[dailymed_updates]
dm_spl_sample_jun2026 = 2026-12-02
```

Then run everything from the extraction to the export:

```bash
bash standalone/run_medjsonify.sh --rebuild --clean --from extract 2>&1 | tee sample_run.log
```

The ontologies and the DrugBank vocabulary are downloaded from the URLs in `NER/bioner.ini` (pinned releases). To
avoid the download, copy `NER/ontologies/data/` and `NER/data/drugbank_vocabulary.csv` from an installation that has
them. `NER/ontologies/data/sources/` must hold exactly one file per ontology (DO, HPO, ORDO, ChEBI Lite).

## Compare

```bash
ls NER/ontologies/data/*_version.txt          # must match expected_v3.2/*_version.txt
cat jsonify/output/stats/conversion_results_*.txt     # with expected_v3.2/conversion_results_*.txt
cat NER/data/stats/dataflow_s2_s4.txt                 # with expected_v3.2/dataflow_s2_s4.txt
for f in indicated contraindicated; do
  diff <(sort database/output/$f.csv) <(sort sample/expected_v3.2/$f.csv) && echo "$f: identical"
done
```

With the ontology and DrugBank versions of `expected_v3.2/*_version.txt`, the six export files must be identical to
`expected_v3.2/`. Before accepting a code change, also compare the NER counts in `NER/data/stats/ner_metrics_*.json`
with `expected_v3.2/ner_metrics_*.json` (entities per ontology and section): a run can finish without errors and
still lose most disease entities.

## Expected results (`expected_v3.2/`)

Code v3.2.0; DO 2026-06-30, HPO 2026-06-23, ORDO 4.9, ChEBI Lite 253, DrugBank vocabulary 5.1.13.

Export:

| File | Rows |
|---|---|
| `indicated.csv` | 437 pairs (+ header `drug:code,disease:code`) |
| `contraindicated.csv` | 81 pairs |
| `indicated_provenance.csv` | 857 rows (437 pairs, 0 without a label) |
| `contraindicated_provenance.csv` | 151 rows (81 pairs, 0 without a label) |
| `drugs.csv` | 24 drugs: `code,name,label_name,approval_year,approved_before_1982,routes` |
| `diseases.csv` | 184 diseases: `code,name,matched_text` (62 ontology labels differ from the matched text) |

No pair is both indicated and contraindicated; every pair has at least one source label.

Conversion: see `expected_v3.2/conversion_results_2026-12-10.txt`.
<!-- paste the conversion table here: Source | Records | Duplicates | Converted -->

Entities and relations per stage: see `expected_v3.2/dataflow_s2_s4.txt`.
<!-- paste the S2–S4 table here -->

## Differences between `expected_v3/` and `expected_v3.2/`

| | `expected_v3/` | `expected_v3.2/` |
|---|---|---|
| Code | v3.0.0 | v3.2.0 |
| Ontologies | v2 releases: DO 2025-05-30, HPO 2025-05-06, ORDO (previous), ChEBI 245 | DO 2026-06-30, HPO 2026-06-23, ORDO 4.9, ChEBI 253 |
| Pairs (ind / CI) | 440 / 82 | 437 / 81 |
| Clinical files | no header, CRLF line endings | header, LF line endings |
| `drugs.csv`, `diseases.csv` | not produced | DrugBank / ontology names |

Pairs only in `expected_v3/`: posaconazole – DOID:14566 (contraindicated), removed by the v3.2 exclusion of the
generic term DOID:14566 ("disease of cellular proliferation"); prednisolone, methylprednisolone and dexamethasone –
HP:0025237, lost with the v3 ontology releases. All other pairs are identical.

## Building a new sample

`make_sample.py` 3.1 builds a sample from the full monthly downloads (`upload/downloads/<update>/prescription/…`),
keeping all versions of each chosen label (to test the latest-version selection) and, optionally, one label for each
v3.2 export rule (ChEBI salt forms merged into DrugBank, the veto after the merge, ORDO gene classes). It needs the
full downloads; run it with `--dry-run` first. The current sample was built by an earlier version from
`jsonify/input/` (flat).