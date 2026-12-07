"""Auth API routes — registration, login, logout, current user."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.auth.schemas import LoginRequest, ProfileUpdateRequest, RegisterRequest, TokenResponse, UserResponse
from app.auth.service import authenticate_user, register_user
from app.auth.dependencies import get_current_user
from app.models.models import User

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def register(body: RegisterRequest, db: AsyncSession = Depends(get_db)):
    """Create a new user account."""
    try:
        user = await register_user(db, body)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    return user


@router.post("/login", response_model=TokenResponse)
async def login(body: LoginRequest, db: AsyncSession = Depends(get_db)):
    """Authenticate and return a JWT access token."""
    try:
        token_resp = await authenticate_user(db, body.email, body.password)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc))
    return token_resp


@router.post("/logout")
async def logout(current_user: User = Depends(get_current_user)):
    """Log out (stateless — client discards the token)."""
    return {"message": "Successfully logged out"}


@router.get("/me", response_model=UserResponse)
async def me(current_user: User = Depends(get_current_user)):
    """Return the currently authenticated user."""
    return current_user


@router.patch("/me", response_model=UserResponse)
async def update_me(body: ProfileUpdateRequest, current_user: User = Depends(get_current_user),
                    db: AsyncSession = Depends(get_db)):
    """Update the editable display name for the authenticated account."""
    current_user.name = body.name
    await db.commit()
    await db.refresh(current_user)
    return current_user
