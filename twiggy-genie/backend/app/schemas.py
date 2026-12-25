from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


Diet = Literal["veg", "jain", "eggetarian", "nonveg"]


class RegisterRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=10, max_length=128)
    name: str | None = Field(default=None, max_length=200)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized.count("@") != 1 or "." not in normalized.rsplit("@", 1)[1]:
            raise ValueError("A valid email address is required.")
        return normalized


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.strip().lower()


class UserResponse(BaseModel):
    id: int
    email: str
    name: str | None
    city: str | None
    address: str | None

    model_config = ConfigDict(from_attributes=True)


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"


class ProfileUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    address: str | None = Field(default=None, max_length=500)
    city: str | None = Field(default=None, max_length=100)
    diet: Diet
    allergens: list[str] = Field(default_factory=list, max_length=100)
    default_budget: Decimal = Field(ge=0, max_digits=12, decimal_places=2)

    @field_validator("name", "city", "address")
    @classmethod
    def strip_text(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @field_validator("allergens")
    @classmethod
    def normalize_allergens(cls, values: list[str]) -> list[str]:
        cleaned = [item.strip().lower() for item in values]
        if any(not item for item in cleaned):
            raise ValueError("Allergen names cannot be empty.")
        return sorted(set(cleaned))


class ProfileResponse(BaseModel):
    name: str | None
    address: str | None
    city: str | None
    diet: Diet | None
    allergens: list[str]
    default_budget: Decimal | None


class RestaurantResponse(BaseModel):
    id: int
    name: str
    description: str | None
    city: str
    cuisine: list[str]
    rating: Decimal
    address: str | None
    open_hours: str | None
    price_band: int | None
    delivery_eta_minutes: int | None
    is_open: bool

    model_config = ConfigDict(from_attributes=True)


class RestaurantPage(BaseModel):
    items: list[RestaurantResponse]
    total: int
    page: int
    page_size: int


class DishResponse(BaseModel):
    id: int
    restaurant_id: int
    name: str
    description: str | None
    veg_type: str | None
    price: Decimal
    cuisine: str | None
    is_veg: bool
    is_jain_friendly: bool
    allergens: list[str]
    prep_time: int
    rating: Decimal
    is_available: bool

    model_config = ConfigDict(from_attributes=True)


class CartItemRequest(BaseModel):
    dish_id: int = Field(gt=0)
    quantity: int = Field(ge=1, le=99)


class CartItemUpdate(BaseModel):
    quantity: int = Field(ge=1, le=99)


class CartItemResponse(BaseModel):
    id: int
    dish_id: int
    dish_name: str
    restaurant_id: int
    quantity: int
    unit_price: Decimal
    item_total: Decimal


class CartResponse(BaseModel):
    id: int | None
    restaurant_id: int | None
    items: list[CartItemResponse]
    subtotal: Decimal


class OrderPreviewRequest(BaseModel):
    delivery_address: str | None = Field(default=None, max_length=500)


class OrderPlaceRequest(BaseModel):
    confirmation_id: str = Field(min_length=32, max_length=64)
    confirm: Literal[True]


class OrderPreviewResponse(BaseModel):
    confirmation_id: str
    expires_at: datetime
    restaurant_id: int
    delivery_address: str
    items: list[CartItemResponse]
    subtotal: Decimal
    delivery_fee: Decimal
    total: Decimal


class OrderItemResponse(BaseModel):
    dish_id: int
    dish_name: str
    quantity: int
    unit_price: Decimal
    item_total: Decimal


class OrderResponse(BaseModel):
    id: int
    restaurant_id: int
    total_amount: Decimal
    status: str
    delivery_address: str
    created_at: datetime
    items: list[OrderItemResponse]

    model_config = ConfigDict(from_attributes=True)


class OrderPage(BaseModel):
    items: list[OrderResponse]
    total: int
    page: int
    page_size: int
