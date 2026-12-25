from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models import User, UserProfile
from app.schemas import ProfileResponse, ProfileUpdate


router = APIRouter(prefix="/api/profile", tags=["profile"])


@router.get(
    "",
    response_model=ProfileResponse,
    summary="Get my profile",
    description="Return only the authenticated customer's contact, dietary, allergen, and budget profile.",
)
def get_profile(
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> ProfileResponse:
    profile = db.scalar(select(UserProfile).where(UserProfile.user_id == current_user.id))
    return ProfileResponse(
        name=current_user.name,
        address=current_user.address,
        city=current_user.city,
        diet=profile.diet if profile else None,
        allergens=profile.allergens if profile else [],
        default_budget=profile.default_budget if profile else None,
    )


@router.put(
    "",
    response_model=ProfileResponse,
    summary="Update my profile",
    description="Replace the authenticated customer's profile and explicit dietary safety preferences.",
)
def update_profile(
    payload: ProfileUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProfileResponse:
    profile = db.scalar(select(UserProfile).where(UserProfile.user_id == current_user.id))
    if profile is None:
        profile = UserProfile(user_id=current_user.id, diet=payload.diet, allergens=[], default_budget=payload.default_budget)
        db.add(profile)
    current_user.name = payload.name
    current_user.address = payload.address
    current_user.city = payload.city
    profile.diet = payload.diet
    profile.allergens = payload.allergens
    profile.default_budget = payload.default_budget
    db.commit()
    return ProfileResponse(
        name=current_user.name,
        address=current_user.address,
        city=current_user.city,
        diet=profile.diet,
        allergens=profile.allergens,
        default_budget=profile.default_budget,
    )
