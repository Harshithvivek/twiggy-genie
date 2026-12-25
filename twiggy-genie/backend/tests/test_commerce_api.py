from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from decimal import Decimal

import pytest
from dotenv import load_dotenv
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session


BACKEND_DIR = os.path.dirname(os.path.dirname(__file__))
load_dotenv(os.path.join(BACKEND_DIR, ".env"))
pytestmark = pytest.mark.skipif(
    not os.getenv("DATABASE_URL"),
    reason="Commerce API tests require PostgreSQL configured in backend/.env.",
)


@pytest.fixture
def db_session() -> Iterator[Session]:
    from app.database import engine

    connection = engine.connect()
    transaction = connection.begin()
    session = Session(
        bind=connection,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture
def api(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("JWT_SECRET_KEY", "commerce-api-tests-only-secret-key-123456")
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("SIMULATOR_TOKEN", "commerce-api-tests-simulator-token")
    from app.database import get_db
    from app.main import app

    def override_db() -> Iterator[Session]:
        try:
            yield db_session
        except Exception:
            db_session.rollback()
            raise

    app.dependency_overrides[get_db] = override_db
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.clear()


@pytest.fixture
def catalog(db_session: Session) -> dict[str, int]:
    from app.models import Dish, Restaurant

    suffix = uuid.uuid4().hex
    restaurant = Restaurant(
        external_id=f"api-test-restaurant-{suffix}",
        name="Commerce API test kitchen",
        city="Commerce City",
        cuisine=["Italian"],
        rating=Decimal("4.50"),
        delivery_eta_minutes=25,
        is_open=True,
    )
    second_restaurant = Restaurant(
        external_id=f"api-test-restaurant-2-{suffix}",
        name="Second API test kitchen",
        city="Commerce City",
        cuisine=["Italian"],
        rating=Decimal("4.00"),
        delivery_eta_minutes=35,
        is_open=True,
    )
    closed_restaurant = Restaurant(
        external_id=f"api-test-restaurant-closed-{suffix}",
        name="Closed API test kitchen",
        city="Commerce City",
        cuisine=["Italian"],
        is_open=False,
    )
    veg_dish = Dish(
        external_id=f"api-test-dish-veg-{suffix}",
        name="Test Veg Pasta",
        price=Decimal("12.50"),
        veg_type="veg",
        is_veg=True,
        is_jain_friendly=True,
        allergens=[],
        restaurant=restaurant,
    )
    allergen_dish = Dish(
        external_id=f"api-test-dish-allergen-{suffix}",
        name="Test Peanut Curry",
        price=Decimal("8.25"),
        veg_type="veg",
        is_veg=True,
        allergens=["peanut"],
        restaurant=restaurant,
    )
    nonveg_dish = Dish(
        external_id=f"api-test-dish-nonveg-{suffix}",
        name="Test Chicken",
        price=Decimal("15.00"),
        veg_type="nonveg",
        is_veg=False,
        allergens=[],
        restaurant=restaurant,
    )
    second_dish = Dish(
        external_id=f"api-test-dish-second-{suffix}",
        name="Second Restaurant Salad",
        price=Decimal("7.00"),
        veg_type="veg",
        is_veg=True,
        allergens=[],
        restaurant=second_restaurant,
    )
    closed_dish = Dish(
        external_id=f"api-test-dish-closed-{suffix}",
        name="Closed Restaurant Dish",
        price=Decimal("5.00"),
        veg_type="veg",
        is_veg=True,
        allergens=[],
        restaurant=closed_restaurant,
    )
    db_session.add_all(
        [restaurant, second_restaurant, closed_restaurant, veg_dish, allergen_dish, nonveg_dish, second_dish, closed_dish]
    )
    db_session.flush()
    return {
        "restaurant": restaurant.id,
        "second_restaurant": second_restaurant.id,
        "closed_restaurant": closed_restaurant.id,
        "veg": veg_dish.id,
        "allergen": allergen_dish.id,
        "nonveg": nonveg_dish.id,
        "second_dish": second_dish.id,
        "closed_dish": closed_dish.id,
    }


def register(api: TestClient, email: str | None = None) -> tuple[int, str]:
    email = email or f"{uuid.uuid4().hex}@example.test"
    response = api.post(
        "/api/auth/register",
        json={"email": email, "password": "valid-test-password-123", "name": "Test Customer"},
    )
    assert response.status_code == 201
    assert "password_hash" not in response.json()
    user_id = response.json()["id"]
    login_response = api.post(
        "/api/auth/login",
        json={"email": email, "password": "valid-test-password-123"},
    )
    assert login_response.status_code == 200
    return user_id, login_response.json()["access_token"]


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def set_profile(
    api: TestClient,
    token: str,
    *,
    diet: str = "veg",
    allergens: list[str] | None = None,
) -> Any:
    return api.put(
        "/api/profile",
        headers=auth(token),
        json={
            "name": "Test Customer",
            "address": "1 Test Street",
            "city": "Commerce City",
            "diet": diet,
            "allergens": allergens or [],
            "default_budget": "50.00",
        },
    )


def test_registration_login_and_jwt_authentication(api: TestClient) -> None:
    user_id, token = register(api)
    assert api.get("/api/auth/me", headers=auth(token)).json()["id"] == user_id
    assert api.get("/api/auth/me").status_code == 401
    assert api.get("/api/auth/me", headers=auth("invalid.jwt.value")).status_code == 401
    assert api.post(
        "/api/auth/login",
        json={"email": "wrong@example.test", "password": "incorrect-password"},
    ).status_code == 401


def test_duplicate_registration_is_case_insensitive(api: TestClient) -> None:
    email = f"{uuid.uuid4().hex}@example.test"
    register(api, email)
    response = api.post(
        "/api/auth/register",
        json={"email": email.upper(), "password": "different-valid-password-123"},
    )
    assert response.status_code == 409


def test_profile_get_update_and_user_isolation(api: TestClient) -> None:
    _, first_token = register(api)
    _, second_token = register(api)
    assert api.get("/api/profile", headers=auth(first_token)).json()["diet"] is None
    update = set_profile(api, first_token, diet="jain", allergens=["Peanut"])
    assert update.status_code == 200
    assert update.json()["diet"] == "jain"
    assert update.json()["allergens"] == ["peanut"]
    assert api.get("/api/profile", headers=auth(second_token)).json()["diet"] is None


def test_restaurant_search_menu_and_pagination(
    api: TestClient, catalog: dict[str, int]
) -> None:
    search = api.get(
        "/api/restaurants",
        params={
            "city": "commerce city",
            "cuisine": "Italian",
            "vegetarian_available": "true",
            "min_price": "10",
            "max_price": "13",
            "min_rating": "4",
            "max_delivery_eta": "30",
            "sort_by": "rating",
            "page": "1",
            "page_size": "1",
        },
    )
    assert search.status_code == 200
    assert search.json()["total"] >= 1
    assert len(search.json()["items"]) == 1
    restaurant_id = catalog["restaurant"]
    assert api.get(f"/api/restaurants/{restaurant_id}").status_code == 200
    menu = api.get(f"/api/restaurants/{restaurant_id}/menu")
    assert menu.status_code == 200
    assert {dish["id"] for dish in menu.json()} >= {catalog["veg"], catalog["allergen"]}


def test_cart_prices_quantities_clear_and_ownership(
    api: TestClient, catalog: dict[str, int]
) -> None:
    _, first_token = register(api)
    _, second_token = register(api)
    set_profile(api, first_token)
    set_profile(api, second_token)
    added = api.post(
        "/api/cart/items",
        headers=auth(first_token),
        json={"dish_id": catalog["veg"], "quantity": 2, "unit_price": "0.01"},
    )
    assert added.status_code == 201
    item = added.json()["items"][0]
    assert item["unit_price"] == "12.50"
    assert added.json()["subtotal"] == "25.00"
    assert api.get("/api/cart", headers=auth(second_token)).json()["items"] == []
    assert api.put(
        f"/api/cart/items/{item['id']}",
        headers=auth(second_token),
        json={"quantity": 3},
    ).status_code == 404
    update = api.put(
        f"/api/cart/items/{item['id']}",
        headers=auth(first_token),
        json={"quantity": 3},
    )
    assert update.status_code == 200
    assert update.json()["subtotal"] == "37.50"
    assert api.delete("/api/cart", headers=auth(first_token)).status_code == 204
    assert api.get("/api/cart", headers=auth(first_token)).json()["items"] == []


def test_cart_rejects_mixed_restaurants_and_closed_restaurant(
    api: TestClient, catalog: dict[str, int]
) -> None:
    _, token = register(api)
    set_profile(api, token)
    assert api.post(
        "/api/cart/items", headers=auth(token), json={"dish_id": catalog["veg"], "quantity": 1}
    ).status_code == 201
    assert api.post(
        "/api/cart/items",
        headers=auth(token),
        json={"dish_id": catalog["second_dish"], "quantity": 1},
    ).status_code == 409
    assert api.post(
        "/api/cart/items",
        headers=auth(token),
        json={"dish_id": catalog["closed_dish"], "quantity": 1},
    ).status_code == 409


def test_order_preview_confirmation_placement_tracking_and_cancellation(
    api: TestClient, catalog: dict[str, int], db_session: Session
) -> None:
    from app.models import Dish

    _, token = register(api)
    set_profile(api, token)
    api.post(
        "/api/cart/items", headers=auth(token), json={"dish_id": catalog["veg"], "quantity": 2}
    )
    db_session.scalar(select(Dish).where(Dish.id == catalog["veg"])).price = Decimal("13.00")
    preview = api.post("/api/orders/preview", headers=auth(token), json={})
    assert preview.status_code == 200
    assert preview.json()["subtotal"] == "26.00"
    assert preview.json()["total"] == "26.00"
    assert api.get("/api/orders", headers=auth(token)).json()["total"] == 0
    placed = api.post(
        "/api/orders",
        headers=auth(token),
        json={"confirmation_id": preview.json()["confirmation_id"], "confirm": True},
    )
    assert placed.status_code == 201
    assert placed.json()["total_amount"] == "26.00"
    order_id = placed.json()["id"]
    assert placed.json()["status"] == "PLACED"
    assert api.get(f"/api/orders/{order_id}", headers=auth(token)).json()["status"] == "PLACED"
    assert api.post(
        "/api/orders",
        headers=auth(token),
        json={"confirmation_id": preview.json()["confirmation_id"], "confirm": True},
    ).status_code == 409
    cancelled = api.post(f"/api/orders/{order_id}/cancel", headers=auth(token))
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"
    assert api.post(f"/api/orders/{order_id}/cancel", headers=auth(token)).status_code == 409


def test_order_refuses_allergens_diet_mismatch_and_closed_restaurant(
    api: TestClient, catalog: dict[str, int]
) -> None:
    _, token = register(api)
    set_profile(api, token, allergens=["peanut"])
    assert api.post(
        "/api/cart/items",
        headers=auth(token),
        json={"dish_id": catalog["allergen"], "quantity": 1},
    ).status_code == 409
    set_profile(api, token, diet="veg", allergens=[])
    assert api.post(
        "/api/cart/items",
        headers=auth(token),
        json={"dish_id": catalog["nonveg"], "quantity": 1},
    ).status_code == 409
    assert api.post(
        "/api/cart/items",
        headers=auth(token),
        json={"dish_id": catalog["closed_dish"], "quantity": 1},
    ).status_code == 409


def test_order_confirmation_expires_when_catalog_price_changes(
    api: TestClient, catalog: dict[str, int], db_session: Session
) -> None:
    from app.models import Dish

    _, token = register(api)
    set_profile(api, token)
    api.post(
        "/api/cart/items", headers=auth(token), json={"dish_id": catalog["veg"], "quantity": 1}
    )
    confirmation = api.post("/api/orders/preview", headers=auth(token), json={}).json()
    dish = db_session.scalar(select(Dish).where(Dish.id == catalog["veg"]))
    dish.price = Decimal("14.00")
    db_session.commit()
    order = api.post(
        "/api/orders",
        headers=auth(token),
        json={"confirmation_id": confirmation["confirmation_id"], "confirm": True},
    )
    assert order.status_code == 409
    refreshed_preview = api.post("/api/orders/preview", headers=auth(token), json={})
    assert refreshed_preview.json()["total"] == "14.00"


def test_orders_are_private_and_confirmation_is_bound_to_owner(
    api: TestClient, catalog: dict[str, int]
) -> None:
    _, first_token = register(api)
    _, second_token = register(api)
    set_profile(api, first_token)
    set_profile(api, second_token)
    api.post(
        "/api/cart/items", headers=auth(first_token), json={"dish_id": catalog["veg"], "quantity": 1}
    )
    preview = api.post("/api/orders/preview", headers=auth(first_token), json={}).json()
    assert api.post(
        "/api/orders",
        headers=auth(second_token),
        json={"confirmation_id": preview["confirmation_id"], "confirm": True},
    ).status_code == 404
    placed = api.post(
        "/api/orders",
        headers=auth(first_token),
        json={"confirmation_id": preview["confirmation_id"], "confirm": True},
    )
    order_id = placed.json()["id"]
    assert api.get(f"/api/orders/{order_id}", headers=auth(second_token)).status_code == 404


def test_development_simulator_advances_only_valid_lifecycle_steps(
    api: TestClient, catalog: dict[str, int]
) -> None:
    _, token = register(api)
    set_profile(api, token)
    api.post(
        "/api/cart/items", headers=auth(token), json={"dish_id": catalog["veg"], "quantity": 1}
    )
    preview = api.post("/api/orders/preview", headers=auth(token), json={}).json()
    order = api.post(
        "/api/orders",
        headers=auth(token),
        json={"confirmation_id": preview["confirmation_id"], "confirm": True},
    ).json()
    url = f"/api/dev/orders/{order['id']}/advance"
    advanced = api.post(url, headers={"X-Simulator-Token": "commerce-api-tests-simulator-token"})
    assert advanced.status_code == 200
    assert advanced.json()["status"] == "ACCEPTED"
    assert api.post(f"/api/orders/{order['id']}/cancel", headers=auth(token)).status_code == 409
    for expected in ("PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"):
        advanced = api.post(url, headers={"X-Simulator-Token": "commerce-api-tests-simulator-token"})
        assert advanced.status_code == 200
        assert advanced.json()["status"] == expected
    assert api.post(
        url, headers={"X-Simulator-Token": "commerce-api-tests-simulator-token"}
    ).status_code == 409
    assert api.post(url).status_code == 401
    assert api.post(f"/api/dev/orders/{order['id'] + 100000}/advance", headers={"X-Simulator-Token": "commerce-api-tests-simulator-token"}).status_code == 404
