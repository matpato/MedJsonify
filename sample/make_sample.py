###############################################################################
#                                                                             #
# @file: make_sample.py                                                       #
# @description: Build the MedJsonify test sample                              #
# @date: December 2026                                                        #
# @version: 3.1                                                               #
#                                                                             #
# DailyMed: labels of the paper drugs (active ingredients or title) and       #
# labels with several versions, and v3.2 export cases (salt forms, gene      #
# classes); ALL their versions in all updates, in                             #
# the DailyMed download layout. Orange / Purple Book: matching rows.          #
#                                                                             #
###############################################################################

"""
Build the MedJsonify test sample from the full downloads, keeping the DailyMed
layout, so that the WHOLE pipeline (extraction with version selection,
conversion, NER, Neo4j, export) is tested on a small input.

  XML (DailyMed): from each monthly update in --downloads
                  (<update>/prescription/<YYYYMMDD>_<setId>/<documentId>.xml),
                  the labels whose ACTIVE ingredients or title mention one of the
                  paper's drugs (at most --per-drug per drug), plus up to
                  --multi-version labels that occur in more than one update
                  (to test the "latest version" selection). For every chosen
                  setId, ALL its folders in ALL updates are copied (XML only, no
                  images), so the sample keeps the version conflicts of the real data.
                  Also writes <out-downloads>/filename.txt (one line per update).
  TXT (Orange Book products.txt) and CSV (Purple Book): as before, from
                  --input (jsonify/input) to --out-input; the extraction task
                  only touches the sources listed in filename.txt.

    python3 sample/make_sample.py --downloads upload/downloads --out-downloads sample/downloads \
                                  --input jsonify/input --out-input sample/input
    python3 sample/make_sample.py --downloads upload/downloads --dry-run

To run the sample with Airflow: copy sample/downloads/* into upload/downloads/
(after moving the full downloads aside) and sample/input/{txt,csv}_files into
jsonify/input/. A list of what was selected is written to sample/SAMPLE_CONTENTS.md.
"""
from __future__ import annotations

import argparse
import collections
import csv
import os
import re
import shutil
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # repository root
from database.spl_rules import ACTIVE_CLASS_CODES             # noqa: E402
from upload.extract_files import spl_header, update_date        # noqa: E402

# Drugs of the paper: examples, use cases, hubs (lower case, matched as words)
PAPER_DRUGS = [
    'ciprofloxacin',                                  # shortest paths (S5d)
    'posaconazole',                                   # ego network
    'doxycycline', 'minocycline',                     # UC2
    'methylprednisolone', 'hydrocortisone',           # hubs (UC3)
    'prednisone', 'prednisolone',
    'diclofenac', 'ibuprofen', 'indomethacin', 'meloxicam',   # UC1 (NSAIDs)
    'nabumetone', 'naproxen', 'oxaprozin', 'misoprostol',
    'sodium bicarbonate',                             # combination product
    'lidocaine', 'dexamethasone',                     # several routes
]
# Purple Book biologics (licence dates before 1950, a biosimilar family)
PURPLE_BOOK_DRUGS = ['antivenin', 'albumin', 'immune globulin', 'adalimumab']

NS = '{urn:hl7-org:v3}'


def word_pattern(term):
    return re.compile(r'(?<![a-z])' + re.escape(term) + r'(?![a-z])')


def match_terms(text, terms):
    text = (text or '').lower()
    return [t for t in terms if word_pattern(t).search(text)]


# --------------------------------------------------------------------- XML ---

def label_info(path):
    """(drug terms in the ACTIVE ingredients or title, has inactive lactose, active ingredient names)."""
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError:
        return [], False, ''
    t = root.find(f'{NS}title')
    title = ''.join(t.itertext()) if t is not None else ''
    actives, lactose = [], False
    for ing in root.iter(f'{NS}ingredient'):
        code = (ing.get('classCode') or '').upper()
        name = ing.find(f'{NS}ingredientSubstance/{NS}name')
        text = (name.text or '') if name is not None else ''
        if code in ACTIVE_CLASS_CODES and text:
            actives.append(text)
        elif code == 'IACT' and 'lactose' in text.lower():
            lactose = True
    return (match_terms(' '.join(actives), PAPER_DRUGS) or match_terms(title, PAPER_DRUGS)), lactose, ' '.join(actives)


def index_downloads(downloads: Path):
    """{setId: [(update, label folder, xml path, version)]} over all updates."""
    updates = sorted([d for d in downloads.iterdir()
                      if d.is_dir() and (d / 'prescription').is_dir()],
                     key=lambda d: update_date(d.name))
    index = collections.defaultdict(list)
    for upd in updates:
        for xml in sorted((upd / 'prescription').rglob('*.xml')):
            try:
                h = spl_header(xml)
            except ET.ParseError:
                continue
            if h['set_id']:
                index[h['set_id']].append((upd.name, xml.parent, xml, h['version']))
    return [u.name for u in updates], index

# v3.2 export rules: one label each whose ACTIVE ingredient name contains the text
V32_CASES = {
    'clindamycin palmitate': 'ChEBI salt form merged into DB01190; veto after the merge (colitis)',
    'amphetamine aspartate': 'ChEBI salt form merged into DB00182',
    'propylene glycol solvate': 'atorvastatin solvate (ChEBI) merged into DB01076',
    'trametinib dimethyl sulfoxide': 'ChEBI form renamed to DB08911',
    'osimertinib': 'EGFR named in the label: ORDO gene/protein class excluded at export',
}

def select_xml(index, per_drug, multi_version):
    """Chosen setIds with the reason, scanning updates newest first."""
    chosen, per = {}, collections.Counter()
    lactose_done = False
    # newest version of each setId decides the drug terms
    v32_done = set()
    for set_id in sorted(index):
        newest = max(index[set_id], key=lambda r: (r[3] or -1))
        terms, lactose, actives = label_info(newest[2])
        case = next((c for c in V32_CASES if c not in v32_done and c in actives.lower()), None)
        new = [t for t in terms if per[t] < per_drug]
        if case:
            chosen[set_id] = V32_CASES[case]
            v32_done.add(case)
            for t in terms:
                per[t] += 1
        elif new:
            chosen[set_id] = ', '.join(terms)
            for t in terms:
                per[t] += 1
        elif not lactose_done and not terms and lactose:
            chosen[set_id] = 'lactose as inactive ingredient (excipient filter)'
            lactose_done = True
    missing = [c for c in V32_CASES if c not in v32_done]
    if missing:
        print("v3.2 cases without a label in these downloads:", missing)
    # labels present in more than one update / with more than one version
    multi = [s for s in sorted(index) if len(index[s]) > 1 and s not in chosen]
    for s in multi[:multi_version]:
        versions = ', '.join(f"{u} v{v}" for u, _, _, v in index[s])
        chosen[s] = f'several versions ({versions}): tests the latest-version selection'
    return chosen, per


# --------------------------------------------------------------------- TXT ---

def select_txt(path, rows_per_drug):
    """Orange Book products.txt (tilde-delimited, header 'Ingredient~...')."""
    with open(path, encoding='utf-8', errors='replace') as f:
        lines = f.read().splitlines()
    if not lines:
        return [], collections.Counter()
    header, keep, per = lines[0], [lines[0]], collections.Counter()
    cols = header.split('~')
    idx = cols.index('Ingredient') if 'Ingredient' in cols else 0
    for line in lines[1:]:
        fields = line.split('~')
        if len(fields) <= idx:
            continue
        for t in match_terms(fields[idx], PAPER_DRUGS):
            if per[t] < rows_per_drug:
                keep.append(line)
                for t2 in match_terms(fields[idx], PAPER_DRUGS):
                    per[t2] += 1
                break
    return keep, per


# --------------------------------------------------------------------- CSV ---

def select_csv(path, rows_per_drug):
    """Purple Book data file: title lines + last 'N/R/U,' header + matching rows."""
    with open(path, encoding='utf-8-sig', errors='replace') as f:
        lines = f.read().splitlines()
    headers = [i for i, l in enumerate(lines) if l.startswith('N/R/U,')]
    if not headers:
        return [], collections.Counter()
    h = headers[-1]
    keep, per = lines[:min(3, h)] + [lines[h]], collections.Counter()
    while len(keep) < 4:
        keep.insert(0, '')
    cols = next(csv.reader([lines[h]]))
    idx = cols.index('Proper Name') if 'Proper Name' in cols else 4
    for line in lines[h + 1:]:
        if not line.strip(', '):
            continue
        row = next(csv.reader([line]))
        if len(row) <= idx:
            continue
        for t in match_terms(row[idx], PURPLE_BOOK_DRUGS):
            if per[t] < rows_per_drug:
                keep.append(line)
                per[t] += 1
                break
    return keep, per


# -------------------------------------------------------------------- main ---

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--downloads', default='upload/downloads', help='full DailyMed downloads (monthly update folders)')
    ap.add_argument('--out-downloads', default='sample/downloads')
    ap.add_argument('--input', default='jsonify/input', help='full Orange/Purple Book input (txt_files/, csv_files/)')
    ap.add_argument('--out-input', default='sample/input')
    ap.add_argument('--per-drug', type=int, default=3, help='DailyMed labels per drug (default 3)')
    ap.add_argument('--multi-version', type=int, default=5,
                    help='extra labels that occur in several updates (default 5)')
    ap.add_argument('--rows-per-drug', type=int, default=20, help='Orange/Purple Book rows per drug (default 20)')
    ap.add_argument('--dry-run', action='store_true', help='only print what would be copied')
    a = ap.parse_args()

    report = ['# Sample contents', '',
              f'Built by `sample/make_sample.py` from `{a.downloads}` and `{a.input}` '
              f'({a.per_drug} labels per drug, {a.multi_version} multi-version labels, '
              f'{a.rows_per_drug} rows per drug at most).', '']

    # XML (DailyMed), at the downloads level
    downloads = Path(a.downloads)
    if downloads.is_dir():
        updates, index = index_downloads(downloads)
        if not updates:
            sys.exit(f"no <update>/prescription/ folders in {downloads}")
        chosen, per = select_xml(index, a.per_drug, a.multi_version)
        n_files = sum(len(index[s]) for s in chosen)
        report += [f'## DailyMed labels (updates: {", ".join(updates)})', '',
                   f'{len(chosen)} labels (setIds), {n_files} SPL files over all updates.', '',
                   '| setId | Files (update / version) | Why |', '|---|---|---|']
        for s, why in chosen.items():
            files = '; '.join(f'{u} v{v}' for u, _, _, v in index[s])
            report.append(f'| {s} | {files} | {why} |')
        missing = [d for d in PAPER_DRUGS if per[d] == 0]
        if missing:
            report += ['', 'No label found for: ' + ', '.join(missing)]
        report.append('')
        print(f"XML: {len(chosen)} labels, {n_files} files, updates {updates}")
        if not a.dry_run:
            out = Path(a.out_downloads)
            for s in chosen:
                for upd, folder, xml, _ in index[s]:
                    dest = out / upd / 'prescription' / folder.name
                    dest.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(xml, dest / xml.name)          # XML only, no images
            (out / 'filename.txt').write_text(''.join(f'{u}.zip\n' for u in updates), encoding='utf-8')
    else:
        print(f"No downloads folder {downloads}: DailyMed skipped")

    # TXT and CSV, as before
    for sub, fn, label in (('txt_files', select_txt, 'Orange Book'), ('csv_files', select_csv, 'Purple Book')):
        d = os.path.join(a.input, sub)
        if not os.path.isdir(d):
            continue
        for name in sorted(os.listdir(d)):
            ext = '.txt' if sub == 'txt_files' else '.csv'
            if not name.lower().endswith(ext):
                continue
            keep, per = fn(os.path.join(d, name), a.rows_per_drug)
            if not keep:
                continue
            n_rows = len(keep) - (1 if sub == 'txt_files' else 4)
            print(f"{label}: {name}: {n_rows} rows")
            report += [f'## {label} (`{sub}/{name}`)', '', f'{n_rows} rows: ' +
                       ', '.join(f'{t} ({c})' for t, c in sorted(per.items())), '']
            if not a.dry_run:
                os.makedirs(os.path.join(a.out_input, sub), exist_ok=True)
                with open(os.path.join(a.out_input, sub, name), 'w', encoding='utf-8', newline='\n') as f:
                    f.write('\n'.join(keep) + '\n')

    report_path = Path(a.out_downloads).resolve().parent / 'SAMPLE_CONTENTS.md'
    if a.dry_run:
        print('\n'.join(report))
    else:
        report_path.write_text('\n'.join(report) + '\n', encoding='utf-8')
        print(f"Sample written to {a.out_downloads} and {a.out_input}; contents listed in {report_path}")


if __name__ == '__main__':
    sys.exit(main())