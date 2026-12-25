from __future__ import annotations

from decimal import Decimal
from typing import Literal

from fastapi import HTTPException
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.fastmcp import FastMCP
from mcp.server.auth.settings import AuthSettings
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import Cart, CartItem, Dish, Restaurant, User
from app.routes.orders import preview_order as preview_order_route
from app.routes.orders import place_order as place_order_route
from app.routes.orders import get_order as get_order_route
from app.routes.orders import cancel_order as cancel_order_route
from app.routes.cart import add_cart_item, get_cart, update_cart_item
from app.schemas import (
    CartItemRequest,
    CartItemUpdate,
    OrderPlaceRequest,
    OrderPreviewRequest,
)
from app.security import decode_access_token


class TwiggyTokenVerifier(TokenVerifier):
    async def verify_token(self, token: str) -> AccessToken | None:
        try:
            user_id = decode_access_token(token)
        except Exception:
            return None
        db = SessionLocal()
        try:
            if db.get(User, user_id) is None:
                return None
        finally:
            db.close()
        return AccessToken(
            token=token,
            client_id=str(user_id),
            subject=str(user_id),
            scopes=["twiggy"],
        )


auth_settings = AuthSettings(
    issuer_url="http://127.0.0.1:8000",
    required_scopes=["twiggy"],
    resource_server_url="http://127.0.0.1:8000",
    validate_token_resource=False,
)

mcp = FastMCP(
    "Twiggy Genie Commerce",
    instructions="Food discovery and ordering tools for authenticated Twiggy customers.",
    token_verifier=TwiggyTokenVerifier(),
    auth=auth_settings,
    streamable_http_path="/",
    json_response=True,
    stateless_http=True,
)


def _authenticated_user(db: Session) -> User:
    access_token = get_access_token()
    if access_token is None or access_token.subject is None:
        raise HTTPException(status_code=401, detail="Valid MCP bearer authentication is required.")
    user = db.get(User, int(access_token.subject))
    if user is None:
        raise HTTPException(status_code=401, detail="Authenticated MCP user was not found.")
    return user


def _error(exc: Exception) -> dict:
    if isinstance(exc, HTTPException):
        return {"ok": False, "error": exc.detail, "status": exc.status_code}
    return {"ok": False, "error": "The MCP operation could not be completed safely.", "status": 500}


@mcp.tool(
    name="search_restaurants",
    description="Search imported restaurants using city, cuisine, diet, budget, rating and delivery ETA.",
)
def search_restaurants(
    city: str | None = None,
    cuisine: str | None = None,
    diet: Literal["veg", "jain", "eggetarian", "nonveg"] | None = None,
    budget: float | None = None,
    minimum_rating: float | None = None,
    maximum_delivery_eta: int | None = None,
) -> dict:
    db = SessionLocal()
    try:
        query = select(Restaurant)
        if city:
            query = query.where(Restaurant.city.ilike(f"%{city.strip()}%"))
        if cuisine:
            query = query.where(Restaurant.cuisine.contains([cuisine.strip()]))
        if minimum_rating is not None:
            query = query.where(Restaurant.rating >= Decimal(str(minimum_rating)))
        if maximum_delivery_eta is not None:
            query = query.where(
                Restaurant.delivery_eta_minutes.is_not(None),
                Restaurant.delivery_eta_minutes <= maximum_delivery_eta,
            )
        restaurants = db.scalars(query.order_by(Restaurant.rating.desc(), Restaurant.name).limit(50)).all()
        result = []
        for restaurant in restaurants:
            dish_query = select(Dish).where(Dish.restaurant_id == restaurant.id, Dish.is_available.is_(True))
            if diet == "veg":
                dish_query = dish_query.where(Dish.is_veg.is_(True), Dish.veg_type == "veg")
            elif diet == "jain":
                dish_query = dish_query.where(Dish.is_jain_friendly.is_(True))
            elif diet == "eggetarian":
                dish_query = dish_query.where(Dish.veg_type.in_(["veg", "egg"]))
            elif diet == "nonveg":
                dish_query = dish_query.where(Dish.veg_type == "nonveg")
            if budget is not None:
                dish_query = dish_query.where(Dish.price <= Decimal(str(budget)))
            dishes = db.scalars(dish_query.order_by(Dish.price, Dish.name).limit(5)).all()
            if diet is not None and not dishes:
                continue
            result.append({
                "restaurant_id": restaurant.id,
                "name": restaurant.name,
                "cuisine": restaurant.cuisine,
                "rating": float(restaurant.rating),
                "price_band": restaurant.price_band,
                "is_open": restaurant.is_open,
                "delivery_eta_minutes": restaurant.delivery_eta_minutes,
                "relevant_menu": [
                    {"dish_id": dish.id, "name": dish.name, "price": str(dish.price), "is_veg": dish.is_veg}
                    for dish in dishes
                ],
            })
        return {"ok": True, "count": len(result), "restaurants": result}
    except Exception as exc:
        return _error(exc)
    finally:
        db.close()


@mcp.tool(name="get_menu", description="Retrieve a restaurant menu and dish safety metadata.")
def get_menu(restaurant_id: int) -> dict:
    db = SessionLocal()
    try:
        restaurant = db.get(Restaurant, restaurant_id)
        if restaurant is None:
            return {"ok": False, "error": "Restaurant not found.", "status": 404}
        dishes = db.scalars(
            select(Dish).where(Dish.restaurant_id == restaurant_id).order_by(Dish.name, Dish.id)
        ).all()
        return {
            "ok": True,
            "restaurant": {"restaurant_id": restaurant.id, "name": restaurant.name, "is_open": restaurant.is_open},
            "menu": [
                {
                    "dish_id": dish.id,
                    "name": dish.name,
                    "price": str(dish.price),
                    "description": dish.description,
                    "vegetarian_type": dish.veg_type,
                    "allergens": dish.allergens,
                    "is_available": dish.is_available,
                    "is_jain_friendly": dish.is_jain_friendly,
                }
                for dish in dishes
            ],
        }
    except Exception as exc:
        return _error(exc)
    finally:
        db.close()


@mcp.tool(name="add_to_cart", description="Set an available dish quantity in the authenticated user's cart.")
def add_to_cart(dish_id: int, quantity: int) -> dict:
    db = SessionLocal()
    try:
        user = _authenticated_user(db)
        cart = db.scalar(
            select(Cart).where(Cart.user_id == user.id, Cart.status == "open").order_by(Cart.id)
        )
        if cart is not None:
            item = db.scalar(
                select(CartItem).where(CartItem.cart_id == cart.id, CartItem.dish_id == dish_id)
            )
            if item is not None:
                response = update_cart_item(
                    item.id,
                    CartItemUpdate(quantity=quantity),
                    current_user=user,
                    db=db,
                )
                return {"ok": True, "cart": response.model_dump(mode="json")}
        response = add_cart_item(
            CartItemRequest(dish_id=dish_id, quantity=quantity),
            current_user=user,
            db=db,
        )
        return {"ok": True, "cart": response.model_dump(mode="json")}
    except Exception as exc:
        return _error(exc)
    finally:
        db.close()


@mcp.tool(name="view_cart", description="View the authenticated user's database-priced cart and totals.")
def view_cart() -> dict:
    db = SessionLocal()
    try:
        user = _authenticated_user(db)
        response = get_cart(current_user=user, db=db)
        data = response.model_dump(mode="json")
        data["applicable_charges"] = {"delivery_fee": "0.00"}
        data["total"] = data["subtotal"]
        return {"ok": True, **data}
    except Exception as exc:
        return _error(exc)
    finally:
        db.close()


@mcp.tool(name="preview_order", description="Validate the cart and create a user-bound expiring order confirmation.")
def preview_order(delivery_address: str | None = None) -> dict:
    db = SessionLocal()
    try:
        user = _authenticated_user(db)
        response = preview_order_route(
            OrderPreviewRequest(delivery_address=delivery_address),
            current_user=user,
            db=db,
        )
        return {"ok": True, "preview": response.model_dump(mode="json")}
    except Exception as exc:
        return _error(exc)
    finally:
        db.close()


@mcp.tool(name="place_order", description="Place an order only with an explicit valid confirmation token.")
def place_order(confirmation_token: str) -> dict:
    db = SessionLocal()
    try:
        user = _authenticated_user(db)
        response = place_order_route(
            OrderPlaceRequest(confirmation_id=confirmation_token, confirm=True),
            current_user=user,
            db=db,
        )
        return {"ok": True, "order": response.model_dump(mode="json")}
    except Exception as exc:
        return _error(exc)
    finally:
        db.close()


@mcp.tool(name="track_order", description="Retrieve an order only if it belongs to the authenticated user.")
def track_order(order_id: int) -> dict:
    db = SessionLocal()
    try:
        user = _authenticated_user(db)
        response = get_order_route(order_id=order_id, current_user=user, db=db)
        return {"ok": True, "order": response.model_dump(mode="json")}
    except Exception as exc:
        return _error(exc)
    finally:
        db.close()


@mcp.tool(name="cancel_order", description="Cancel an owned eligible order.")
def cancel_order(order_id: int) -> dict:
    db = SessionLocal()
    try:
        user = _authenticated_user(db)
        response = cancel_order_route(order_id=order_id, current_user=user, db=db)
        return {"ok": True, "order": response.model_dump(mode="json")}
    except Exception as exc:
        return _error(exc)
    finally:
        db.close()
