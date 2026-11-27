#!/usr/bin/env python3
"""Query completed ancIBD pair coverage without reading IBD output.

Input: TSV with header iid1, iid2 (additional columns are retained).
Run directories are provided in chronological order; output columns RR001, ...
report direct coverage by each run, not cumulative coverage.
All supplied runs must be complete at the pairjob level.
"""
import argparse
import csv
import sys
from collections import defaultdict
from pathlib import Path

from make_pairjobs import load_history_run, read_iids, read_pairjobs


def canonical_pair(a, b):
    return tuple(sorted((a, b)))


def read_batch_size(run):
    path = run / "meta" / "options.env"
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("BATCH_SIZE="):
                value = int(line.split("=", 1)[1].strip().strip("\"'"))
                if value <= 0:
                    raise ValueError(f"Invalid batch size in {path}")
                return value
    return None


def scan_exact_file(path, expected_count, queries):
    hits = set()
    count = 0
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            a, b = line.rstrip("\r\n").split("\t")
            count += 1
            pair = canonical_pair(a, b)
            if pair in queries:
                hits.add(pair)
    if expected_count is not None and count != expected_count:
        raise ValueError(f"{path}: expected {expected_count} pairs, found {count}")
    return hits


def exact_coverage(history, queries):
    """Use the coarse batch rectangle to inspect only relevant exact plans."""
    if not queries:
        return set()
    run = history.path
    batch_size = read_batch_size(run)
    if batch_size is None:
        # Older run without recorded batch size: still exact, but scan all plans.
        print(f"{run}: no BATCH_SIZE recorded; scanning exact plans", file=sys.stderr)
        hits = set()
        for path, count in history.pair_files:
            hits.update(scan_exact_file(path, count, queries))
        return hits

    ordered_iids = read_iids(run / "meta" / "iids.txt")
    batch = {iid: i // batch_size for i, iid in enumerate(ordered_iids)}
    buckets = defaultdict(set)
    for a, b in queries:
        buckets[canonical_pair(batch[a], batch[b])].add((a, b))

    rows = read_pairjobs(run / "meta" / "pairjobs.tsv")
    plans = {path.stem: (path, n) for path, n in history.pair_files}
    hits = set()
    for row in rows:
        rectangle = canonical_pair(int(row["b1"]), int(row["b2"]))
        if rectangle in buckets:
            path, count = plans[row["job_id"]]
            hits.update(scan_exact_file(path, count, buckets[rectangle]))
    return hits


def covered_pairs(history, queries):
    eligible = {
        (a, b) for a, b in queries
        if a in history.iids and b in history.iids
    }
    if history.coverage_kind == "all":
        return eligible
    if history.coverage_kind == "incremental":
        return {
            (a, b) for a, b in eligible
            if a in history.target_iids or b in history.target_iids
        }
    if history.coverage_kind == "pairhistory":
        return exact_coverage(history, eligible)
    raise ValueError(f"Unknown coverage kind: {history.coverage_kind}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pairs", required=True, type=Path)
    parser.add_argument("--runs", required=True, nargs="+", type=Path)
    args = parser.parse_args()

    with args.pairs.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if not reader.fieldnames or not {"iid1", "iid2"} <= set(reader.fieldnames):
            parser.error("--pairs requires a TSV header containing iid1 and iid2")
        fields = reader.fieldnames
        if len(set(fields)) != len(fields):
            parser.error("Duplicate input column names")
        rows = list(reader)
    if any(None in row or None in row.values() for row in rows):
        parser.error("Malformed TSV row: field count differs from header")
    if any(not row["iid1"] or not row["iid2"] or row["iid1"] == row["iid2"] for row in rows):
        parser.error("Every pair must have two distinct, nonempty IIDs")
    keys = [canonical_pair(row["iid1"], row["iid2"]) for row in rows]
    queries = set(keys)
    labels = [f"RR{i:03d}" for i in range(1, len(args.runs) + 1)]
    extra_fields = labels + ["ever_analysed"]
    if set(fields) & set(extra_fields):
        parser.error("Input column name conflicts with output coverage columns")

    coverage = []
    for label, run in zip(labels, args.runs):
        history = load_history_run(run)
        hits = covered_pairs(history, queries)
        coverage.append(hits)
        print(f"{label}: {run} ({history.coverage_kind}); {len(hits)}/{len(queries)} queried pairs covered", file=sys.stderr)

    writer = csv.DictWriter(sys.stdout, fieldnames=fields + extra_fields, delimiter="\t", lineterminator="\n")
    writer.writeheader()
    for row, key in zip(rows, keys):
        flags = [key in hits for hits in coverage]
        writer.writerow({**row, **dict(zip(labels, map(int, flags))), "ever_analysed": int(any(flags))})


if __name__ == "__main__":
    main()
