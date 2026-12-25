from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models import Cart, CartItem, User
from app.schemas import CartItemRequest, CartItemUpdate, CartResponse
from app.services.commerce import (
    cart_response,
    get_open_cart,
    require_available_dish,
    validate_dietary_safety,
)


router = APIRouter(prefix="/api/cart", tags=["cart"])


@router.get(
    "",
    response_model=CartResponse,
    summary="Get my cart",
    description="Return the authenticated customer's open cart and database-priced totals.",
)
def get_cart(
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> CartResponse:
    return cart_response(get_open_cart(db, current_user.id))


@router.post(
    "/items",
    response_model=CartResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add a dish to my cart",
    description="Add an available dish using its current database price. One cart can contain dishes from only one restaurant.",
)
def add_cart_item(
    payload: CartItemRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartResponse:
    dish = require_available_dish(db, payload.dish_id)
    validate_dietary_safety(db, current_user.id, [dish])
    cart = get_open_cart(db, current_user.id, create=True)
    existing_restaurant_ids = {item.dish.restaurant_id for item in cart.items}
    if existing_restaurant_ids and existing_restaurant_ids != {dish.restaurant_id}:
        raise HTTPException(status_code=409, detail="A cart cannot mix dishes from different restaurants.")
    item = next((value for value in cart.items if value.dish_id == dish.id), None)
    if item is None:
        item = CartItem(cart_id=cart.id, dish_id=dish.id, quantity=payload.quantity, unit_price=dish.price)
        cart.items.append(item)
    else:
        if item.quantity + payload.quantity > 99:
            raise HTTPException(status_code=422, detail="Cart item quantity cannot exceed 99.")
        item.quantity += payload.quantity
        item.unit_price = dish.price
    db.commit()
    return cart_response(get_open_cart(db, current_user.id))


@router.put(
    "/items/{item_id}",
    response_model=CartResponse,
    summary="Update a cart item quantity",
    description="Set the quantity of an item owned by the authenticated customer's open cart.",
)
def update_cart_item(
    item_id: int,
    payload: CartItemUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartResponse:
    item = db.scalar(
        select(CartItem)
        .join(Cart)
        .where(
            CartItem.id == item_id,
            Cart.user_id == current_user.id,
            Cart.status == "open",
        )
        .with_for_update()
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Cart item not found.")
    dish = require_available_dish(db, item.dish_id)
    validate_dietary_safety(db, current_user.id, [dish])
    item.quantity = payload.quantity
    item.unit_price = dish.price
    db.commit()
    return cart_response(get_open_cart(db, current_user.id))


@router.delete(
    "/items/{item_id}",
    response_model=CartResponse,
    summary="Remove a cart item",
    description="Remove an item only from the authenticated customer's open cart.",
)
def delete_cart_item(
    item_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartResponse:
    item = db.scalar(
        select(CartItem)
        .join(Cart)
        .where(CartItem.id == item_id, Cart.user_id == current_user.id, Cart.status == "open")
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Cart item not found.")
    cart_id = item.cart_id
    db.delete(item)
    db.commit()
    cart = db.scalar(
        select(Cart)
        .where(Cart.id == cart_id, Cart.user_id == current_user.id, Cart.status == "open")
    )
    if cart is None:
        return cart_response(None)
    return cart_response(get_open_cart(db, current_user.id))


@router.delete(
    "",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Clear my cart",
    description="Delete all items and the open cart belonging to the authenticated customer.",
)
def delete_cart(
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> Response:
    cart = db.scalar(
        select(Cart).where(Cart.user_id == current_user.id, Cart.status == "open").with_for_update()
    )
    if cart is not None:
        db.delete(cart)
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
