#!/usr/bin/env python3

"""Verify generated DVSA MOT training splits for leakage and label balance."""

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

from build_dvsa_mot_dataset import FIELDS, assert_no_vehicle_overlap


def read_rows(path):
    with path.open(newline="", encoding="utf-8") as source:
        reader = csv.DictReader(source)
        if reader.fieldnames != FIELDS:
            raise RuntimeError(f"{path} has unexpected columns: {reader.fieldnames}")
        rows = list(reader)
    if not rows:
        raise RuntimeError(f"{path} is empty")
    return rows


def verify_dataset(output_dir):
    by_split = {
        name: read_rows(output_dir / f"{name}.csv")
        for name in ("train", "validation", "test")
    }
    vehicle_counts = assert_no_vehicle_overlap(by_split)
    summary = {}
    for name, rows in by_split.items():
        risk_counts = Counter(row["risk_level"] for row in rows)
        unexpected_risk = set(risk_counts) - {"low", "medium", "high"}
        if unexpected_risk:
            raise RuntimeError(f"{name} has unexpected risk labels: {unexpected_risk}")
        summary[name] = {
            "rows": len(rows),
            "vehicles": vehicle_counts[name],
            "risk_distribution": dict(sorted(risk_counts.items())),
        }
    summary["total"] = {
        "rows": sum(item["rows"] for item in summary.values()),
        "vehicles": sum(item["vehicles"] for item in summary.values()),
        "risk_distribution": dict(sorted(
            sum(
                (Counter(item["risk_distribution"]) for item in summary.values()),
                Counter(),
            ).items()
        )),
    }
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "training" / "mot",
    )
    args = parser.parse_args()

    print(json.dumps(verify_dataset(args.output_dir), indent=2))


if __name__ == "__main__":
    main()
