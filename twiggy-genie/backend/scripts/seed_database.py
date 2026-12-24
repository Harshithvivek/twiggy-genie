from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database import SessionLocal, verify_database_connection
from app.models import Dish, Restaurant


PROJECT_ROOT = BACKEND_DIR.parent
WORKSPACE_ROOT = PROJECT_ROOT.parent
DATASET_CANDIDATES = (
    BACKEND_DIR / "dataset",
    PROJECT_ROOT / "dataset",
    WORKSPACE_ROOT / "dataset",
)
EXPECTED_RESTAURANTS = 120
EXPECTED_DISHES = 3000


class InvalidDatasetRecord(ValueError):
    pass


@dataclass
class TableImportResult:
    source: Path
    input_count: int
    inserted: int = 0
    skipped: int = 0
    failures: list[str] = field(default_factory=list)


@dataclass
class SeedResult:
    restaurants: TableImportResult
    dishes: TableImportResult
    database_restaurants: int
    database_dishes: int


def find_dataset_dir() -> Path:
    configured = os.getenv("TWIGGY_DATASET_DIR")
    if configured:
        return Path(configured).expanduser()
    for candidate in DATASET_CANDIDATES:
        if candidate.is_dir():
            return candidate
    return DATASET_CANDIDATES[0]


def _read_records(dataset_dir: Path, stem: str) -> tuple[Path, list[dict[str, Any]]]:
    json_path = dataset_dir / f"{stem}.json"
    csv_path = dataset_dir / f"{stem}.csv"
    if json_path.is_file():
        try:
            with json_path.open("r", encoding="utf-8") as stream:
                records = json.load(stream)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"Could not read {json_path.name}: {exc}") from exc
        if not isinstance(records, list) or not all(
            isinstance(record, dict) for record in records
        ):
            raise ValueError(f"{json_path.name} must contain a JSON array of objects.")
        if csv_path.is_file():
            print(f"Using {json_path.name}; ignoring its CSV mirror {csv_path.name}.")
        return json_path, records

    if csv_path.is_file():
        try:
            with csv_path.open("r", encoding="utf-8-sig", newline="") as stream:
                records = list(csv.DictReader(stream))
        except (OSError, UnicodeDecodeError, csv.Error) as exc:
            raise ValueError(f"Could not read {csv_path.name}: {exc}") from exc
        if not records:
            raise ValueError(f"{csv_path.name} contains no data records.")
        return csv_path, records

    raise FileNotFoundError(
        f"Neither {json_path.name} nor {csv_path.name} exists in {dataset_dir}."
    )


def _required_text(record: dict[str, Any], key: str) -> str:
    value = record.get(key)
    if value is None or not str(value).strip():
        raise InvalidDatasetRecord(f"required field {key!r} is missing")
    return str(value).strip()


def _optional_text(value: Any) -> str | None:
    if value is None:
        return None
    text_value = str(value).strip()
    return text_value or None


def _decimal_value(
    value: Any, key: str, *, default: Decimal | None = None
) -> Decimal | None:
    if value is None or value == "":
        return default
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise InvalidDatasetRecord(f"field {key!r} must be a decimal number") from exc
    if not number.is_finite():
        raise InvalidDatasetRecord(f"field {key!r} must be finite")
    return number


def _integer_value(
    value: Any, key: str, *, default: int | None = None
) -> int | None:
    if value is None or value == "":
        return default
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise InvalidDatasetRecord(f"field {key!r} must be an integer") from exc


def _boolean_value(value: Any, key: str, *, default: bool) -> bool:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    if value in (0, 1):
        return bool(value)
    normalized = str(value).strip().lower()
    if normalized in {"true", "1"}:
        return True
    if normalized in {"false", "0"}:
        return False
    raise InvalidDatasetRecord(f"field {key!r} must be true or false")


def _string_list(value: Any, key: str) -> list[str]:
    if value is None or value == "":
        return []
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return []
        if raw.startswith("["):
            try:
                value = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise InvalidDatasetRecord(
                    f"field {key!r} contains invalid JSON"
                ) from exc
        else:
            value = raw.split(";")
    if not isinstance(value, list) or any(
        not isinstance(item, str) or not item.strip() for item in value
    ):
        raise InvalidDatasetRecord(f"field {key!r} must contain a list of strings")
    return [item.strip() for item in value]


def _restaurant_values(record: dict[str, Any]) -> dict[str, Any]:
    cuisine = _optional_text(record.get("cuisine"))
    rating = _decimal_value(record.get("rating"), "rating", default=Decimal("0"))
    latitude = _decimal_value(record.get("lat"), "lat")
    longitude = _decimal_value(record.get("lng"), "lng")
    price_band = _integer_value(record.get("price_band"), "price_band")
    if rating is not None and not Decimal("0") <= rating <= Decimal("5"):
        raise InvalidDatasetRecord("field 'rating' must be between 0 and 5")

    return {
        "external_id": _required_text(record, "id"),
        "name": _required_text(record, "name"),
        "city": _required_text(record, "city"),
        "description": _optional_text(record.get("description")),
        "cuisine": [cuisine] if cuisine else [],
        "rating": rating,
        "latitude": latitude,
        "longitude": longitude,
        "is_open": _boolean_value(record.get("is_open"), "is_open", default=True),
        "open_hours": _optional_text(record.get("open_hours")),
        "price_band": price_band,
    }


def _dish_values(
    record: dict[str, Any], restaurant_ids: dict[str, int]
) -> dict[str, Any]:
    external_restaurant_id = _required_text(record, "restaurant_id")
    restaurant_id = restaurant_ids.get(external_restaurant_id)
    if restaurant_id is None:
        raise InvalidDatasetRecord(
            f"restaurant_id {external_restaurant_id!r} does not match a restaurant"
        )

    veg_type = _optional_text(record.get("veg_type"))
    price = _decimal_value(record.get("price"), "price")
    rating = _decimal_value(record.get("rating"), "rating", default=Decimal("0"))
    spice_level = _integer_value(record.get("spice_level"), "spice_level")
    prep_time = _integer_value(record.get("prep_minutes"), "prep_minutes", default=15)
    if price is None or price < 0:
        raise InvalidDatasetRecord("required field 'price' must be non-negative")
    if rating is not None and not Decimal("0") <= rating <= Decimal("5"):
        raise InvalidDatasetRecord("field 'rating' must be between 0 and 5")
    if spice_level is not None and not 0 <= spice_level <= 5:
        raise InvalidDatasetRecord("field 'spice_level' must be between 0 and 5")
    if prep_time is None or prep_time <= 0:
        raise InvalidDatasetRecord("field 'prep_minutes' must be positive")

    return {
        "external_id": _required_text(record, "id"),
        "restaurant_id": restaurant_id,
        "name": _required_text(record, "name"),
        "veg_type": veg_type,
        "is_veg": veg_type == "veg",
        "is_jain_friendly": _boolean_value(
            record.get("jain_friendly"), "jain_friendly", default=False
        ),
        "spice_level": spice_level,
        "allergens": _string_list(record.get("allergens"), "allergens"),
        "price": price,
        "prep_time": prep_time,
        "rating": rating,
    }


def _record_label(record: dict[str, Any], index: int) -> str:
    external_id = record.get("id")
    return f"id={external_id!r}" if external_id not in (None, "") else f"row={index}"


def _insert_records(
    session: Session,
    records: list[dict[str, Any]],
    model: type[Restaurant] | type[Dish],
    converter: Callable[[dict[str, Any]], dict[str, Any]],
    result: TableImportResult,
) -> None:
    for index, record in enumerate(records, start=1):
        label = _record_label(record, index)
        try:
            values = converter(record)
        except InvalidDatasetRecord as exc:
            result.failures.append(f"{result.source.name} {label}: {exc}")
            continue

        statement = (
            insert(model)
            .values(**values)
            .on_conflict_do_nothing(index_elements=[model.external_id])
            .returning(model.external_id)
        )
        try:
            with session.begin_nested():
                inserted_id = session.scalar(statement)
        except SQLAlchemyError as exc:
            result.failures.append(
                f"{result.source.name} {label}: database rejected record "
                f"({type(exc).__name__})"
            )
            continue

        if inserted_id is None:
            result.skipped += 1
        else:
            result.inserted += 1


def import_dataset(dataset_dir: Path) -> SeedResult:
    if not dataset_dir.is_dir():
        raise FileNotFoundError(f"Dataset directory not found: {dataset_dir}")

    restaurant_source, restaurant_records = _read_records(dataset_dir, "restaurants")
    dish_source, dish_records = _read_records(dataset_dir, "dishes")
    restaurant_result = TableImportResult(restaurant_source, len(restaurant_records))
    dish_result = TableImportResult(dish_source, len(dish_records))

    verify_database_connection()
    with SessionLocal.begin() as session:
        _insert_records(
            session,
            restaurant_records,
            Restaurant,
            _restaurant_values,
            restaurant_result,
        )
        source_restaurant_ids = {
            str(record.get("id")).strip()
            for record in restaurant_records
            if record.get("id") not in (None, "")
        }
        restaurant_ids = {
            external_id: restaurant_id
            for external_id, restaurant_id in session.execute(
                select(Restaurant.external_id, Restaurant.id).where(
                    Restaurant.external_id.in_(source_restaurant_ids)
                )
            )
            if external_id is not None
        }
        _insert_records(
            session,
            dish_records,
            Dish,
            lambda record: _dish_values(record, restaurant_ids),
            dish_result,
        )

    with SessionLocal() as session:
        database_restaurants = session.scalar(
            select(func.count()).select_from(Restaurant)
        ) or 0
        database_dishes = session.scalar(select(func.count()).select_from(Dish)) or 0

    return SeedResult(
        restaurants=restaurant_result,
        dishes=dish_result,
        database_restaurants=database_restaurants,
        database_dishes=database_dishes,
    )


def _print_result(result: SeedResult) -> None:
    for label, table_result in (
        ("restaurants", result.restaurants),
        ("dishes", result.dishes),
    ):
        print(
            f"{label}: input={table_result.input_count}, "
            f"inserted={table_result.inserted}, skipped={table_result.skipped}, "
            f"failed={len(table_result.failures)} ({table_result.source.name})"
        )
        for failure in table_result.failures:
            print(f"  FAILED: {failure}")
    print(
        "Database totals: "
        f"restaurants={result.database_restaurants}, dishes={result.database_dishes}"
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Import the observed Twiggy restaurant and dish dataset into PostgreSQL."
    )
    parser.add_argument(
        "--dataset-dir",
        type=Path,
        default=find_dataset_dir(),
        help="Folder containing restaurants.json/csv and dishes.json/csv.",
    )
    args = parser.parse_args()

    try:
        result = import_dataset(args.dataset_dir.resolve())
    except FileNotFoundError as exc:
        print(f"Dataset import failed: {exc}", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(f"Dataset import failed: {exc}", file=sys.stderr)
        return 2
    except RuntimeError as exc:
        print(f"Dataset import failed: {exc}", file=sys.stderr)
        return 1
    except SQLAlchemyError:
        print(
            "Dataset import failed because PostgreSQL could not complete the transaction.",
            file=sys.stderr,
        )
        return 1

    _print_result(result)
    failed_records = len(result.restaurants.failures) + len(result.dishes.failures)
    expected_counts_match = (
        result.database_restaurants == EXPECTED_RESTAURANTS
        and result.database_dishes == EXPECTED_DISHES
    )
    if failed_records:
        return 1
    if not expected_counts_match:
        print(
            f"Expected database totals are {EXPECTED_RESTAURANTS} restaurants and "
            f"{EXPECTED_DISHES} dishes; no existing records were deleted.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
