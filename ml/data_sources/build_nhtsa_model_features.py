#!/usr/bin/env python3

"""Aggregate public NHTSA complaints into make/model/year risk features."""

import argparse
import csv
import statistics
import zipfile
from collections import defaultdict
from pathlib import Path


MILES_TO_KM = 1.609344
FIELDS = [
    "brand",
    "model",
    "year",
    "nhtsa_complaint_count",
    "nhtsa_crash_count",
    "nhtsa_fire_count",
    "nhtsa_injury_count",
    "nhtsa_towed_count",
    "nhtsa_unique_component_count",
    "nhtsa_severe_complaint_rate",
    "nhtsa_median_failure_mileage_km",
]


def clean(value):
    return " ".join(str(value or "").upper().split())


def integer(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def aggregate_archive(path):
    groups = defaultdict(lambda: {
        "complaints": 0,
        "crashes": 0,
        "fires": 0,
        "injuries": 0,
        "towed": 0,
        "components": set(),
        "mileages": [],
        "severe": 0,
    })

    with zipfile.ZipFile(path) as archive:
        text_files = [name for name in archive.namelist() if name.lower().endswith(".txt")]
        if not text_files:
            raise RuntimeError("NHTSA archive contains no TXT complaint file")
        with archive.open(text_files[0]) as source:
            rows = csv.reader(
                (line.decode("utf-8", errors="replace") for line in source),
                delimiter="\t",
            )
            for row in rows:
                if len(row) < 49 or clean(row[45]) != "V":
                    continue
                brand, model = clean(row[3]), clean(row[4])
                year = integer(row[5])
                if not brand or not model or not 1980 <= year <= 2030:
                    continue

                group = groups[(brand, model, year)]
                crash = clean(row[6]) == "Y"
                fire = clean(row[8]) == "Y"
                injuries = integer(row[9])
                deaths = integer(row[10])
                towed = clean(row[48]) == "Y"
                mileage = integer(row[17])

                group["complaints"] += 1
                group["crashes"] += int(crash)
                group["fires"] += int(fire)
                group["injuries"] += injuries
                group["towed"] += int(towed)
                group["severe"] += int(
                    bool(crash or fire or injuries > 0 or deaths > 0 or towed)
                )
                if row[11].strip():
                    group["components"].add(clean(row[11]))
                if 0 < mileage < 1_000_000:
                    group["mileages"].append(round(mileage * MILES_TO_KM))

    output = []
    for (brand, model, year), group in sorted(groups.items()):
        count = group["complaints"]
        mileages = group["mileages"]
        output.append({
            "brand": brand,
            "model": model,
            "year": year,
            "nhtsa_complaint_count": count,
            "nhtsa_crash_count": group["crashes"],
            "nhtsa_fire_count": group["fires"],
            "nhtsa_injury_count": group["injuries"],
            "nhtsa_towed_count": group["towed"],
            "nhtsa_unique_component_count": len(group["components"]),
            "nhtsa_severe_complaint_rate": round(group["severe"] / count, 4),
            "nhtsa_median_failure_mileage_km": (
                round(statistics.median(mileages)) if mileages else 0
            ),
        })
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parents[1]
        / "demo_data"
        / "nhtsa_model_risk_features.csv",
    )
    args = parser.parse_args()

    rows = aggregate_archive(args.archive)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", newline="", encoding="utf-8") as target:
        writer = csv.DictWriter(target, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"model_year_groups={len(rows)} output={args.output}")


if __name__ == "__main__":
    main()
