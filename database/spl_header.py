###############################################################################
#                                                                             #
# @file: spl_header.py                                                        #
# @description: Read the document header of DailyMed SPL XML files.           #
# @date: December 2026                                                        #
# @version: 1.0                                                               #
#                                                                             #
# Use inside MedJsonify: call spl_header(path) where each SPL file is parsed  # 
# and copy the returned fields into the JSON record of that label.            #
#                                                                             #
###############################################################################


"""
Use from the command line: build an index of every SPL file in a folder,
and print the date range (the snapshot's label window).

    python3 spl_header.py /path/to/xml/folder --out spl_index.csv

Fields (all from the document header, in the HL7 v3 namespace):
    spl_set_id       <setId root="..."/>          same for all versions of a label
    spl_document_id  <id root="..."/>             this version of the label
    spl_version      <versionNumber value="..."/>
    effective_time   <effectiveTime value="YYYYMMDD..."/>, as YYYY-MM-DD
    title            <title> text, whitespace collapsed
    source_file      file path relative to the scanned folder
"""
from __future__ import annotations

import argparse
import collections
import csv
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

NS = "{urn:hl7-org:v3}"

def _date(v: str | None) -> str | None:
    if not v:
        return None
    m = re.match(r"(\d{4})(\d{2})(\d{2})", v)
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else None


def spl_header(path: str | Path) -> dict:
    """Header fields of one SPL file. Reads only the top of the document."""
    fields = {"spl_set_id": None, "spl_document_id": None, "spl_version": None,
              "effective_time": None, "title": None}
    depth = 0
    for event, el in ET.iterparse(str(path), events=("start", "end")):
        if event == "start":
            depth += 1
            continue
        depth -= 1
        if depth != 1:              # only direct children of <document>
            continue
        tag = el.tag.replace(NS, "")
        if tag == "id" and fields["spl_document_id"] is None:
            fields["spl_document_id"] = el.get("root")
        elif tag == "setId":
            fields["spl_set_id"] = el.get("root")
        elif tag == "versionNumber":
            v = el.get("value")
            fields["spl_version"] = int(v) if v and v.isdigit() else v
        elif tag == "effectiveTime" and fields["effective_time"] is None:
            fields["effective_time"] = _date(el.get("value"))
        elif tag == "title" and fields["title"] is None:
            fields["title"] = " ".join("".join(el.itertext()).split()) or None
        elif tag == "component":    # body starts: header is complete
            break
        el.clear()
    return fields


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", type=Path)
    ap.add_argument("--out", type=Path, default=Path("spl_index.csv"))
    a = ap.parse_args()

    rows, failed = [], []
    for f in sorted(a.folder.rglob("*.xml")):
        try:
            h = spl_header(f)
        except ET.ParseError as e:
            failed.append((f, str(e)))
            continue
        h["source_file"] = str(f.relative_to(a.folder))
        rows.append(h)

    cols = ["source_file", "spl_set_id", "spl_document_id", "spl_version", "effective_time", "title"]
    with a.out.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

    dates = sorted(r["effective_time"] for r in rows if r["effective_time"])
    print(f"{len(rows)} SPL files indexed -> {a.out}; {len(failed)} could not be parsed")
    print(f"without a set id: {sum(1 for r in rows if not r['spl_set_id'])}; "
          f"without a date: {len(rows) - len(dates)}")
    sets = collections.Counter(r["spl_set_id"] for r in rows if r["spl_set_id"])
    print(f"distinct labels (set ids): {len(sets)}; set ids with more than one version file: "
          f"{sum(1 for n in sets.values() if n > 1)}")
    if dates:
        print(f"effective_time: earliest {dates[0]}, latest {dates[-1]}")
        print("by month, most recent first:")
        for m, n in sorted(collections.Counter(d[:7] for d in dates).items(), reverse=True)[:15]:
            print(f"  {m}  {n}")
    for f, e in failed[:5]:
        print(f"  parse error: {f}: {e}", file=sys.stderr)


if __name__ == "__main__":
    main()
