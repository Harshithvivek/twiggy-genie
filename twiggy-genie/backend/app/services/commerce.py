from __future__ import annotations

from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models import Cart, CartItem, Dish, Restaurant, UserProfile
from app.schemas import CartItemResponse, CartResponse


ZERO = Decimal("0.00")


def get_open_cart(db: Session, user_id: int, *, create: bool = False) -> Cart | None:
    cart = db.scalar(
        select(Cart)
        .options(selectinload(Cart.items).selectinload(CartItem.dish))
        .where(Cart.user_id == user_id, Cart.status == "open")
        .order_by(Cart.id)
        .with_for_update()
    )
    if cart is None and create:
        cart = Cart(user_id=user_id, status="open")
        db.add(cart)
        db.flush()
    return cart


def cart_item_response(item: CartItem) -> CartItemResponse:
    current_price = item.dish.price
    item_total = current_price * item.quantity
    return CartItemResponse(
        id=item.id,
        dish_id=item.dish_id,
        dish_name=item.dish.name,
        restaurant_id=item.dish.restaurant_id,
        quantity=item.quantity,
        unit_price=current_price,
        item_total=item_total,
    )


def cart_response(cart: Cart | None) -> CartResponse:
    if cart is None:
        return CartResponse(id=None, restaurant_id=None, items=[], subtotal=ZERO)
    items = [cart_item_response(item) for item in cart.items]
    return CartResponse(
        id=cart.id,
        restaurant_id=items[0].restaurant_id if items else None,
        items=items,
        subtotal=sum((item.item_total for item in items), ZERO),
    )


def require_available_dish(db: Session, dish_id: int) -> Dish:
    dish = db.scalar(
        select(Dish)
        .options(selectinload(Dish.restaurant))
        .where(Dish.id == dish_id)
    )
    if dish is None:
        raise HTTPException(status_code=404, detail="Dish not found.")
    if not dish.is_available:
        raise HTTPException(status_code=409, detail="Dish is not currently available.")
    if not dish.restaurant.is_open:
        raise HTTPException(status_code=409, detail="Restaurant is closed and cannot accept orders.")
    if dish.allergens is None or not isinstance(dish.allergens, list):
        raise HTTPException(
            status_code=409,
            detail="Dish allergen data is incomplete; contact the restaurant before ordering.",
        )
    return dish


def validate_dietary_safety(db: Session, user_id: int, dishes: list[Dish]) -> None:
    profile = db.scalar(select(UserProfile).where(UserProfile.user_id == user_id))
    if profile is None or profile.diet not in {"veg", "jain", "eggetarian", "nonveg"}:
        raise HTTPException(
            status_code=409,
            detail="Set a dietary preference in your profile before adding food to your cart.",
        )
    user_allergens = {str(value).strip().lower() for value in profile.allergens or []}
    for dish in dishes:
        if dish.allergens is None or not isinstance(dish.allergens, list):
            raise HTTPException(
                status_code=409,
                detail=f"Allergen information is incomplete for {dish.name}; it cannot be ordered.",
            )
        dish_allergens = {str(value).strip().lower() for value in dish.allergens}
        conflict = user_allergens.intersection(dish_allergens)
        if conflict:
            raise HTTPException(
                status_code=409,
                detail=f"{dish.name} contains a declared allergen and cannot be ordered.",
            )

        classification = (dish.veg_type or "").strip().lower()
        if classification not in {"veg", "egg", "eggetarian", "nonveg", "non-veg"}:
            raise HTTPException(
                status_code=409,
                detail=f"Dietary classification is missing for {dish.name}; it cannot be ordered.",
            )
        if profile.diet == "veg" and (classification != "veg" or not dish.is_veg):
            raise HTTPException(status_code=409, detail=f"{dish.name} does not meet the veg preference.")
        if profile.diet == "jain" and not dish.is_jain_friendly:
            raise HTTPException(status_code=409, detail=f"{dish.name} is not marked Jain-friendly.")
        if profile.diet == "eggetarian" and classification not in {"veg", "egg", "eggetarian"}:
            raise HTTPException(
                status_code=409, detail=f"{dish.name} does not meet the eggetarian preference."
            )


def require_open_restaurant(db: Session, restaurant_id: int) -> Restaurant:
    restaurant = db.get(Restaurant, restaurant_id)
    if restaurant is None:
        raise HTTPException(status_code=404, detail="Restaurant not found.")
    if not restaurant.is_open:
        raise HTTPException(status_code=409, detail="Restaurant is closed and cannot accept orders.")
    return restaurant
