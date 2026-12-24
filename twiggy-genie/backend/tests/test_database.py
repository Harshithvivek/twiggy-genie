from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from dotenv import load_dotenv


BACKEND_DIR = Path(__file__).resolve().parents[1]
load_dotenv(BACKEND_DIR / ".env")
pytestmark = pytest.mark.skipif(
    not os.getenv("DATABASE_URL"),
    reason="PostgreSQL integration tests require DATABASE_URL in backend/.env.",
)


@pytest.fixture(scope="module")
def database() -> Iterator[dict[str, Any]]:
    from sqlalchemy import inspect
    from sqlalchemy.orm import Session

    from app.database import SessionLocal, engine, init_db, verify_database_connection
    from app.models import Dish, Restaurant

    verify_database_connection()
    init_db()
    yield {
        "Dish": Dish,
        "Restaurant": Restaurant,
        "Session": Session,
        "SessionLocal": SessionLocal,
        "engine": engine,
        "inspect": inspect,
    }


@pytest.fixture
def db_session(database: dict[str, Any]) -> Iterator[Any]:
    session = database["SessionLocal"]()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


def _restaurant(model: Any) -> Any:
    suffix = uuid.uuid4().hex
    return model(
        external_id=f"test-restaurant-{suffix}",
        name="Database test restaurant",
        city="Test City",
        cuisine=["test"],
    )


def test_postgresql_connectivity(database: dict[str, Any]) -> None:
    assert database["engine"].dialect.name == "postgresql"


def test_table_creation(database: dict[str, Any]) -> None:
    actual_tables = set(database["inspect"](database["engine"]).get_table_names())
    assert {
        "users",
        "user_profiles",
        "restaurants",
        "dishes",
        "carts",
        "cart_items",
        "orders",
        "order_items",
        "confirmations",
    }.issubset(actual_tables)


def test_restaurant_insertion(database: dict[str, Any], db_session: Any) -> None:
    restaurant = _restaurant(database["Restaurant"])
    db_session.add(restaurant)
    db_session.flush()

    assert restaurant.id is not None
    assert db_session.get(database["Restaurant"], restaurant.id) is restaurant


def test_dish_insertion_and_restaurant_relationship(
    database: dict[str, Any], db_session: Any
) -> None:
    restaurant = _restaurant(database["Restaurant"])
    dish = database["Dish"](
        external_id=f"test-dish-{uuid.uuid4().hex}",
        name="Database test dish",
        price=Decimal("12.50"),
        restaurant=restaurant,
    )
    db_session.add(dish)
    db_session.flush()

    assert dish.restaurant_id == restaurant.id
    assert dish in restaurant.dishes
    assert db_session.get(database["Dish"], dish.id).restaurant is restaurant


def test_duplicate_external_restaurant_id_is_rejected(
    database: dict[str, Any], db_session: Any
) -> None:
    restaurant = _restaurant(database["Restaurant"])
    db_session.add(restaurant)
    db_session.flush()
    duplicate = _restaurant(database["Restaurant"])
    duplicate.external_id = restaurant.external_id
    db_session.add(duplicate)

    from sqlalchemy.exc import IntegrityError

    with pytest.raises(IntegrityError):
        db_session.flush()


def test_dataset_import_counts_and_idempotency(database: dict[str, Any]) -> None:
    dataset_dir_value = os.getenv("TWIGGY_DATASET_DIR")
    if not dataset_dir_value:
        pytest.skip("Set TWIGGY_DATASET_DIR to run the dataset import integration test.")
    assert database["engine"].dialect.name == "postgresql"

    from scripts.seed_database import import_dataset

    dataset_dir = Path(dataset_dir_value)
    first_run = import_dataset(dataset_dir)
    assert first_run.restaurants.input_count == 120
    assert first_run.dishes.input_count == 3000
    assert first_run.database_restaurants == 120
    assert first_run.database_dishes == 3000
    assert not first_run.restaurants.failures
    assert not first_run.dishes.failures

    second_run = import_dataset(dataset_dir)
    assert second_run.restaurants.inserted == 0
    assert second_run.restaurants.skipped == 120
    assert second_run.dishes.inserted == 0
    assert second_run.dishes.skipped == 3000
    assert second_run.database_restaurants == 120
    assert second_run.database_dishes == 3000
