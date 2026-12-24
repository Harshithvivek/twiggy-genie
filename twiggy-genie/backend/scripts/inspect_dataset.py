from __future__ import annotations

import argparse
import csv
import json
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any


BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_DIR.parent
WORKSPACE_ROOT = PROJECT_ROOT.parent
DATASET_CANDIDATES = (
    PROJECT_ROOT / "dataset",
    WORKSPACE_ROOT / "dataset",
    BACKEND_DIR / "dataset",
)


def find_dataset_dir() -> Path:
    for candidate in DATASET_CANDIDATES:
        if candidate.is_dir():
            return candidate
    return DATASET_CANDIDATES[0]


def _json_groups(value: Any, source: str) -> Iterator[tuple[str, list[dict[str, Any]]]]:
    if isinstance(value, list):
        yield source, [item for item in value if isinstance(item, dict)]
        return
    if isinstance(value, dict):
        groups = [
            (key, items)
            for key, items in value.items()
            if isinstance(items, list) and all(isinstance(item, dict) for item in items)
        ]
        if groups:
            for name, items in groups:
                yield f"{source} :: {name}", items
        else:
            yield source, [value]


def _nested_json_keys(record: dict[str, Any], prefix: str = "") -> set[str]:
    keys: set[str] = set()
    for key, value in record.items():
        path = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            keys.update(_nested_json_keys(value, path))
        elif isinstance(value, list) and value and isinstance(value[0], dict):
            keys.update(_nested_json_keys(value[0], f"{path}[]"))
    return keys


def _relationship_keys(records: list[dict[str, Any]]) -> list[str]:
    keys = sorted({str(key) for record in records for key in record})
    return [key for key in keys if "restaurant" in key.lower() and "id" in key.lower()]


def _identifier_keys(records: list[dict[str, Any]]) -> list[str]:
    keys = sorted({str(key) for record in records for key in record})
    return [key for key in keys if "id" in key.lower()]


def inspect_dataset(dataset_dir: Path) -> int:
    if not dataset_dir.is_dir():
        print(f"Dataset directory not found: {dataset_dir}", file=sys.stderr)
        return 2

    files = sorted(
        path
        for path in dataset_dir.rglob("*")
        if path.is_file() and path.suffix.lower() in {".json", ".csv"}
    )
    if not files:
        print(f"No JSON or CSV files found in: {dataset_dir}", file=sys.stderr)
        return 2

    print(f"Dataset directory: {dataset_dir}")
    print(f"Files found: {len(files)}")
    all_records: list[tuple[str, list[dict[str, Any]]]] = []
    errors = 0

    for path in files:
        relative = path.relative_to(dataset_dir)
        print(f"\nFile: {relative}")
        try:
            if path.suffix.lower() == ".csv":
                with path.open("r", encoding="utf-8-sig", newline="") as stream:
                    records = list(csv.DictReader(stream))
                groups = [(str(relative), records)]
            else:
                with path.open("r", encoding="utf-8") as stream:
                    groups = list(_json_groups(json.load(stream), str(relative)))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, csv.Error) as exc:
            print(f"  Could not read file: {exc}", file=sys.stderr)
            errors += 1
            continue

        for group_name, records in groups:
            keys = sorted({str(key) for record in records for key in record})
            nested_keys = sorted(
                {key for record in records for key in _nested_json_keys(record)}
            )
            print(f"  Records ({group_name}): {len(records)}")
            print(f"  Columns/keys: {keys}")
            print(f"  Nested JSON keys: {nested_keys}")
            for index, record in enumerate(records[:2], start=1):
                print(f"  Sample {index}: {json.dumps(record, ensure_ascii=False, default=str)}")
            relation_keys = _relationship_keys(records)
            if relation_keys:
                print(f"  Restaurant ID relationship fields: {relation_keys}")
            all_records.append((group_name, records))

    restaurant_groups = [
        records
        for name, records in all_records
        if "restaurant" in name.lower() and records
    ]
    dish_groups = [
        records for name, records in all_records if "dish" in name.lower() and records
    ]
    restaurant_id_keys = sorted(
        {key for records in restaurant_groups for key in _identifier_keys(records)}
    )
    dish_restaurant_keys = sorted(
        {
            key
            for _, records in all_records
            for record in records
            for key in record
            if "restaurant" in str(key).lower() and "id" in str(key).lower()
        }
    )
    print("\nRelationship inspection:")
    print(f"  Observed restaurant identifier keys: {restaurant_id_keys}")
    print(f"  Observed restaurant reference keys: {dish_restaurant_keys}")
    matches: list[tuple[str, str, int]] = []
    for restaurant_records in restaurant_groups:
        for restaurant_key in _identifier_keys(restaurant_records):
            restaurant_ids = {
                str(record[restaurant_key])
                for record in restaurant_records
                if record.get(restaurant_key) not in (None, "")
            }
            for dish_records in dish_groups:
                for reference_key in _relationship_keys(dish_records):
                    linked_ids = {
                        str(record[reference_key])
                        for record in dish_records
                        if record.get(reference_key) not in (None, "")
                    }
                    overlap = len(restaurant_ids & linked_ids)
                    if overlap:
                        matches.append((restaurant_key, reference_key, overlap))
    if matches:
        for restaurant_key, reference_key, overlap in sorted(set(matches)):
            print(
                f"  Matching ID values: restaurant.{restaurant_key} -> "
                f"dish.{reference_key} ({overlap} shared values)"
            )
    else:
        print(
            "  No matching restaurant/dish ID values detected from fields "
            "whose observed names contain 'id'."
        )
    if errors:
        print(f"\nUnreadable files: {errors}", file=sys.stderr)
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Inspect JSON and CSV dataset files without assuming a schema."
    )
    parser.add_argument(
        "--dataset-dir",
        type=Path,
        default=find_dataset_dir(),
        help="Dataset folder (defaults to the first existing project/workspace dataset folder).",
    )
    args = parser.parse_args()
    return inspect_dataset(args.dataset_dir.resolve())


if __name__ == "__main__":
    raise SystemExit(main())
