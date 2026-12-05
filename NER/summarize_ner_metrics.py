#!/usr/bin/env python3
"""
summarize_ner_metrics.py  (MedJsonify v3.1, 2026-12-04, v1.1: NERMetrics layout)

Writes a SHORT summary next to each full NER metrics file:
    NER/data/stats/ner_metrics_<ts>.json   (full, kept for audit, unchanged)
 -> NER/data/stats/ner_summary_<ts>.json   (short: totals, failed files, slowest files)

Called automatically by the NER step (write_summary) after the full metrics are saved.

Usage by hand (inside the container: bash standalone/run_medjsonify.sh --shell '...'):
    python3 NER/summarize_ner_metrics.py NER/data/stats/ner_metrics_*.json
    python3 NER/summarize_ner_metrics.py --show NER/data/stats/ner_metrics_X.json   # print structure only

Works with Python 3.8+. Reads only; never changes the full file.
"""
import json
import os
import sys
from collections import Counter  

MAX_LIST = 20          # lists longer than this are replaced by their length
TOP_SLOW = 10          # slowest files to keep
SOURCES = ("xml_files", "csv_files", "txt_files")
TIME_KEYS = ("time", "seconds", "duration", "elapsed", "processing_time")
FAIL_KEYS = ("error", "errors", "exception", "failed")


def shorten(obj, depth=0):
    """Keep numbers/strings; replace long lists by their length; limit depth."""
    if isinstance(obj, dict):
        if depth > 3:
            return {"keys": len(obj)}
        return {k: shorten(v, depth + 1) for k, v in obj.items()}
    if isinstance(obj, list):
        if len(obj) > MAX_LIST:
            return {"count": len(obj)}
        return [shorten(v, depth + 1) for v in obj]
    return obj


def entries(details):
    """Yield (file name, entry) from a dict keyed by file or a list of dicts."""
    if isinstance(details, dict):
        for k, v in details.items():
            yield k, v
    elif isinstance(details, list):
        for i, v in enumerate(details):
            name = str(i)
            if isinstance(v, dict):
                name = v.get("file") or v.get("filename") or v.get("path") or name
            yield str(name), v


def is_failed(v):
    if not isinstance(v, dict):
        return False
    if str(v.get("status", "")).lower() in ("failed", "error", "timeout"):
        return True
    return any(v.get(k) not in (None, False, 0, "", [], {}) for k in FAIL_KEYS)


def seconds(v):
    if isinstance(v, dict):
        for k in TIME_KEYS:
            if isinstance(v.get(k), (int, float)):
                return float(v[k])
    return None


def source_of(name):
    for s in SOURCES:
        if s in name:
            return s
    return "unknown"


def failed_list(raw):
    """details.failed_files -> [(file, error)]; accepts a list of dicts/strings or a dict."""
    out = []
    if isinstance(raw, dict):
        for k, v in raw.items():
            out.append((str(k), str(v.get("error", v) if isinstance(v, dict) else v)))
    elif isinstance(raw, list):
        for v in raw:
            if isinstance(v, dict):
                out.append((str(v.get("file") or v.get("file_path") or v.get("path") or "?"),
                            str(v.get("error", ""))))
            else:
                out.append((str(v), ""))
    return out


def summarize(path):
    with open(path, encoding="utf-8") as f:
        m = json.load(f)
    details = m.get("details", {}) or {}
    # NERMetrics layout: details.file_processing = {file: {..., duration_seconds}}
    #                    details.failed_files    = failures recorded by record_failure
    files = details.get("file_processing")
    if not isinstance(files, (dict, list)):
        files = details                      # unknown layout: walk the top level
    per_source, timed = Counter(), []
    n = 0
    for name, v in entries(files):
        n += 1
        per_source[source_of(name)] += 1
        t = None
        if isinstance(v, dict) and isinstance(v.get("duration_seconds"), (int, float)):
            t = float(v["duration_seconds"])
        else:
            t = seconds(v)
        if t is not None:
            timed.append((t, name))
    timed.sort(reverse=True)

    failed = failed_list(details.get("failed_files"))
    if not failed:                            # unknown layout: look for flags per entry
        failed = [(nm, "") for nm, v in entries(files) if is_failed(v)]
    reasons = Counter((e.split(":")[0][:80] or "(no message)") for _, e in failed)

    return {
        "full_metrics_file": os.path.basename(path),
        "summary": shorten(m.get("summary", {})),
        "ontology_versions": shorten(details.get("ontology_versions", {})),
        "files_processed_per_source": dict(per_source),
        "failed_count": len(failed),
        "failed_by_reason": dict(reasons.most_common()),
        "failed_files": [{"file": f_, "error": e[:200]} for f_, e in failed],
        "slowest_files_s": [{"file": nm, "seconds": round(t, 1)} for t, nm in timed[:TOP_SLOW]],
        "note": ("Totals of ONE run. After a redo run, the paper numbers come from "
                 "the validate step (whole entities folder)."),
    }


def show(path):
    with open(path, encoding="utf-8") as f:
        m = json.load(f)
    print("top-level keys:", list(m))
    print("summary:", json.dumps(shorten(m.get("summary", {})), indent=2)[:2000])
    d = m.get("details")
    print("details:", type(d).__name__, "with", len(d) if hasattr(d, "__len__") else "?", "entries")
    for name, v in entries(d or {}):
        print("first entry:", name)
        print(json.dumps(shorten(v), indent=2)[:2000])
        break


def write_summary(path):
    """Write ner_summary_<ts>.json next to the full metrics file; return its path.
    Called by the NER step right after it saves the full metrics."""
    out = os.path.join(os.path.dirname(path),
                       os.path.basename(path).replace("ner_metrics_", "ner_summary_"))
    if out == path:
        out = path.replace(".json", "_summary.json")
    s = summarize(path)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(s, f, indent=2, ensure_ascii=False)
    print("Summary saved to %s  (%d processed, %d failed)" % (
        out, sum(s["files_processed_per_source"].values()), s["failed_count"]))
    return out


def main(argv):
    if not argv:
        print(__doc__)
        return 1
    if argv[0] == "--show":
        for p in argv[1:]:
            show(p)
        return 0
    for p in argv:
        write_summary(p)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))