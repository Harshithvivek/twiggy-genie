from __future__ import annotations

import os
import secrets
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.dependencies import get_current_user
from app.models import (
    Cart,
    Confirmation,
    Order,
    OrderItem,
    User,
)
from app.schemas import (
    CartItemResponse,
    OrderItemResponse,
    OrderPage,
    OrderPlaceRequest,
    OrderPreviewRequest,
    OrderPreviewResponse,
    OrderResponse,
)
from app.services.commerce import (
    ZERO,
    cart_item_response,
    get_open_cart,
    require_open_restaurant,
    validate_dietary_safety,
)


router = APIRouter(prefix="/api/orders", tags=["orders"])
LIFECYCLE = ("PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED")


def _order_response(order: Order) -> OrderResponse:
    return OrderResponse(
        id=order.id,
        restaurant_id=order.restaurant_id,
        total_amount=order.total_amount,
        status=order.status,
        delivery_address=order.delivery_address,
        created_at=order.created_at,
        items=[
            OrderItemResponse(
                dish_id=item.dish_id,
                dish_name=item.dish_name_snapshot,
                quantity=item.quantity,
                unit_price=item.unit_price,
                item_total=item.unit_price * item.quantity,
            )
            for item in order.items
        ],
    )


def _current_cart_details(db: Session, user: User) -> tuple[Cart, list[CartItemResponse], Decimal, int]:
    cart = get_open_cart(db, user.id)
    if cart is None or not cart.items:
        raise HTTPException(status_code=409, detail="Your cart is empty.")
    restaurant_ids = {item.dish.restaurant_id for item in cart.items}
    if len(restaurant_ids) != 1:
        raise HTTPException(status_code=409, detail="Your cart contains dishes from multiple restaurants.")
    restaurant_id = next(iter(restaurant_ids))
    require_open_restaurant(db, restaurant_id)
    dishes = [item.dish for item in cart.items]
    for dish in dishes:
        if not dish.is_available or not dish.restaurant.is_open:
            raise HTTPException(status_code=409, detail=f"{dish.name} is no longer available.")
    for item in cart.items:
        item.unit_price = item.dish.price
    validate_dietary_safety(db, user.id, dishes)
    items = [cart_item_response(item) for item in cart.items]
    subtotal = sum((item.item_total for item in items), ZERO)
    return cart, items, subtotal, restaurant_id


@router.post(
    "/preview",
    response_model=OrderPreviewResponse,
    summary="Preview an order",
    description="Validate the open cart and create a short-lived confirmation token. Preview never places an order.",
)
def preview_order(
    payload: OrderPreviewRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderPreviewResponse:
    cart, items, subtotal, restaurant_id = _current_cart_details(db, current_user)
    address = (payload.delivery_address or current_user.address or "").strip()
    if not address:
        raise HTTPException(status_code=422, detail="Provide a delivery address in the request or profile.")
    try:
        expiry_minutes = int(os.getenv("CONFIRMATION_EXPIRE_MINUTES", "5"))
    except ValueError as exc:
        raise RuntimeError("CONFIRMATION_EXPIRE_MINUTES must be an integer.") from exc
    if expiry_minutes < 1:
        raise RuntimeError("CONFIRMATION_EXPIRE_MINUTES must be positive.")
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=expiry_minutes)
    confirmation_id = secrets.token_urlsafe(36)
    snapshot = {
        "restaurant_id": restaurant_id,
        "delivery_address": address,
        "items": [
            {
                "dish_id": item.dish_id,
                "quantity": item.quantity,
                "unit_price": str(item.unit_price),
            }
            for item in items
        ],
        "subtotal": str(subtotal),
    }
    db.add(
        Confirmation(
            confirmation_id=confirmation_id,
            user_id=current_user.id,
            cart_snapshot=snapshot,
            expires_at=expires_at,
        )
    )
    db.commit()
    zero_fee = ZERO
    return OrderPreviewResponse(
        confirmation_id=confirmation_id,
        expires_at=expires_at,
        restaurant_id=restaurant_id,
        delivery_address=address,
        items=items,
        subtotal=subtotal,
        delivery_fee=zero_fee,
        total=subtotal + zero_fee,
    )


@router.post(
    "",
    response_model=OrderResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Place a confirmed order",
    description="Place an order only with an unused, unexpired preview confirmation and explicit confirm=true.",
)
def place_order(
    payload: OrderPlaceRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderResponse:
    confirmation = db.scalar(
        select(Confirmation)
        .where(
            Confirmation.confirmation_id == payload.confirmation_id,
            Confirmation.user_id == current_user.id,
        )
        .with_for_update()
    )
    if confirmation is None:
        raise HTTPException(status_code=404, detail="Order confirmation not found.")
    now = datetime.now(timezone.utc)
    if confirmation.used_at is not None:
        raise HTTPException(status_code=409, detail="This confirmation has already been used.")
    if confirmation.expires_at <= now:
        raise HTTPException(status_code=409, detail="Order confirmation has expired; preview your cart again.")

    cart, items, subtotal, restaurant_id = _current_cart_details(db, current_user)
    snapshot = confirmation.cart_snapshot
    current_items = [
        {"dish_id": item.dish_id, "quantity": item.quantity, "unit_price": str(item.unit_price)}
        for item in items
    ]
    if (
        snapshot.get("restaurant_id") != restaurant_id
        or snapshot.get("delivery_address") is None
        or snapshot.get("items") != current_items
        or snapshot.get("subtotal") != str(subtotal)
    ):
        raise HTTPException(status_code=409, detail="Cart changed after preview; request a new preview.")
    restaurant = require_open_restaurant(db, restaurant_id)
    order = Order(
        user_id=current_user.id,
        restaurant_id=restaurant.id,
        total_amount=subtotal,
        status="PLACED",
        delivery_address=snapshot["delivery_address"],
        items=[
            OrderItem(
                dish_id=item.dish_id,
                dish_name_snapshot=item.dish.name,
                quantity=item.quantity,
                unit_price=item.unit_price,
            )
            for item in cart.items
        ],
    )
    db.add(order)
    cart.status = "checked_out"
    confirmation.used_at = now
    db.commit()
    db.refresh(order)
    return _order_response(order)


@router.get(
    "",
    response_model=OrderPage,
    summary="List my orders",
    description="List only orders owned by the authenticated customer, newest first.",
)
def list_orders(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderPage:
    base = select(Order).where(Order.user_id == current_user.id)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    orders = db.scalars(
        base.options(selectinload(Order.items))
        .order_by(Order.created_at.desc(), Order.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return OrderPage(
        items=[_order_response(order) for order in orders],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/{order_id}",
    response_model=OrderResponse,
    summary="Track my order",
    description="Return order details and current lifecycle status only when the order belongs to the authenticated customer.",
)
def get_order(
    order_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderResponse:
    order = db.scalar(
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.id == order_id, Order.user_id == current_user.id)
    )
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    return _order_response(order)


@router.post(
    "/{order_id}/cancel",
    response_model=OrderResponse,
    summary="Cancel my order",
    description="Cancel an owned order only while its status is PLACED.",
)
def cancel_order(
    order_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderResponse:
    order = db.scalar(
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.id == order_id, Order.user_id == current_user.id)
        .with_for_update()
    )
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    if order.status != "PLACED":
        raise HTTPException(status_code=409, detail="Only PLACED orders can be cancelled.")
    order.status = "CANCELLED"
    db.commit()
    return _order_response(order)


def advance_order_status(db: Session, order_id: int) -> Order:
    order = db.scalar(
        select(Order).options(selectinload(Order.items)).where(Order.id == order_id).with_for_update()
    )
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    if order.status not in LIFECYCLE[:-1]:
        raise HTTPException(status_code=409, detail="Order has no further lifecycle transition.")
    order.status = LIFECYCLE[LIFECYCLE.index(order.status) + 1]
    db.commit()
    return order


def create_simulator_router():
    from fastapi import Header
    from fastapi import APIRouter as Router
    from fastapi import Depends as DependsOn

    dev_router = Router(prefix="/api/dev", tags=["development simulator"])

    def authorize_simulator(x_simulator_token: str | None = Header(default=None)) -> None:
        expected = os.getenv("SIMULATOR_TOKEN", "")
        if not expected or not x_simulator_token or not secrets.compare_digest(x_simulator_token, expected):
            raise HTTPException(status_code=401, detail="Development simulator token is required.")

    @dev_router.post(
        "/orders/{order_id}/advance",
        response_model=OrderResponse,
        summary="Advance an order in the development simulator",
        description="Advance one valid lifecycle step. This route is mounted only in development when SIMULATOR_TOKEN is configured.",
        dependencies=[DependsOn(authorize_simulator)],
    )
    def advance(
        order_id: int, db: Session = DependsOn(get_db)
    ) -> OrderResponse:
        return _order_response(advance_order_status(db, order_id))

    return dev_router
