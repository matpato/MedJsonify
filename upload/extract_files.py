###############################################################################
#                                                                             #
# @file: extract_files.py                                                     #
# @description: Extracts and copies specific files from source to destination #
# @date: December 2026                                                        #
# @version: 3.0                                                               #
#                                                                             #
# Copies the files needed for conversion from the downloaded source folders   #
# to the conversion input folders (dailymed, purplebook, orangebook).         #
#                                                                             #
# DailyMed (v3): every monthly update of the snapshot is read together; ONE   #
# SPL file is kept per label (setId): the highest versionNumber, then the     #
# latest effectiveTime, then the newest update. The kept files are copied     #
# into one flat folder per update (input/xml_files/<update>/), and the        #
# choice is written to selected_labels.csv.                                   #
#                                                                             #
# Importing this module has no side effects; run it as a script to perform    #
# the same extraction as the Airflow task:  python -m upload.extract_files    #
#                                                                             #
###############################################################################
from __future__ import annotations

import csv
import datetime
import glob
import logging
import os
import re
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

logger = logging.getLogger(__name__)

SPL_NS = "{urn:hl7-org:v3}"

# -------------------------------------------------------------------------------------------
# UTILITY FUNCTIONS
# -------------------------------------------------------------------------------------------

def copy_files(src_directory, dest_directory, file_pattern):
    """
    Copy files matching the pattern from source directory to destination.
    Searches the directory itself and, if nothing matches, its immediate subfolders.
    (Kept for Orange Book / other sources; DailyMed uses copy_dailymed_snapshot.)
    """
    from tqdm import tqdm

    if not os.path.exists(dest_directory):
        try:
            os.makedirs(dest_directory)
        except PermissionError:
            print(f"Insufficient permissions to create directory: {dest_directory}")
            return

    if not os.path.exists(src_directory):
        print(f"Source directory does not exist: {src_directory}")
        return

    if '*' in file_pattern:
        matching_files = glob.glob(os.path.join(src_directory, file_pattern))
        if not matching_files:
            matching_files = glob.glob(os.path.join(src_directory, '*', file_pattern))
    else:
        matching_files = [os.path.join(src_directory, file_pattern)]

    if not matching_files:
        print(f"No files matching pattern '{file_pattern}' found in {src_directory}")
        return

    print(f"Found {len(matching_files)} file(s) matching '{file_pattern}' in {src_directory}")
    for src_file in tqdm(matching_files, desc=f"Copying {file_pattern} files", unit="file"):
        if os.path.exists(src_file) and os.path.isfile(src_file):
            try:
                shutil.copy(src_file, dest_directory)
            except Exception as e:
                print(f"Error copying {src_file}: {e}")


def get_previous_month_csv_pattern():
    now = datetime.datetime.now()
    prev_month = now.replace(day=1) - datetime.timedelta(days=1)
    month_name = prev_month.strftime('%B').lower()
    return f"purplebook-search-{month_name}-data-download.csv"


# -------------------------------------------------------------------------------------------
# DAILYMED: one file per label over the whole snapshot
# -------------------------------------------------------------------------------------------

def update_date(name: str) -> datetime.date:
    """dm_spl_monthly_update_apr2026 -> 2026-04-01 (unknown names -> date.min)."""
    m = re.search(r'([a-z]{3})(\d{4})$', name.lower())
    try:
        return datetime.datetime.strptime(m.group(1) + m.group(2), '%b%Y').date() if m else datetime.date.min
    except ValueError:
        return datetime.date.min


def spl_header(path) -> dict:
    """setId, document id, versionNumber and effectiveTime of one SPL file.
    Reads only the document header (stops at the first <component>)."""
    h = {"set_id": None, "document_id": None, "version": None, "effective_time": None}
    depth = 0
    for event, el in ET.iterparse(str(path), events=("start", "end")):
        if event == "start":
            depth += 1
            continue
        depth -= 1
        if depth != 1:                       # only direct children of <document>
            continue
        tag = el.tag.replace(SPL_NS, "")
        if tag == "id" and h["document_id"] is None:
            h["document_id"] = el.get("root")
        elif tag == "setId":
            h["set_id"] = el.get("root")
        elif tag == "versionNumber":
            v = el.get("value")
            h["version"] = int(v) if v and v.isdigit() else None
        elif tag == "effectiveTime" and h["effective_time"] is None:
            h["effective_time"] = (el.get("value") or "")[:8] or None
        elif tag == "component":
            break
        el.clear()
    return h


def find_spl_files(src_directory) -> list:
    """All *.xml files under src_directory, at any depth.
    DailyMed monthly updates store each label in its own folder:
    prescription/<YYYYMMDD>_<setId>/<documentId>.xml (plus images)."""
    return sorted(Path(src_directory).rglob("*.xml"))


def select_latest_spl(update_dirs: dict) -> tuple:
    """Choose one SPL file per setId over all updates.

    update_dirs: {update name: source folder}, e.g.
                 {'dm_spl_monthly_update_apr2026': '.../prescription', ...}
    Returns (selected, rows, stats, no_set_id, unreadable):
      selected:   {update name: [Path, ...]} files to copy
      rows:       one dict per setId for selected_labels.csv
      stats:      counts for the log
      no_set_id:  [(update, Path)] files without a setId
      unreadable: [(update, Path, error)] files that could not be parsed
    Order of preference: highest versionNumber, then latest effectiveTime,
    then newest update, then file name (only to make ties deterministic).
    """
    candidates = {}          # set_id -> list of (key, update, path, header)
    no_set_id, unreadable, total = [], [], 0
    for upd, src in update_dirs.items():
        for f in find_spl_files(src):
            total += 1
            try:
                h = spl_header(f)
            except ET.ParseError as e:
                unreadable.append((upd, f, str(e)))
                continue
            if not h["set_id"]:
                no_set_id.append((upd, f))
                continue
            key = (h["version"] if h["version"] is not None else -1,
                   h["effective_time"] or "",
                   update_date(upd),
                   f.name)
            candidates.setdefault(h["set_id"], []).append((key, upd, f, h))

    selected = {upd: [] for upd in update_dirs}
    rows = []
    n_dropped = 0
    for set_id in sorted(candidates):
        versions = sorted(candidates[set_id], key=lambda c: c[0], reverse=True)
        key, upd, f, h = versions[0]
        selected[upd].append(f)
        dropped = versions[1:]
        n_dropped += len(dropped)
        rows.append({
            "set_id": set_id,
            "document_id": h["document_id"],
            "version": h["version"],
            "effective_time": h["effective_time"],
            "update": upd,
            "source_file": str(f.relative_to(update_dirs[upd])),
            "n_files": len(versions),
            "dropped": "; ".join(f"{d_upd}/{d_f.name} v{d_h['version']} {d_h['effective_time']}"
                                 for _, d_upd, d_f, d_h in dropped),
        })
    # files without setId are copied as they are (no deduplication possible)
    for upd, f in no_set_id:
        selected[upd].append(f)

    stats = {"files": total, "labels": len(candidates), "dropped_versions": n_dropped,
             "no_set_id": len(no_set_id), "unreadable": len(unreadable)}
    return selected, rows, stats, no_set_id, unreadable


def copy_dailymed_snapshot(update_dirs: dict, dest_root, manifest_path=None, clean=True) -> dict:
    """Select one file per label (select_latest_spl) and copy the kept files to
    dest_root/<update>/<file>.xml. Writes the selection to manifest_path
    (default: dest_root/selected_labels.csv).

    clean=True removes the *.xml files already in dest_root/<update>/ first, so
    the folder holds exactly this selection (and nothing from an earlier run).
    """
    dest_root = Path(dest_root)
    loose = sorted(p.name for p in dest_root.glob("*.xml")) if dest_root.exists() else []
    if loose:
        raise RuntimeError(f"{len(loose)} XML files directly in {dest_root} (e.g. {loose[:3]}), "
                           "left from an earlier (flat) extraction. Remove them first.")

    selected, rows, stats, no_set_id, unreadable = select_latest_spl(update_dirs)

    copied = {}
    for upd, files in selected.items():
        out = dest_root / upd
        out.mkdir(parents=True, exist_ok=True)
        if clean:
            for old in out.glob("*.xml"):
                old.unlink()
        n = 0
        for f in files:
            target = out / f.name
            if target.exists():
                raise RuntimeError(f"two selected files named {f.name} in {upd}")
            shutil.copy2(f, target)
            n += 1
        copied[upd] = n

    manifest_path = Path(manifest_path) if manifest_path else dest_root / "selected_labels.csv"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    cols = ["set_id", "document_id", "version", "effective_time", "update",
            "source_file", "n_files", "dropped"]
    with open(manifest_path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

    msg = (f"DailyMed: {stats['files']} SPL files in {len(update_dirs)} updates; "
           f"{stats['labels']} labels (setIds) kept, {stats['dropped_versions']} older or "
           f"duplicate versions dropped; {stats['no_set_id']} without setId (copied as they are); "
           f"{stats['unreadable']} unreadable. Copied per update: {copied}. Manifest: {manifest_path}")
    logger.info(msg)
    print(msg)
    for upd, f in no_set_id[:5]:
        logger.warning(f"no setId: {upd}/{f}")
    for upd, f, e in unreadable[:5]:
        logger.warning(f"unreadable: {upd}/{f}: {e}")
    return {"copied": copied, "manifest": str(manifest_path), **stats}


# -------------------------------------------------------------------------------------------
# MAIN EXECUTION (only when run as a script; importing has no side effects)
# -------------------------------------------------------------------------------------------

def main():
    from upload.upload_loader import UploadLoader

    config = UploadLoader()
    downloads_dir = config.get_downloads_dir()
    selected_directories = config.get_selected_directories()
    dest_directories = config.get_dest_directories()
    source_paths = config.get_source_paths()
    file_patterns = config.get_file_patterns()

    with open(os.path.join(downloads_dir, 'filename.txt'), 'r') as f:
        file_filenames = [line.strip() for line in f if line.strip()]
    print(f"Processing {len(file_filenames)} file(s) from filename.txt")

    dailymed_updates = {}
    for i, filename in enumerate(file_filenames):
        if 'purplebook' in filename.lower():
            source_type, idx = 'purplebook', selected_directories.index('purplebook')
        elif 'orangebook' in filename.lower():
            source_type, idx = 'orangebook', selected_directories.index('orangebook')
        elif 'dm_spl' in filename.lower() or 'dailymed' in filename.lower():
            source_type, idx = 'dailymed', selected_directories.index('dailymed')
        else:
            print(f"Unknown file type: {filename}, skipping...")
            continue

        print(f"\n[{i+1}/{len(file_filenames)}] Processing {source_type}: {filename}")
        base_dir = os.path.splitext(filename)[0]

        if source_type == "purplebook":
            src_file = os.path.join(downloads_dir, get_previous_month_csv_pattern())
            os.makedirs(dest_directories[idx], exist_ok=True)
            if os.path.exists(src_file):
                shutil.copy(src_file, dest_directories[idx])
                print(f"  Copied {src_file} to {dest_directories[idx]}")
            else:
                print(f"  File not found: {src_file}")

        elif source_type == 'orangebook':
            src_file = os.path.join(downloads_dir, base_dir, source_paths[idx], file_patterns[idx])
            os.makedirs(dest_directories[idx], exist_ok=True)
            if os.path.exists(src_file):
                shutil.copy(src_file, dest_directories[idx])
                print(f"  Copied {src_file} to {dest_directories[idx]}")
            else:
                print(f"  File not found: {src_file}")

        elif source_type == 'dailymed':
            src = (os.path.join(downloads_dir, base_dir) if source_paths[idx] == '.'
                   else os.path.join(downloads_dir, base_dir, source_paths[idx]))
            if not os.path.exists(src):
                print(f"  Source directory does not exist: {src}")
                continue
            dailymed_updates[base_dir] = src

    if dailymed_updates:
        idx = selected_directories.index('dailymed')
        copy_dailymed_snapshot(dailymed_updates, dest_directories[idx])

    print("\nFile extraction complete")


if __name__ == "__main__":
    main()
