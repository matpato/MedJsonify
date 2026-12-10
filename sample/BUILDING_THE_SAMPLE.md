# Running the test sample and publishing new expected outputs — step by step

How to run the sample in a temporary copy, check it, and publish its outputs on GitHub as a new expected folder,
without uploading any full data. Written for v3.2 (December 2026); replaces the v2 procedure.

| Name | What it is |
|---|---|
| `MedJsonify/` | the repository: code + `sample/`; you commit and push **only from here** |
| `MedJsonify_sample/` | temporary copy, only to run the sample; never commit from it; deleted at the end |
| `expected_vX/` | the new expected folder (e.g. `expected_v3.2`) |

Both folders sit **side by side** in the same parent folder, never one inside the other. Run every command from the
folder named in the step, and check with `pwd`.

---

## 0. Before you start (in `MedJsonify/`)

```bash
cd MedJsonify
git status          # nothing unexpected
git pull
```

The code must be the code you want to test, committed. If the server has changes that are not on GitHub, bring them
first (server: `git diff > changes.patch`; list new files with `git ls-files --others --exclude-standard`; Mac:
`git apply changes.patch`, copy the new files, commit). No commits on the server.

`NER/bioner.ini` must point to the pinned ontology releases of the version you test. After a run, the
`*_version.txt` files record which releases were used.

### Keep data out of Git (once)

`.gitignore` must exclude the data folders (`jsonify/input/**`, `jsonify/output/**`, `jsonify/data/*_processed.txt`,
`jsonify/stats/`, `NER/data/entities/**`, `NER/data/preprocessing/**`, `NER/data/stats/`,
`NER/data/drugbank_vocabulary.csv`, `NER/ontologies/data/**`, `database/output/**`, `logs/`), keep their `.gitkeep`
files, and ignore Python bytecode (`__pycache__/`, `*.py[cod]`). `sample/` is **not** ignored. Files already
tracked are not affected by `.gitignore`: `git rm -r --cached <folder>` (the files stay on disk).

---

## 1. Make the copy (from the parent folder)

```bash
cd ..
pwd; ls -d MedJsonify                       # you are in the parent folder
rm -rf MedJsonify_sample                    # no leftovers from an earlier attempt
rsync -a --exclude '.git/' --exclude 'upload/downloads/' --exclude 'jsonify/input/' --exclude 'jsonify/output/' \
      --exclude 'jsonify/data/' --exclude 'jsonify/stats/' --exclude 'NER/data/' --exclude 'database/output/' \
      --exclude 'logs/' --exclude '__pycache__/' MedJsonify/ MedJsonify_sample/
mkdir -p MedJsonify_sample/upload/downloads MedJsonify_sample/jsonify/input/xml_files MedJsonify_sample/jsonify/data MedJsonify_sample/NER/data MedJsonify_sample/NER/ontologies/data MedJsonify_sample/database/output
```

(A `git clone` into `MedJsonify_sample` works too, if GitHub already has the code.)

## 2. Inputs into the copy (from the parent folder)

```bash
python3 MedJsonify/sample/flat_to_downloads.py --xml MedJsonify/sample/input/xml_files \
        --out MedJsonify_sample/upload/downloads --update dm_spl_sample_jun2026     # 50 files + filename.txt
cp -r MedJsonify/sample/input/txt_files MedJsonify/sample/input/csv_files MedJsonify_sample/jsonify/input/
cp -r MedJsonify/NER/ontologies/data/* MedJsonify_sample/NER/ontologies/data/
cp MedJsonify/NER/data/drugbank_vocabulary.csv MedJsonify_sample/NER/data/
ls MedJsonify_sample/upload/downloads/              # dm_spl_sample_jun2026  filename.txt
ls MedJsonify_sample/jsonify/input/                 # csv_files  txt_files  xml_files (EMPTY)
ls MedJsonify_sample/NER/ontologies/data/sources/   # exactly ONE file each for DO, HPO, ORDO, ChEBI Lite
cat MedJsonify_sample/NER/ontologies/data/*_version.txt
```

- Do **not** copy `sample/input/*`: it contains `xml_files/`, and loose XML files in `jsonify/input/xml_files/`
  stop the extraction.
- Copying the ontologies and the vocabulary keeps the same versions as your installation and avoids downloads.
  Two releases of one ontology in `sources/`: move the older one out of the copy (the export stops on purpose).
- In `MedJsonify_sample/jsonify/jsonify.ini`, `[dailymed_updates]`: `dm_spl_sample_jun2026 = 2026-12-02`.
  Comments on their own line (an inline comment becomes part of the value).

## 3. Run (in `MedJsonify_sample/`)

```bash
cd MedJsonify_sample; pwd                   # …/MedJsonify_sample, not nested
echo "MEDJSONIFY=$MEDJSONIFY"               # must be empty, otherwise the runner uses that folder
bash standalone/run_medjsonify.sh --rebuild --clean --from extract 2>&1 | tee sample_run.log
grep -m1 "Folder:" sample_run.log           # must be …/MedJsonify_sample
grep -E "Wrote|drugs.csv|diseases.csv|Veto|cleared|failed|Traceback|ERROR" sample_run.log | tail -20
```

- `--from extract` runs extraction, conversion, ontologies, vocabulary, preprocessing, NER, graph and export; it skips
  the download and unzip steps. The graph step **clears Neo4j**: run it only where Neo4j holds no other graph.
- To stop a run: Ctrl+C, then `docker ps` and `docker stop <ID>`.

## 4. Check (in `MedJsonify_sample/`)

### 4.1 NER against the reference
```bash
python3 - <<'EOF'
import json, glob
for f in sorted(glob.glob("../MedJsonify/sample/expected_v3.2/ner_metrics_*.json")) + sorted(glob.glob("NER/data/stats/ner_metrics_*.json"))[-1:]:
    m = json.load(open(f)); s, e = m["summary"], m["details"]["entity_counts"]
    print(f.split("/")[-1], "| ind", e["indications"], "| CI", e["contraindications"],
          "| pairs", s["drug_disease_indications"], s["drug_disease_contraindications"], "| s", round(s["wall_clock_seconds"]))
EOF
```
Large drops in disease entities = stop: a run can finish with 0 errors and still lose almost all diseases
(10 Dec 2026: a misplaced NER change gave 3 / 0 pairs instead of 437 / 81).

### 4.2 Export files
```bash
cd database/output
head -1 indicated.csv contraindicated.csv   # drug:code,disease:code
head -2 drugs.csv diseases.csv
python3 - <<'EOF'
import csv
p = lambda f: {tuple(r[:2]) for r in list(csv.reader(open(f)))[1:]}
i, c = p("indicated.csv"), p("contraindicated.csv")
pi = {(r["drug_code"], r["disease_code"]) for r in csv.DictReader(open("indicated_provenance.csv"))}
pc = {(r["drug_code"], r["disease_code"]) for r in csv.DictReader(open("contraindicated_provenance.csv"))}
d = {r["code"] for r in csv.DictReader(open("drugs.csv"))}; s = {r["code"] for r in csv.DictReader(open("diseases.csv"))}
print("pairs", len(i), len(c), "| both", len(i & c), "| prov=pairs", pi == i, pc == c,
      "| drugs", d == {x for x, _ in i | c}, "| diseases", s == {y for _, y in i | c})
EOF
cd ../..
```
Expected: both 0; four `True`.

### 4.3 Against the previous expected folder
```bash
E=../MedJsonify/sample/expected_v3.2
for f in indicated contraindicated; do
  echo "== $f: only new | only expected"
  comm -3 <(tail -n +2 database/output/$f.csv | tr -d '\r' | sort) <(tail -n +2 $E/$f.csv | tr -d '\r' | sort)
done
```
Use `tr -d '\r'` when comparing with older folders (v3.0 files had CRLF line endings), and skip their header only
if they have one. Every difference needs a reason: a code change you made, or different ontology releases
(compare the `*_version.txt` files).

## 5. Copy the outputs into a new expected folder (from the parent folder)

```bash
cd ..
E=MedJsonify/sample/expected_vX; mkdir -p $E
cp MedJsonify_sample/database/output/*.csv $E/
cp MedJsonify_sample/jsonify/input/xml_files/selected_labels.csv $E/
cp MedJsonify_sample/NER/ontologies/data/metadata.json MedJsonify_sample/NER/ontologies/data/*_version.txt $E/
cp MedJsonify_sample/NER/data/stats/dataflow_s2_s4.* MedJsonify_sample/NER/data/stats/ner_metrics_*.json $E/
cp MedJsonify_sample/jsonify/output/stats/conversion_results_* $E/
ls $E
```
Only files of the accepted run: delete stats of failed runs in the copy first. Older expected folders stay
unchanged. Update `sample/README.md`: the new folder, its code version and ontology releases, its counts, and the
differences from the previous folder.

## 6. Commit and push (in `MedJsonify/` only)

```bash
cd MedJsonify
git add sample/expected_vX sample/README.md        # by name, not git add -A
git status --short                                 # nothing from jsonify/, NER/data/, database/output/, no .owl, no vocabulary
git commit -m "sample: expected outputs of vX"
git push
```
Tag the release only after the sample passes (`git tag vX && git push --tags`; check existing tags with
`git tag --list`).

## 7. Clean up

```bash
cd ..
rm -rf MedJsonify_sample
```

---

## Common problems

| Message / symptom | Cause | Fix |
|---|---|---|
| `rsync: … MedJsonify/: No such file` | not in the parent folder, or the folder has another name | `cd` to the parent; check `ls` |
| folders not where expected, odd results | `MedJsonify_sample/MedJsonify_sample` created by `cd`/`mkdir` from inside the copy | check `pwd`; delete the nested folder |
| `RuntimeError: … XML files directly in …/jsonify/input/xml_files … Remove them first` | flat XML files in `xml_files/` | `rm -rf jsonify/input/xml_files && mkdir -p jsonify/input/xml_files` in the copy |
| `RuntimeError: expected one *_doid.owl …` | two releases of an ontology in `NER/ontologies/data/sources/` | keep only the release you test |
| `PermissionError` when a container writes a copied file | the container user cannot write files copied with `cp -a` | `chmod -R a+w <copy>` |
| `zsh: no matches found: …/*` | glob on an empty folder | harmless; or `rm -rf dir && mkdir -p dir` |
| run finishes, but very few pairs | broken NER code | compare `ner_metrics_*.json` (4.1); `git diff` of `NER/` |
| `comm`/`diff` shows the same pair in both columns | CRLF vs LF line endings | `tr -d '\r'` |
| `__pycache__` in `git status` | not ignored | `.gitignore`: `__pycache__/`, `*.py[cod]` |
| `fatal: pathspec … did not match any files` | folder not tracked | nothing to untrack |
| old records overwritten | jsonifyer's "already converted" lists | always a fresh copy; `--clean` |