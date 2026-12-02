###############################################################################
#                                                                             #
# @file: flat_to_downloads.py                                                 #
# @description: Put a flat folder of SPL files in DailyMed layout             #
# @date: December 2026                                                        #
# @version: 1.0                                                               #
#                                                                             #
# Copies each SPL file to <update>/prescription/<date>_<setId>/ and           #
# writes filename.txt, so the extraction task can run on a sample.            #
# The update name says "sample": never mistaken for a real update.            #
#                                                                             #
###############################################################################

"""
The Airflow extraction task can run on it:

    <out>/<update>/prescription/<YYYYMMDD>_<setId>/<documentId>.xml
    <out>/filename.txt                      (one line: <update>.zip)

<YYYYMMDD> is the label's effectiveTime. Files are copied, not moved.

    python3 sample/flat_to_downloads.py --xml sample/input/xml_files \
        --out upload/downloads --update dm_spl_sample_jun2026

The update name must contain "dm_spl" (how the extraction recognises DailyMed)
and end with <mon><year> (used to order updates). It is a SAMPLE name on
purpose, so these records are never mistaken for a real monthly update.
"""
from __future__ import annotations

import argparse
import shutil
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # repository root
from upload.extract_files import spl_header                     # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--xml', default='sample/input/xml_files', help='flat folder with SPL .xml files')
    ap.add_argument('--out', default='upload/downloads')
    ap.add_argument('--update', default='dm_spl_sample_jun2026')
    a = ap.parse_args()

    if 'dm_spl' not in a.update:
        sys.exit("--update must contain 'dm_spl'")
    src = Path(a.xml)
    files = sorted(src.glob('*.xml'))
    if not files:
        sys.exit(f"no .xml files in {src}")

    presc = Path(a.out) / a.update / 'prescription'
    if presc.exists() and any(presc.iterdir()):
        sys.exit(f"{presc} is not empty; remove it first")
    n, skipped = 0, []
    for f in files:
        try:
            h = spl_header(f)
        except ET.ParseError as e:
            skipped.append(f"{f.name}: {e}")
            continue
        if not h['set_id']:
            skipped.append(f"{f.name}: no setId")
            continue
        folder = presc / f"{h['effective_time'] or '00000000'}_{h['set_id']}"
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, folder / f.name)
        n += 1

    (Path(a.out) / 'filename.txt').write_text(f"{a.update}.zip\n", encoding='utf-8')
    print(f"{n} SPL files -> {presc}; filename.txt -> {Path(a.out) / 'filename.txt'}")
    for s in skipped:
        print(f"  skipped {s}")


if __name__ == '__main__':
    main()