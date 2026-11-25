#!/usr/bin/env python3
"""Stable, nested SHA-256 threshold sampling for REES46 event rows."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path
from typing import Any

import yaml


def load_config(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as stream:
        return yaml.safe_load(stream)


def sample_digest(source_file: str, source_row_number: int, seed: int) -> int:
    """Return a deterministic 256-bit score for a source event identity."""
    identity = f"{seed}\0{Path(source_file).name}\0{source_row_number}".encode("utf-8")
    return int.from_bytes(hashlib.sha256(identity).digest(), "big")


def included_in_tier(source_file: str, source_row_number: int, tier: str,
                     config: dict[str, Any]) -> bool:
    sizes = config["sampling"]["sizes"]
    if tier not in sizes:
        raise ValueError(f"Unknown sample tier: {tier}")
    target = int(sizes[tier]["target_rows"])
    population = int(config["dataset"]["expected_rows"])
    if tier == "L" or target >= population:
        return True
    # Integer comparison avoids floating point boundary differences.
    return sample_digest(source_file, source_row_number, int(config["sampling"]["seed"])) * population < target * (1 << 256)


def validate(data_dir: Path, config: dict[str, Any], rows_per_file: int) -> dict[str, Any]:
    seed = int(config["sampling"]["seed"])
    results: dict[str, Any] = {"rows_checked": 0, "S": 0, "M": 0, "L": 0,
                               "nested_violations": 0, "repeatability_violations": 0,
                               "per_file": {}}
    for name in config["dataset"]["source_files"]:
        path = data_dir / name
        first_pass: list[tuple[int, bool, bool]] = []
        with path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.reader(f)
            header = next(reader)
            if header != ["event_time", "event_type", "product_id", "category_id", "category_code", "brand", "price", "user_id", "user_session"]:
                raise ValueError(f"Unexpected header in {path}")
            for source_row_number, _ in enumerate(reader, start=1):
                if source_row_number > rows_per_file:
                    break
                in_s = included_in_tier(name, source_row_number, "S", config)
                in_m = included_in_tier(name, source_row_number, "M", config)
                repeated_s = included_in_tier(name, source_row_number, "S", config)
                repeated_m = included_in_tier(name, source_row_number, "M", config)
                first_pass.append((source_row_number, in_s, in_m))
                results["rows_checked"] += 1
                results["S"] += in_s
                results["M"] += in_m
                results["L"] += 1
                results["nested_violations"] += int(in_s and not in_m)
                results["repeatability_violations"] += int(in_s != repeated_s or in_m != repeated_m)
        results["per_file"][name] = {
            "rows_checked": len(first_pass),
            "S_selected": sum(row[1] for row in first_pass),
            "M_selected": sum(row[2] for row in first_pass),
        }
    results["all_five_months_covered"] = all(results["per_file"][name]["S_selected"] > 0 and
                                                results["per_file"][name]["M_selected"] > 0
                                                for name in results["per_file"])
    return results


def main() -> int:
    project = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=project / "configs" / "experiment.yaml")
    parser.add_argument("--data-dir", type=Path, default=project.parent / "dataset")
    parser.add_argument("--rows-per-file", type=int, default=1000)
    parser.add_argument("--output", type=Path, default=project / "results" / "sampling_validation.json")
    args = parser.parse_args()

    result = validate(args.data_dir, load_config(args.config), args.rows_per_file)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    if result["nested_violations"] or result["repeatability_violations"] or not result["all_five_months_covered"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
