<div id="top"></div>

<!-- PROJECT LOGO -->
<br />
<div style="display: flex; align-items: center;">
    <div style="flex: 1;">
        <a href="https://isel.pt" target="_blank">
            <img src="./img/01_ISEL-Logotipo-RGB_Horizontal.png" alt="ISEL logo" style="width: 400px; height: auto;">
        </a>
    </div>
    <div style="flex: 3; text-align: left; padding-left: 20px;">
        <h3>MedJsonify</h3>
    </div>
</div>

[![made-with-python](https://img.shields.io/badge/Made%20with-Python-1f425f.svg)](https://www.python.org/)
[![Docker](https://img.shields.io/badge/Docker-Available-blue.svg)](https://www.docker.com/)
[![Apache Airflow](https://img.shields.io/badge/Apache%20Airflow-017CEE.svg?logo=Apache%20Airflow&logoColor=white)](https://airflow.apache.org)
[![Neo4j](https://img.shields.io/badge/Neo4j-008CC1?logo=neo4j&logoColor=white)](https://neo4j.com/)
[![NLTK](https://img.shields.io/badge/NLTK-3776AB?logo=python&logoColor=fff)](https://www.nltk.org)
[![Pandas](https://img.shields.io/badge/Pandas-150458?logo=pandas&logoColor=fff)](https://pandas.pydata.org)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25065065.svg)](https://doi.org/10.5281/zenodo.25065065)

## Overview

MedJsonify is a biomedical data pipeline that collects FDA regulatory data (DailyMed, Purple Book, Orange Book), converts it to a uniform JSON representation with [jsonifyer](https://github.com/crpereir/jsonifyer), links drugs and diseases to biomedical ontologies, builds a knowledge graph in Neo4j and exports it as CSV files with the source label of every relation.

The graph has four node types (**Drug** = active ingredient, **Disease**, **AdminRoute**, **ApprovalYear**) and four relations:

| Relation | From → to | Source |
|---|---|---|
| `has_indication` | Drug → Disease | DailyMed *Indications and Usage* section (LOINC 34067-9) |
| `has_contraindication` | Drug → Disease | DailyMed *Contraindications* section (LOINC 34070-3) |
| `has_administration` | Drug → AdminRoute | DailyMed route, Purple Book route, Orange Book `DF;Route` |
| `has_approved_year` | Drug → ApprovalYear | FDA application approval date (Orange Book / Purple Book); the earliest approval of the drug |

**Planned (next version):** a separate relation for conditions in which a drug should be used with caution, from the *Warnings and Precautions* sections (LOINC 43685-7, and 34071-1 / 42232-9 in older labels). It will not be merged with `has_contraindication`, and risks caused by the drug ("may cause X") will be kept apart from conditions of the patient ("in patients with X"). The conversion already extracts these sections (fields `warnings`, `precautions`, `boxedWarning`, `specificPopulations`); they do not yet produce relations.

Every `has_indication` and `has_contraindication` relation lists the DailyMed labels (SPL set identifiers) it was extracted from; each label is stored as a `:Label` node with its document id, version, effective time and monthly update (provenance).

The pipeline can run in two ways, using the same code and folders:

- **Airflow mode**: the DAGs schedule and run the whole pipeline (typically monthly).
- **Standalone mode**: a light Docker image runs each step on its own, without Airflow (`standalone/`).

<div align="center">
  <img src="./img/airflow_orchestration.png" width="600" alt="Airflow Orchestration Diagram"/>
</div>

## Table of Contents

1. [Project Structure](#project-structure)
2. [Key Features](#key-features)
3. [Technologies](#technologies)
4. [Data Sources and Ontologies](#data-sources-and-ontologies)
5. [Installation](#installation)
6. [Usage Guide](#usage-guide)
7. [Pipeline Workflow](#pipeline-workflow)
8. [Output Files](#output-files)
9. [Test Sample](#test-sample)
10. [Reproducing a Release](#reproducing-a-release)
11. [Troubleshooting](#troubleshooting)
12. [License](#license)
13. [How to Cite](#how-to-cite)

## Project Structure

```
MedJsonify/
├── img/                              # Images and documentation resources
├── airflow/
│   └── dags/
│       ├── utils/
│       │   ├── config.py
│       │   └── tasks.py              # Task functions (used by both modes)
│       ├── airflow.ini
│       ├── data_acquisition_dag.py   # Download, unzip, extraction (latest label versions)
│       ├── converter_dag.py          # Conversion only
│       ├── ner_dag.py                # NER only
│       ├── neo4j_dag.py              # Graph construction
│       ├── graph_export_dag.py       # CSV export
│       ├── medjsonify_dag.py         # Complete pipeline
│       └── create_user.py
│
├── upload/                           # Data acquisition
│   ├── download_from_url.py
│   ├── extract_files.py              # One label per setId (latest version) -> selected_labels.csv
│   ├── unzip_directories.py
│   └── upload_loader.py
│
├── jsonify/                          # Conversion (jsonifyer)
│   ├── conversion.py                 # Main conversion driver (monthly updates, newest first)
│   ├── jsonify.ini                   # Folders, state files, [dailymed_updates] download dates
│   ├── purple_book.py                # Keeps only the Purple Book full product list
│   ├── conversion_stats.py           # Conversion table (files, records, duplicates, failures)
│   ├── spl_to_json.xsl               # XSLT stylesheet for SPL labels (comparison)
│   └── xml_strategy_comparison.py    # Python vs XSLT on the same labels
│
├── NER/                              # Entity recognition and linking
│   ├── Biomedical_preprocessing.py   # Abbreviations, negations, populations, organisms
│   ├── ner_entities.py               # Drug and disease linking; combination products split
│   ├── ner_entities_batch.py         # Batch processing
│   ├── ner_drugbank.py               # DrugBank matching (UNII, names, fuzzy)
│   ├── ner_metrics.py                # Run report (ontology versions, counts)
│   ├── summarize_ner_metrics.py      # Short summary of each run
│   ├── ontology_extras.py            # hpo_phenotypes.txt, disease_equivalences.tsv
│   ├── download_vocabulary.py
│   ├── logging_config.py
│   ├── bioner.ini                    # Vocabulary and ontology configuration (pinned releases)
│   ├── ontologies/
│   │   ├── data/                     # Processed lexicons, *_version.txt, metadata.json
│   │   │   └── sources/              # Downloaded ontology files (one per ontology)
│   │   └── scripts/                  # process_ontology.sh, extract_entities.sh
│   └── data/
│       ├── entities/                 # NER output
│       ├── preprocessing/            # Preprocessed JSON
│       └── stats/                    # NER metrics, dataflow counts
│
├── database/                         # Knowledge graph
│   ├── knowledge_graph.py            # Graph loading, route normalization, ontology cleanup, excluded terms
│   ├── spl_rules.py                  # Active ingredient class codes (ACTIB, ACTIM, ACTIR)
│   ├── disease_mapping.py            # ORDO/HPO → DO equivalences
│   ├── approval_years.py             # Approval year from the FDA application
│   ├── graph_export.py               # The six CSV files (see Output Files)
│   ├── ontology_labels.py            # Ontology labels for the exported names
│   ├── dataflow_stats.py             # Entity and relation counts per stage (S2–S4)
│   ├── compare_benchmarks.py         # Validation against Hetionet / PharmacotherapyDB / DrugCentral
│   ├── benchmarks/                   # Reference files and results
│   ├── output/                       # Exported CSV files
│   └── neo4j.ini
│
├── standalone/                       # Run without Airflow
│   ├── run_medjsonify.sh             # Runner (one step or the whole pipeline)
│   ├── run_task.py
│   ├── Dockerfile                    # Light image (no Airflow)
│   ├── check_imports.py
│   ├── requirements-extra.txt
│   ├── dataflow_queries.md           # Cypher queries of the paper, with expected values
│   └── README.md                     # Standalone mode in detail
│
├── sample/                           # Test sample, expected outputs and how to run it (sample/README.md)
├── figures/                          # Scripts and data of the paper's charts
├── DECISIONS.md                      # Design decisions taken from the results
├── Dockerfile                        # Airflow image
├── docker-compose.yml
├── docker.sh
├── setup.sh
└── requirements.txt
```

## Key Features

- **One record per label**: DailyMed publishes monthly update files in which a label can appear several times; the extraction keeps, for each SPL set identifier, the highest version (then the latest effective time, then the newest update) and records the choice in `selected_labels.csv`.
- **Multi-format conversion**: XML (DailyMed SPL), CSV (Purple Book) and TXT (Orange Book) to JSON with jsonifyer, keeping the set identifier, version, effective time and the text of each section including its subsections, with a conversion report that separates duplicates, malformed records and genuine failures.
- **Drug linking**: only ingredients marked as active in the label (SPL class codes ACTIB, ACTIM, ACTIR) become drugs; each is linked to DrugBank by UNII code, then by exact name or synonym, by name without salt words, and by fuzzy matching, with ChEBI as a fallback. Orange Book and Purple Book combination products are split into their ingredients.
- **Disease linking**: Disease Ontology, then Orphanet, then HPO (restricted to *Phenotypic abnormality*), one link per text span with the longest match kept; Orphanet and HPO terms are mapped to the equivalent DO term when one exists.
- **Relation typing**: by label section, with rules that remove negated statements ("not indicated"), at-risk populations and ambiguous short words.
- **Graph construction**: uniqueness constraints, normalized administration routes, approval years from the FDA application, provenance (`:Label` nodes), and an ontology cleanup of generic and non-disease terms.
- **Export**: clinical pairs, provenance and drug and disease tables, with salt forms merged into their DrugBank drug, the contraindication veto, and names taken from DrugBank and the ontologies.
- **Two execution modes**: Apache Airflow, or a standalone Docker runner that runs each step separately.
- **Reproducibility**: ontology releases pinned in `bioner.ini`, versions and checksums recorded at each run, a test sample with expected outputs, and all queries and chart scripts of the paper.

## Technologies

- **Python 3.12** (Docker images)
- **jsonifyer 0.1.11** (PyPI): conversion of XML, CSV and TXT files to JSON
- **lxml**: XML processing and XSLT transformations
- **NLTK**: text preprocessing
- **Pandas**: tabular data
- **Neo4j 5**: graph database
- **Apache Airflow 2.10.5**: workflow orchestration
- **Docker**: containerized execution

## Data Sources and Ontologies

| Source | What is used | Format |
|---|---|---|
| DailyMed | Human prescription labels of the monthly update files (one or more months) | XML (SPL) |
| Purple Book | Full product list of the monthly data file (the change report at the top is removed) | CSV |
| Orange Book | `products.txt` (patent and exclusivity files are not used) | TXT |

### Ontologies and vocabularies

| Resource | Acronym | Used for | Notes |
|---|---|---|---|
| DrugBank vocabulary | DB | Drugs (first choice) | Matched by UNII, then by name; 5.1.13 |
| ChEBI | CHEBI | Drugs (fallback) | `chebi_lite.owl` |
| Disease Ontology | DOID | Diseases (first choice) | |
| Orphanet Rare Disease Ontology | ORDO | Rare diseases | Mapped to DO when equivalent |
| Human Phenotype Ontology | HPO | Phenotypes | Only *Phenotypic abnormality* (HP:0000118) |

Each run records the version and checksum of every ontology in `NER/ontologies/data/<name>_version.txt` and `metadata.json`; the downloaded files are kept in `NER/ontologies/data/sources/`.

## Installation

### Prerequisites

- Docker and Docker Compose
- Git

### Setup

1. Clone the repository and enter it:
   ```bash
   git clone https://github.com/matpato/MedJsonify.git
   cd MedJsonify
   ```

2. Grant execution permissions to the scripts:
   ```bash
   chmod +x docker.sh NER/ontologies/scripts/*.sh
   ```

3. **Airflow users** (Airflow mode only), in `airflow/dags/airflow.ini`:
   ```ini
   [USER]
   username = admin
   firstname = Admin
   lastname = User
   role = Admin
   email = admin@example.com
   password = admin
   ```

4. **Vocabulary and ontologies**, in `NER/bioner.ini`.

   4.1. **Vocabulary**:
   ```ini
   [VOCABULARY]
   drugbank_url = https://go.drugbank.com/releases/5-1-13/downloads/all-drugbank-vocabulary
   ```

   4.2. **Ontology processing**:
   ```ini
   [ONTO]
   active_lexicons = doid, ordo, chebi, hpo
   # Re-download and rebuild the ontologies at startup (1) or use the local versions (0)
   update = 0
   ```
   Use `update = 0` to reproduce a run with the same ontology versions, and `update = 1` to download the releases in the URLs.

   4.3. **Ontology URLs**: one URL per line, without `#` comments on the same line. A release is reproducible only with dated URLs, for example (the releases of PharmaLinkDB version 3):
   ```ini
   [ONTOLOGIES]
   doid_url  = http://purl.obolibrary.org/obo/doid/releases/2026-06-30/doid.owl
   hpo_url   = http://purl.obolibrary.org/obo/hp/releases/2026-06-23/hp.owl
   chebi_url = http://purl.obolibrary.org/obo/chebi/253/chebi_lite.owl
   ordo_url  = https://www.orphadata.com/data/ontologies/ordo/last_version/ORDO_en_4.9.owl
   ordo_name = ordo
   ```
   Undated OBO Foundry URLs (`http://purl.obolibrary.org/obo/doid.owl`) resolve to the latest release. For an older ORDO release, use a file from `.../ordo/previous_versions/` (zipped files are unzipped automatically). Keep **one** file per ontology in `NER/ontologies/data/sources/`: the export reads the labels from there and stops if it finds two releases of the same ontology.

5. **DailyMed update dates**, in `jsonify/jsonify.ini`: one line per monthly update folder (lower case) with its download date, recorded with each label:
   ```ini
   [dailymed_updates]
   dm_spl_monthly_update_apr2026 = 2026-07-24
   ```
   Put comments on their own line: a comment after a value becomes part of the value.

## Usage Guide

### Airflow mode

1. Build and run the containers:
   ```bash
   ./docker.sh            # clean start (removes volumes, including Neo4j data)
   ./docker.sh --keep     # keep the volumes
   ```

2. Open Airflow at <http://localhost:8080> (default user `admin`, password `admin`). All DAGs start paused: switch them on before triggering.

3. Activate and trigger a DAG:
   - `data_acquisition_dag`: download, unzip and extraction
   - `converter_dag`: conversion to JSON only
   - `ner_dag`: NER on the converted JSON
   - `neo4j_dag`: graph construction (clears Neo4j before loading)
   - `graph_export_dag`: CSV export
   - `medjsonify_dag`: the complete pipeline

4. Open the Neo4j Browser at <http://localhost:7474> (user `neo4j`, password `testpassword`).

### Standalone mode

Runs the same task functions in a light image without Airflow. Every command is run from the main folder:

```bash
bash standalone/run_medjsonify.sh --list              # build the image, list the tasks
bash standalone/run_medjsonify.sh                     # whole pipeline
bash standalone/run_medjsonify.sh --step convert      # one step
bash standalone/run_medjsonify.sh --from extract      # from a step to the end (skips download and unzip)
bash standalone/run_medjsonify.sh --from export       # only the export, from the graph already in Neo4j
bash standalone/run_medjsonify.sh --shell 'ls NER/ontologies/data'   # any command in the container
```

Steps: `download → unzip → extract → convert → stats → ontologies → vocabulary → preprocess → ner → validate → graph → export`.
After changing the code, `requirements.txt` or the Dockerfile, rebuild with `--rebuild`; `--clean` empties the data folders and state files first.
The runner works on the folder that contains its `standalone/` folder (printed as `Folder:`), unless the `MEDJSONIFY` environment variable is set.
See [`standalone/README.md`](standalone/README.md) for all options.

## Pipeline Workflow

1. **Data acquisition**: download the monthly files (DailyMed, Purple Book, Orange Book) and extract the archives into `upload/downloads/<update>/prescription/…`, with `filename.txt` listing the updates.
2. **Extraction**: for each label (SPL set identifier) over all updates, keep the highest version, then the latest effective time, then the newest update; copy it to `jsonify/input/xml_files/<update>/` and write `selected_labels.csv`.
3. **Conversion**: jsonifyer converts each source to JSON; DailyMed records keep `setId`, `versionNumber`, `effectiveTime`, the update and its download date. Purple Book rows are deduplicated by proper name and Orange Book rows by active ingredient; the Purple Book file is reduced to its full product list first. A conversion report is written to `jsonify/output/stats/`.
4. **Ontologies and vocabulary**: download and process the ontologies listed in `bioner.ini` and the DrugBank vocabulary; build `hpo_phenotypes.txt` and `disease_equivalences.tsv`.
5. **Preprocessing**: expand abbreviations (case-sensitive), remove negated statements and at-risk populations from indications, and map organism names to infections.
6. **NER and linking**: link active ingredients to DrugBank/ChEBI (combination products split into their ingredients) and diseases to DO, Orphanet and HPO.
7. **Validation**: report, per folder, how many records have drug and disease links.
8. **Graph construction**: clear Neo4j, then load it with uniqueness constraints; map Orphanet/HPO diseases to DO; normalize routes; take approval years from the FDA application; record the source labels of each relation; remove generic terms, non-disease terms and ambiguous short mentions (ontology cleanup).
9. **Export**: write the six files of [Output Files](#output-files).

## Output Files

`database/output/` (UTF-8, comma-separated, header row, Unix line endings):

| File | Columns | Content |
|---|---|---|
| `indicated.csv` | `drug:code,disease:code` | Drug–disease pairs of `has_indication` |
| `contraindicated.csv` | `drug:code,disease:code` | Drug–disease pairs of `has_contraindication` |
| `indicated_provenance.csv`, `contraindicated_provenance.csv` | `drug_code,disease_code,set_id,document_id,version,effective_time,source_update` | One row per pair and source label |
| `drugs.csv` | `code,name,label_name,approval_year,approved_before_1982,routes` | `name`: DrugBank common name, or ChEBI label; `label_name`: substance name in a source label |
| `diseases.csv` | `code,name,matched_text` | `name`: ontology label; `matched_text`: label text linked to the term |

Rules applied at export:
- ChEBI salt or solvate forms of a drug that has a DrugBank entry are merged into the DrugBank drug (`DRUG_CANONICAL_IDS` in `knowledge_graph.py`).
- **Contraindication veto**: a pair that is both indicated and contraindicated is kept in `contraindicated.csv` only (applied again after the merge).
- Excluded terms (`EXCLUDED_DISEASE_IDS`: ontology roots, generic terms, gene and protein classes, ordinary words) do not appear.
- Every pair in a clinical file has at least one row in its provenance file, and the drug and disease tables contain exactly the identifiers of the clinical files.

Identifier forms: `DB00182` (DrugBank), `CHEBI:2679`, `DOID:9352`, `HP:0000752`, `Orphanet_537`.

## Test Sample

`sample/` holds 50 DailyMed labels, 375 Orange Book rows and 64 Purple Book rows that run through the whole pipeline in about 15 minutes, with the expected outputs (`sample/expected_v3.2/`). Use it to check an installation or a code change, in a fresh copy (the graph step clears Neo4j). Instructions and expected values: [`sample/README.md`](sample/README.md); step by step: [`sample/BUILDING_THE_SAMPLE.md`](sample/BUILDING_THE_SAMPLE.md).

Before committing a change to the NER code, run the sample and compare `NER/data/stats/ner_metrics_*.json` with `sample/expected_v3.2/`: a run can finish without errors and still lose most disease entities.

## Reproducing a Release

### PharmaLinkDB version 3 (DailyMed April–June 2026)

1. Code: tag `v3.2.0`.
2. Inputs: the DailyMed monthly update files of April, May and June 2026 (prescription labels), unzipped in `upload/downloads/` with `filename.txt`; the Orange Book and Purple Book June 2026 files in `jsonify/input/txt_files/` and `csv_files/`; their download dates in `[dailymed_updates]`.
3. Ontologies: the dated URLs of [Setup](#setup) 4.3 (DO 2026-06-30, HPO 2026-06-23, ORDO 4.9, ChEBI Lite 253) and DrugBank vocabulary 5.1.13.
4. Run:
   ```bash
   bash standalone/run_medjsonify.sh --rebuild --clean --from extract
   ```
5. Compare `database/output/` with the deposited files; the checksums of all inputs are listed in the release's `manifest.json`.

### Earlier paper (May 2025 data)

The counts, tables and figures of the 2025 paper come from one run of the earlier pipeline on the May 2025 data; use the code of that time (see the Git history). Queries and charts:

- **Cypher queries** for every table, figure and use case, with the values they return on the released graph: [`standalone/dataflow_queries.md`](standalone/dataflow_queries.md).
- **Charts** drawn with Python (approval years, routes, drug degrees, posaconazole): `figures/`.
- **Design decisions** taken from the results, with their effect on the numbers: [`DECISIONS.md`](DECISIONS.md).

Further analyses:

```bash
# Entity and relation counts per stage (S2–S4)
bash standalone/run_medjsonify.sh --shell 'python3 /opt/airflow/dags/database/dataflow_stats.py NER/data/entities --out-dir NER/data/stats'

# Validation against Hetionet
bash standalone/run_medjsonify.sh --shell 'python3 /opt/airflow/dags/database/compare_benchmarks.py evaluate --indicated /opt/airflow/dags/database/output/indicated.csv --obo /opt/airflow/dags/database/benchmarks/doid.obo --hetionet-pairs /opt/airflow/dags/database/benchmarks/hetionet_indicated.csv --out /opt/airflow/dags/database/benchmarks/results'

# Python vs XSLT conversion on the same labels
bash standalone/run_medjsonify.sh --shell 'python3 /opt/airflow/dags/jsonify/xml_strategy_comparison.py /opt/airflow/dags/jsonify/input/xml_files --xslt /opt/airflow/dags/jsonify/spl_to_json.xsl --out /opt/airflow/dags/jsonify/output/stats'
```

Before a clean run, empty the "already converted" lists (`jsonify/data/*_processed.txt`, or `--clean`); otherwise jsonifyer skips records it has seen and numbers the new ones from `record_1`, overwriting existing output files.

## Troubleshooting

#### 1. Ontology processing fails

**Symptom**: `ERROR: Missing script: process_ontology.sh`

```bash
chmod +x NER/ontologies/scripts/*.sh
# Airflow mode:
docker-compose exec airflow chmod +x /opt/airflow/dags/NER/ontologies/scripts/*.sh
```

#### 2. Entity extraction returns nothing

**Symptom**: `No entities found` for known terms, `0 processed` in the NER log, or a run that finishes with very few disease entities.

```bash
ls -lh NER/ontologies/data/*_links.tsv NER/ontologies/data/*_version.txt
head NER/ontologies/data/doid_word1.txt
./NER/ontologies/scripts/extract_entities.sh "diabetes" doid ./NER/ontologies/data
```

- Process the missing ontology again (standalone: `--step ontologies --force-ontologies`).
- Check that the lexicon name matches (`doid`, not `do`).
- If the script finds the terms but the run does not, the problem is in the Python code: compare `ner_metrics_*.json` with the test sample and check `git diff` of `NER/`.

#### 3. DrugBank matching fails

**Symptom**: no `drugbank_id` in the output.

```python
from NER.ner_drugbank import load_drugbank_data, create_vocabulary
drugbank = load_drugbank_data('NER/data/drugbank_vocabulary.csv')
vocab = create_vocabulary(drugbank)
print(len(vocab), list(vocab)[:10])
```

- Download the vocabulary again (`download_vocabulary_task`).
- The `match` field of each drug shows how it was linked (`unii`, `exact`, `exact_parent`, `fuzzy`); fuzzy matching uses Jaro–Winkler ≥ 0.88.

#### 4. Extraction stops: XML files directly in `xml_files`

**Symptom**: `RuntimeError: … XML files directly in …/jsonify/input/xml_files … Remove them first`

Labels must be in the download layout (`upload/downloads/<update>/prescription/…`); loose XML files in `jsonify/input/xml_files/` come from an older, flat copy. Empty the folder and run the extraction again. For a folder of flat SPL files, use `sample/flat_to_downloads.py`.

#### 5. Export stops: ontology file

**Symptom**: `RuntimeError: expected one *_doid.owl in …/sources` or `… without an ontology label`

Keep exactly one release per ontology in `NER/ontologies/data/sources/`, the one used for NER.

#### 6. Neo4j connection refused

**Symptom**: `ServiceUnavailable: Unable to retrieve routing information`

```bash
docker-compose ps neo4j
docker-compose restart neo4j
docker-compose logs neo4j
```

#### 7. Import errors

**Symptom**: `ModuleNotFoundError: No module named 'NER'` (Airflow), or `ModuleNotFoundError: No module named 'requests'` (standalone).

- Airflow: `PYTHONPATH` in `docker-compose.yml` must include `/opt/airflow/dags`.
- Standalone: add the package to `standalone/requirements-extra.txt`, then `bash standalone/run_medjsonify.sh --rebuild --check`.

#### 8. The Neo4j Browser does not show the whole graph

Raise the display limits before drawing a large subnetwork:

```
:config initialNodeDisplay: 5000
:config maxNeighbours: 5000
:config maxRows: 5000
```

The graph step clears Neo4j before loading; if you load by other means, empty the graph first (`MATCH (n) DETACH DELETE n;`): `MERGE` never removes old nodes.

#### 9. Permission errors on files written by the containers

Files written by the containers may belong to another user or group (`root`). Reading is not affected; to edit them, `sudo chown -R $USER <folder>`. A container cannot write files you copied with `cp -a` unless they are writable (`chmod -R a+w <folder>`).

### Performance

- **Parallelism**: `max_workers` in `ner_entities_batch.py` (default 4).
- **Memory**: lower `splitedSize` in `[SAMPLE]` of `bioner.ini`, or remove ontologies from `active_lexicons`.

## Appendix

### Ontology URLs

| Ontology | Latest release | PharmaLinkDB v3 | Size |
|---|---|---|---|
| DOID | http://purl.obolibrary.org/obo/doid.owl | `https://raw.githubusercontent.com/DiseaseOntology/HumanDiseaseOntology/v2026-06-30/src/ontology/doid.owl` | ~40 MB |
| ChEBI (lite) | http://purl.obolibrary.org/obo/chebi/chebi_lite.owl | `https://ftp.ebi.ac.uk/pub/databases/chebi/archive/rel253/ontology/chebi_lite.owl` | ~200 MB |
| HPO | http://purl.obolibrary.org/obo/hp.owl | `https://github.com/obophenotype/human-phenotype-ontology/releases/download/v2026-06-23/hp.owl` | ~50 MB |
| ORDO | https://www.orphadata.com/data/ontologies/ordo/last_version/ | `ORDO_en_4.9.owl` | ~100 MB |

### `process_ontology.sh`

```bash
./process_ontology.sh <ontology_file> [output_dir]
./process_ontology.sh doid.owl data/
```

- `MIN_ENTITY_SIZE_ALPHA=3`: minimum alphabetic characters
- `MAX_ENTITY_SIZE_DIGIT=5`: maximum consecutive digits
- `REMOVE_OBSOLETE=1`: remove obsolete concepts
- Writes `<name>_version.txt` (version, checksum, processing date)

### `extract_entities.sh`

```bash
./extract_entities.sh [--no-uri] <text> <lexicon_name> [data_dir]
./extract_entities.sh 'diabetes mellitus' doid data/
DEBUG=1 ./extract_entities.sh 'test' doid data/
```

- `USE_STOPWORDS=1`, `MIN_WORD_LENGTH=3`, `DEBUG=0`
- Output: start, end, entity, URI (tab-separated); safe to run in parallel.
- The recogniser is adapted from MER (Couto and Lamurias, 2018).

## License

This project is licensed under the MIT License; see the LICENSE file.

## How to Cite

If you use MedJsonify in your research, please cite:

```bibtex
@inproceedings{11216837,
   author   = {Pereira, Ana Carolina and Pato, Matilde and Datia, Nuno},
   booktitle= {2025 29th International Conference Information Visualisation (IV)}, 
   title    = {Mapping Drug Interactions and Therapeutic Clusters through Knowledge Graph Visualization}, 
   pages    = {389-395},
   year     = {2025},
   doi      = {10.1109/IV68685.2025.00074}
}

@software{pereira2026medjsonify_code,
  author    = {Pereira, Ana Carolina and Pato, Matilde and Datia, Nuno},
  title     = {{MedJsonify}: a pipeline for extracting drug indications and contraindications from {DailyMed} labels},
  version   = {3.2.0},
  year      = {2026},
  publisher = {Zenodo},
  doi       = {10.5281/zenodo.25065065},
  url       = {https://github.com/matpato/MedJsonify},
  note      = {Git tag v3.2.0, commit d146220b89579602edd033442f9c420e4f3a89ab}
}
```

The drug–disease pairs produced by MedJsonify are released on Zenodo as the PharmaLinkDB dataset: <10.5281/zenodo.21691876>.


---

<div align="center">
  <p>Developed by Carolina Pereira as part of the Workflow System for Data Integration's Project.</p>
</div>

---

*Last updated: December 10, 2026 (v3.2)*