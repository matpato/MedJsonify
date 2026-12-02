# Building and publishing a test sample — step by step

How to make a test sample from a folder that holds the full data, run it in a separate copy, and publish it on GitHub without uploading the full data.

Names used below (change them to yours):

| Name | What it is |
|---|---|
| `MedJsonify_v2.0/` | main folder: code + full data; you commit and push from here |
| `MedJsonify_sample/` | temporary copy, only to run the sample; never push from it |
| `2025-05-01` | run date passed to the pipeline |

Both folders sit **side by side** in the same parent folder, never one inside the other.

---

## 0. Before you start

```bash
cd MedJsonify_v2.0
git status          # nothing unexpected staged
git pull            # local copy up to date with GitHub
```

The full data stays in `MedJsonify_v2.0` for the whole procedure: the sample is **copied** from it, never moved.

---

## 1. Keep data out of Git (once)

### 1.1 `.gitignore`

At the end of `MedJsonify_v2.0/.gitignore`:

```
# Input and output data (kept locally, not on GitHub)
**/jsonify/input/**
!**/jsonify/input/**/
!**/jsonify/input/**/.gitkeep
**/jsonify/output/**
!**/jsonify/output/**/
!**/jsonify/output/**/.gitkeep
**/jsonify/data/*_processed.txt
**/jsonify/stats/

# NER data and ontologies
**/NER/data/entities/**
!**/NER/data/entities/**/
!**/NER/data/entities/**/.gitkeep
**/NER/data/preprocessing/**
!**/NER/data/preprocessing/**/
!**/NER/data/preprocessing/**/.gitkeep
**/NER/data/stats/
**/NER/data/drugbank_vocabulary.csv
**/NER/ontologies/data/**
!**/NER/ontologies/data/**/
!**/NER/ontologies/data/**/.gitkeep

# Graph exports and benchmark results
**/database/output/**
!**/database/output/**/
!**/database/output/**/.gitkeep
**/database/benchmarks/results/
**/database/benchmarks/doid.obo

# Logs
logs/
```

The `sample/` folder is **not** ignored: it is meant to be on GitHub.

### 1.2 `.gitkeep` files

Git does not store empty folders. A `.gitkeep` (an empty file) keeps each data folder in the repository, so a clone has the folders the pipeline writes to:

```bash
for d in jsonify/input/xml_files jsonify/input/txt_files jsonify/input/csv_files \
         jsonify/output/xml_files jsonify/output/txt_files jsonify/output/csv_files \
         jsonify/data \
         NER/data/entities/xml_files NER/data/entities/txt_files NER/data/entities/csv_files \
         NER/data/preprocessing/xml_files NER/data/preprocessing/txt_files NER/data/preprocessing/csv_files \
         NER/ontologies/data database/output; do
  mkdir -p "$d" && touch "$d/.gitkeep"
done
```

### 1.3 Data already tracked by Git

`.gitignore` does not affect files Git already tracks. If `git status` still lists data files, stop tracking them (the files stay on your computer):

```bash
git rm -r --cached jsonify/input jsonify/output        # repeat for any other data folder
```

"did not match any files" = that folder was not tracked; go on.

---

## 2. Build the sample (in `MedJsonify_v2.0`)

```bash
cd MedJsonify_v2.0
mkdir -p sample
# sample/make_sample.py must be in this folder
python3 sample/make_sample.py --input jsonify/input --out sample/input --dry-run   # look first
python3 sample/make_sample.py --input jsonify/input --out sample/input
cat sample/SAMPLE_CONTENTS.md
```

- Copies, does not move: `jsonify/input/` keeps the full data.
- `--per-drug 2` gives a smaller sample (default 3 labels per drug).
- `SAMPLE_CONTENTS.md` lists the chosen labels and rows, and any drug without a label.

Result:

```
sample/
├── make_sample.py
├── SAMPLE_CONTENTS.md
└── input/
    ├── xml_files/
    ├── txt_files/products.txt
    └── csv_files/<purple book>.csv
```

---

## 3. Make the copy to run it in (outside `MedJsonify_v2.0`)

```bash
cd ..                                   # parent folder: `ls` shows MedJsonify_v2.0
git clone https://github.com/matpato/MedJsonify.git MedJsonify_sample
```

If GitHub does not have the latest code yet, push it first (section 6), or copy the folder without data instead of cloning:

```bash
rsync -a --exclude '.git/' --exclude 'jsonify/input/' --exclude 'jsonify/output/' \
      --exclude 'NER/data/' --exclude 'database/output/' --exclude 'logs/' \
      MedJsonify_v2.0/ MedJsonify_sample/
```

### 3.1 Create the folders a clone lacks

```bash
mkdir -p MedJsonify_sample/jsonify/input MedJsonify_sample/jsonify/data \
         MedJsonify_sample/NER/data MedJsonify_sample/NER/ontologies/data
```

### 3.2 Copy the sample, ontologies, vocabulary and settings

```bash
cp -r MedJsonify_v2.0/sample/input/* MedJsonify_sample/jsonify/input/
cp -r MedJsonify_v2.0/NER/ontologies/data/* MedJsonify_sample/NER/ontologies/data/
cp MedJsonify_v2.0/NER/data/drugbank_vocabulary.csv MedJsonify_sample/NER/data/
cp MedJsonify_v2.0/NER/bioner.ini MedJsonify_sample/NER/
```

Copying the ontologies and vocabulary keeps the **same versions** as the full run and avoids downloading them. Check:

```bash
ls MedJsonify_sample/jsonify/input/*
ls MedJsonify_sample/NER/ontologies/data/*_version.txt
```

---

## 4. Run the sample (in `MedJsonify_sample`)

```bash
cd MedJsonify_sample
bash standalone/run_medjsonify.sh --step convert --ds 2025-05-01
bash standalone/run_medjsonify.sh --step preprocess --ds 2025-05-01
bash standalone/run_medjsonify.sh --step ner --ds 2025-05-01
bash standalone/run_medjsonify.sh --step validate --ds 2025-05-01
bash standalone/run_medjsonify.sh --shell 'python3 /opt/airflow/dags/database/dataflow_stats.py NER/data/entities --out-dir NER/data/stats'
```

Results:

```bash
cat jsonify/output/stats/conversion_results_*.txt
cat NER/data/stats/dataflow_s2_s4.txt
```

- **Do not run `--step graph`**: both folders use the same Neo4j container, and the sample would be loaded into the full graph.
- The ontologies and vocabulary steps are skipped because they were copied in 3.2.
- "No such file or directory" for a folder → `mkdir -p` that folder here, and add a `.gitkeep` for it in `MedJsonify_v2.0` (1.2).

---

## 5. Copy the results back to `MedJsonify_v2.0`

```bash
cd ..
mkdir -p MedJsonify_v2.0/sample/expected
cp MedJsonify_sample/jsonify/output/stats/conversion_results_* MedJsonify_v2.0/sample/expected/
cp MedJsonify_sample/NER/data/stats/dataflow_s2_s4.*             MedJsonify_v2.0/sample/expected/
cp -r MedJsonify_sample/NER/data/entities                        MedJsonify_v2.0/sample/expected/entities
cp MedJsonify_sample/NER/ontologies/data/*_version.txt           MedJsonify_v2.0/sample/expected/
```

Then write (or update) `MedJsonify_v2.0/sample/README.md` with the two tables printed in step 4.

---

## 6. Commit and push (from `MedJsonify_v2.0` only)

```bash
cd MedJsonify_v2.0
git add -A
git status --short
```

Check the list before committing:

| Should appear | Should NOT appear |
|---|---|
| `sample/...` (script, contents, input, expected, README) | `jsonify/input/...` other than `.gitkeep` |
| `.gitkeep` files | `jsonify/output/...`, `NER/data/...` other than `.gitkeep` |
| code and documentation you changed | `NER/ontologies/data/*.owl`, `*.tsv` |
| `.gitignore` | `drugbank_vocabulary.csv`, `logs/` |

Something wrong → `git reset` (unstages only, deletes nothing), fix `.gitignore`, `git add -A` again.

```bash
git commit -m "Add test sample with expected results"
git push
```

On GitHub: `sample/` is there, `jsonify/input/` holds only `.gitkeep` files.

---

## 7. Clean up

```bash
cd ..
rm -rf MedJsonify_sample
```

---

## Common problems

| Message | Cause | Fix |
|---|---|---|
| `cp: ... Not a directory` | Destination folder missing in the copy | `mkdir -p` it (3.1) |
| `FileNotFoundError: .../jsonify/data/xml_processed.txt` | `jsonify/data/` missing | `mkdir -p jsonify/data`; add `jsonify/data/.gitkeep` in the main folder |
| `conversion_results_*.txt: No such file` | Stats are in `jsonify/output/stats/` | `cat jsonify/output/stats/conversion_results_*.txt` |
| `zsh: no matches found: *.py` | zsh expands the pattern | Quote it: `'*.py'` |
| `fatal: pathspec ... did not match any files` | Folder not tracked by Git | Nothing to untrack; go on |
| Data files in `git status` after editing `.gitignore` | Staged before the rule, or already tracked | `git reset`, or `git rm -r --cached <folder>` (1.3) |
| Old `record_N` files overwritten | jsonifyer's "already converted" lists | Run the sample only in a fresh copy; empty `jsonify/data/*_processed.txt` before a clean run |
