###############################################################################
#                                                                             #
# @file: conversion.py                                                        #
# @description: Convert the source files (XML, CSV, TXT) to JSON records      #
# @date: December 2026                                                        #
# @version: 3.0                                                               #
#                                                                             #
# DailyMed SPL (XML): one subfolder per monthly update, newest first; one     #
# record per label (setId); header fields, sections with subsections,         #
# ingredients with class codes; records tagged source_update / retrieved.     #
# Purple Book (CSV) and Orange Book (TXT): one record per product             #
# (purple_book_key / orange_book_key, added as the column "Record Key").      #
# Uses jsonifyer 0.1.11.                                                      #
#                                                                             #
###############################################################################
from __future__ import annotations

import configparser
import json
import os
import re
from datetime import datetime
from pathlib import Path

from jsonifyer import convert_txt, convert_csv, convert_xml


def load_config(config_path=None):
    """Load jsonify configuration.

    Path: the argument, else the JSONIFY_INI environment variable, else the
    Airflow default. This lets the conversion run without Airflow
    (see run_conversion.py)."""
    config = configparser.ConfigParser()
    config_path = config_path or os.environ.get('JSONIFY_INI') or '/opt/airflow/dags/jsonify/jsonify.ini'

    if not os.path.exists(config_path):
        raise FileNotFoundError(f"Configuration file not found: {config_path}")

    config.read(config_path)
    return config


# --------------------------------------------------------------------------- #
# DailyMed SPL extraction settings (unchanged from the version that built v2,
# except the two new header fields setId and versionNumber)
# --------------------------------------------------------------------------- #

SPL_NAMESPACES = {'': 'urn:hl7-org:v3'}

_PRODUCT = './/component/structuredBody/component/section/subject/manufacturedProduct/manufacturedProduct'

SPL_FIELDS = {
    'id': './/id/@root',                              # this label version (document id)
    'setId': './/setId/@root',                        # NEW: the label across versions
    'versionNumber': './/versionNumber/@value',       # NEW: version of this label
    # Document type (e.g. 34391-3 HUMAN PRESCRIPTION DRUG LABEL). The old keys
    # 'code.code' etc. never reached the JSON: parse_xml_to_json ignores
    # attribute fields whose name contains a dot. Names without a dot work.
    'documentType': './/code/@code',
    'documentTypeName': './/code/@displayName',
    'organization': './/author/assignedEntity/representedOrganization/name',
    'name': f'{_PRODUCT}/name',
    'effectiveTime': './/effectiveTime/@value',
    'ingredients.name': f'{_PRODUCT}/ingredient/ingredientSubstance/name',
    # ingredient code and class (ACTIB / IACT ...) come from SPL_PAIRS below;
    # as field_map entries they were ignored by the parser (dotted attribute fields)
    'ingredients.code': f'{_PRODUCT}/ingredient/ingredientSubstance/code/@code',
    'ingredients.class_code': f'{_PRODUCT}/ingredient/@classCode',
    'admin_route': './/consumedIn/substanceAdministration/routeCode/@displayName',
    'approval_id': './/subjectOf/approval/id/@extension',
    'marketing_start': './/subjectOf/marketingAct/effectiveTime/low/@value',
}

# LOINC section codes of the SPL sections to extract.
#   v3:   34067-9 Indications and Usage        34070-3 Contraindications
#         43685-7 Warnings and Precautions     34084-4 Adverse Reactions
#   v3.3 (precaution relation, not yet used by NER): older-format labels have
#         34071-1 Warnings and 42232-9 Precautions instead of 43685-7;
#         34066-1 Boxed Warning; 43684-0 Use in Specific Populations.
# Each section's text includes its subsections, in document order.
SPL_SECTIONS = {
    'indications': '34067-9',
    'contraindications': '34070-3',
    'warningsAndPrecautions': '43685-7',
    'adverseReactions': '34084-4',
    # v3.3
    'warnings': '34071-1',
    'precautions': '42232-9',
    'boxedWarning': '34066-1',
    'specificPopulations': '43684-0',
}

SPL_PAIRS = {
    'ingredients.name': [f'{_PRODUCT}/ingredient', 'ingredientSubstance/name'],
    'ingredients.code': [f'{_PRODUCT}/ingredient', 'ingredientSubstance/code/@code'],
    'ingredients.class_code': [f'{_PRODUCT}/ingredient', '@classCode'],
}


# --------------------------------------------------------------------------- #
# Orange Book / Purple Book: one record per PRODUCT
# Before v3 the key was the ingredient (Orange Book) or the proper name (Purple
# Book), so every product after the first of each ingredient/biologic was
# dropped (sample: 375 -> 47 and 64 -> 12 rows). Now the key is each source's
# own product identifier. jsonifyer deduplicates on one column, so the
# conversion works on a copy of the file with an added column RECORD_KEY.
# --------------------------------------------------------------------------- #

RECORD_KEY = 'Record Key'


def _clean(v) -> str:
    return '' if v is None else str(v).strip()


def orange_book_key(row: dict) -> str | None:
    """Orange Book products.txt: application type + number + product number
    (e.g. 'N|020702|001'), which together identify one product."""
    parts = [_clean(row.get(k)) for k in ('Appl_Type', 'Appl_No', 'Product_No')]
    return '|'.join(parts) if all(parts) else None


def purple_book_key(row: dict) -> str | None:
    """Purple Book: BLA number + product number (e.g. '125057|1'). Rows
    without a product number fall back to BLA number + strength + dosage form
    + presentation, so they are not dropped."""
    bla, product = _clean(row.get('BLA Number')), _clean(row.get('Product Number'))
    if bla and product:
        return f"{bla}|{product}"
    rest = [_clean(row.get(k)) for k in ('Strength', 'Dosage Form', 'Product Presentation')]
    return '|'.join([bla] + rest) if bla and any(rest) else None


def write_keyed_copy(src: Path, dst: Path, delimiter: str, skiprows: int, key_fn) -> tuple:
    """Copy a delimited file adding the RECORD_KEY column (title lines before the
    header are kept as they are). Rows whose key cannot be built get an empty
    key, so jsonifyer counts them as out of scope. Returns (rows, rows_without_key)."""
    import csv as _csv
    text = src.read_text(encoding='utf-8')
    lines = text.splitlines()
    head, body = lines[:skiprows], lines[skiprows:]
    reader = _csv.reader(body, delimiter=delimiter)
    dst.parent.mkdir(parents=True, exist_ok=True)
    n = missing = 0
    with open(dst, 'w', encoding='utf-8', newline='') as out:
        for line in head:
            out.write(line + '\n')
        writer = _csv.writer(out, delimiter=delimiter, lineterminator='\n')
        header = None
        for fields in reader:
            if header is None:
                header = fields
                writer.writerow(fields + [RECORD_KEY])
                continue
            if not any(f.strip() for f in fields):
                writer.writerow(fields)                 # blank row: left as it was
                continue
            key = key_fn(dict(zip(header, fields)))
            n += 1
            missing += key is None
            writer.writerow(fields + [key or ''])
    return n, missing


def _update_date(folder: Path) -> datetime:
    """dm_spl_monthly_update_apr2026 -> 2026-04-01 (unknown names sort last)."""
    m = re.search(r'([a-z]{3})(\d{4})$', folder.name.lower())
    try:
        return datetime.strptime(m.group(1) + m.group(2), '%b%Y') if m else datetime.min
    except ValueError:
        return datetime.min


def _tag_records(out_dir: Path, update_name: str, retrieved_date: str | None) -> int:
    """Add source_update and retrieved to every JSON record written for one update."""
    n = 0
    for jf in out_dir.rglob('*.json'):
        data = json.loads(jf.read_text(encoding='utf-8'))
        recs = data if isinstance(data, list) else [data]
        for r in recs:
            r['source_update'] = update_name
            r['retrieved'] = retrieved_date
            n += 1
        jf.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    return n


def convert_all_files(config_path=None):
        config = load_config(config_path)

        input_folder = Path(config['folders']['base_input_folder'])
        output_folder = Path(config['folders']['base_output_folder'])
        data_folder = Path(config['folders']['data_folder'])

        for dir_type in ['xml_files', 'csv_files', 'txt_files']:
            os.makedirs(output_folder / dir_type, exist_ok=True)
        os.makedirs(data_folder, exist_ok=True)

        repeated_files = {
            'xml_files': Path(config['state_tracking']['xml_processed']),
            'csv_files': Path(config['state_tracking']['csv_processed']),
            'txt_files': Path(config['state_tracking']['txt_processed'])
        }
        for file_path in repeated_files.values():
            if not file_path.exists():
                file_path.parent.mkdir(parents=True, exist_ok=True)
                file_path.touch()
                print(f"INFO: Created state tracking file: {file_path}")

        #######################################################################################################
        # XML PROCESSING (DailyMed SPL)
        # One subfolder per monthly update, processed newest first. Records are
        # deduplicated on setId through the state file, so each label keeps its
        # most recent version within the snapshot. Use a NEW, EMPTY xml_processed
        # state file for every build: deduplication applies within one snapshot,
        # never across builds.
        #######################################################################################################

        xml_input_dir = input_folder / 'xml_files'
        xml_output_dir = output_folder / 'xml_files'

        # [dailymed_updates] in jsonify.ini: <update folder> = <download date>
        retrieved = dict(config['dailymed_updates']) if 'dailymed_updates' in config else {}

        if xml_input_dir.exists():
            updates = sorted([d for d in xml_input_dir.iterdir() if d.is_dir()],
                             key=_update_date, reverse=True)          # newest first
            loose = [f.name for f in xml_input_dir.glob('*.xml')]
            if loose:
                raise RuntimeError(
                    f"{len(loose)} XML files directly in {xml_input_dir} (e.g. {loose[:3]}). "
                    "Put each monthly update in its own subfolder.")
            if not updates:
                print(f"INFO: no monthly update subfolders in {xml_input_dir}")
            missing = [u.name for u in updates if u.name.lower() not in retrieved]
            if missing:
                print(f"WARNING: no download date in [dailymed_updates] for: {', '.join(missing)}")

            try:
                for upd in updates:
                    out_dir = xml_output_dir / upd.name
                    os.makedirs(out_dir, exist_ok=True)
                    print(f"INFO: Processing {upd.name} -> {out_dir}")
                    result = convert_xml(
                        directory_path=str(upd),
                        repeated_path=str(repeated_files['xml_files']),
                        repeated_item='setId',                        # was 'name'
                        output_path=str(out_dir),
                        converter="python",
                        field_map=SPL_FIELDS,
                        extra_fields=SPL_SECTIONS,
                        namespaces=SPL_NAMESPACES,
                        pairs=SPL_PAIRS,
                        root_tag="document",
                    )
                    if isinstance(result, dict) and 'message' in result:
                        print(f"{result['message']}")
                    n = _tag_records(out_dir, upd.name, retrieved.get(upd.name.lower()))
                    print(f"INFO: {upd.name}: {n} records tagged with source_update/retrieved")
                    # Move the tagged records into the single xml_files output folder,
                    # so preprocessing, NER, validation and Neo4j loading see the
                    # same layout as before.
                    moved = 0
                    for jf in sorted(out_dir.glob('*.json')):
                        target = xml_output_dir / jf.name
                        if target.exists():
                            raise RuntimeError(f"{target} already exists (from another update?). "
                                               "Use an empty output folder for each build.")
                        jf.replace(target)
                        moved += 1
                    if not any(out_dir.iterdir()):
                        out_dir.rmdir()
                    print(f"INFO: {upd.name}: {moved} records moved to {xml_output_dir}")
            except Exception as e:
                print(f"Error processing XML files: {str(e)}")
                raise
        else:
            print(f"INFO: XML input directory not found: {xml_input_dir}")

        print("INFO: Finished XML file processing. Starting CSV file processing...")

        #######################################################################################################
        # CSV PROCESSING (Purple Book): one record per product (purple_book_key)
        #######################################################################################################

        csv_input_dir = input_folder / 'csv_files'
        csv_output_dir = output_folder / 'csv_files'

        if csv_input_dir.exists():
            print(f"INFO: Processing CSV files in {csv_input_dir}...")
            for filename in os.listdir(csv_input_dir):
                if not filename.lower().endswith('.csv'):
                    continue
                filepath = csv_input_dir / filename
                print(f"INFO: Attempting to process CSV: {filename}...")

                try:
                    keyed = data_folder / 'keyed' / 'csv_files' / filename
                    n, missing = write_keyed_copy(filepath, keyed, ',', 3, purple_book_key)
                    print(f"INFO: {filename}: {n} rows, {missing} without a product key (copy: {keyed})")
                    print(f"INFO: Calling convert_csv with repeated_path: {repeated_files['csv_files']}, repeated_item: {RECORD_KEY}")
                    result = convert_csv(
                        file_path=str(keyed),
                        output_path=str(csv_output_dir),
                        repeated_path=str(repeated_files['csv_files']),
                        repeated_item=RECORD_KEY,
                        skiprows=3
                    )
                    print(f"INFO: Finished processing CSV: {filename}. Result: {result}")

                    if isinstance(result, dict) and 'message' in result:
                        print(f"{result['message']}")
                    else:
                        print(f"{filename} processed")

                except Exception as e:
                    print(f"Error processing {filename}: {str(e)}")
                    raise
        else:
            print(f"INFO: CSV input directory not found: {csv_input_dir}")

        print("INFO: Finished CSV file processing. Starting TXT file processing...")

        #######################################################################################################
        # TXT PROCESSING (Orange Book): one record per product (orange_book_key)
        #######################################################################################################

        txt_input_dir = input_folder / 'txt_files'
        txt_output_dir = output_folder / 'txt_files'

        if txt_input_dir.exists():
            print(f"INFO: Processing TXT files in {txt_input_dir}...")
            for filename in os.listdir(txt_input_dir):
                if not filename.lower().endswith('.txt'):
                    continue

                filepath = txt_input_dir / filename
                print(f"INFO: Attempting to process TXT: {filename}...")

                try:
                    keyed = data_folder / 'keyed' / 'txt_files' / filename
                    n, missing = write_keyed_copy(filepath, keyed, '~', 0, orange_book_key)
                    print(f"INFO: {filename}: {n} rows, {missing} without a product key (copy: {keyed})")
                    print(f"INFO: Calling convert_txt with repeated_path: {repeated_files['txt_files']}, repeated_item: {RECORD_KEY}")
                    result = convert_txt(
                        file_path=str(keyed),
                        output_path=str(txt_output_dir),
                        repeated_path=str(repeated_files['txt_files']),
                        repeated_item=RECORD_KEY,
                        delimiter='~'
                    )
                    print(f"INFO: Finished processing TXT: {filename}. Result: {result}")

                    if isinstance(result, dict) and 'message' in result:
                        print(f"{result['message']}")
                    else:
                        print(f"{filename} processed")

                except Exception as e:
                    print(f"Error processing {filename}: {str(e)}")
                    raise
        else:
            print(f"INFO: TXT input directory not found: {txt_input_dir}")

        print("All file conversions attempted.")
        return 0