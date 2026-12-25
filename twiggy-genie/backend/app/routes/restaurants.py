from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Dish, Restaurant
from app.schemas import DishResponse, RestaurantPage, RestaurantResponse


router = APIRouter(prefix="/api/restaurants", tags=["restaurants"])


@router.get(
    "",
    response_model=RestaurantPage,
    summary="Search restaurants",
    description="Search imported restaurants with safe filters, bounded pagination, and allowlisted sorting.",
)
def list_restaurants(
    city: str | None = Query(default=None, max_length=100),
    cuisine: str | None = Query(default=None, max_length=100),
    vegetarian_available: bool | None = None,
    min_price: Decimal | None = Query(default=None, ge=0),
    max_price: Decimal | None = Query(default=None, ge=0),
    min_rating: Decimal | None = Query(default=None, ge=0, le=5),
    max_delivery_eta: int | None = Query(default=None, ge=1, le=1440),
    sort_by: str = Query(default="rating", pattern="^(rating|name|price|delivery_eta)$"),
    sort_order: str = Query(default="desc", pattern="^(asc|desc)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> RestaurantPage:
    if min_price is not None and max_price is not None and min_price > max_price:
        raise HTTPException(status_code=422, detail="min_price cannot exceed max_price.")
    query = select(Restaurant)
    filters = []
    if city:
        filters.append(func.lower(Restaurant.city) == city.strip().lower())
    if cuisine:
        filters.append(Restaurant.cuisine.contains([cuisine.strip()]))
    if min_rating is not None:
        filters.append(Restaurant.rating >= min_rating)
    if max_delivery_eta is not None:
        filters.append(Restaurant.delivery_eta_minutes.is_not(None))
        filters.append(Restaurant.delivery_eta_minutes <= max_delivery_eta)
    if vegetarian_available is not None:
        vegetarian_dish = select(Dish.id).where(
            Dish.restaurant_id == Restaurant.id,
            Dish.is_available.is_(True),
            Dish.is_veg.is_(True),
        )
        filters.append(vegetarian_dish.exists() if vegetarian_available else ~vegetarian_dish.exists())
    if min_price is not None or max_price is not None:
        priced_dishes = select(Dish.id).where(
            Dish.restaurant_id == Restaurant.id, Dish.is_available.is_(True)
        )
        if min_price is not None:
            priced_dishes = priced_dishes.where(Dish.price >= min_price)
        if max_price is not None:
            priced_dishes = priced_dishes.where(Dish.price <= max_price)
        filters.append(priced_dishes.exists())
    if filters:
        query = query.where(*filters)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0

    ordering = {
        "rating": Restaurant.rating,
        "name": Restaurant.name,
        "price": select(func.min(Dish.price))
        .where(Dish.restaurant_id == Restaurant.id, Dish.is_available.is_(True))
        .scalar_subquery(),
        "delivery_eta": Restaurant.delivery_eta_minutes,
    }[sort_by]
    query = query.order_by(ordering.asc() if sort_order == "asc" else ordering.desc(), Restaurant.id.asc())
    restaurants = db.scalars(query.offset((page - 1) * page_size).limit(page_size)).all()
    return RestaurantPage(items=restaurants, total=total, page=page, page_size=page_size)


@router.get(
    "/{restaurant_id}",
    response_model=RestaurantResponse,
    summary="Get a restaurant",
    description="Return a restaurant record from the imported catalog.",
)
def get_restaurant(restaurant_id: int, db: Session = Depends(get_db)) -> Restaurant:
    restaurant = db.get(Restaurant, restaurant_id)
    if restaurant is None:
        raise HTTPException(status_code=404, detail="Restaurant not found.")
    return restaurant


@router.get(
    "/{restaurant_id}/menu",
    response_model=list[DishResponse],
    summary="Get a restaurant menu",
    description="Return imported menu items, including current availability and dietary/allergen metadata.",
)
def get_menu(restaurant_id: int, db: Session = Depends(get_db)) -> list[Dish]:
    if db.get(Restaurant, restaurant_id) is None:
        raise HTTPException(status_code=404, detail="Restaurant not found.")
    return list(
        db.scalars(
            select(Dish).where(Dish.restaurant_id == restaurant_id).order_by(Dish.name, Dish.id)
        ).all()
    )
