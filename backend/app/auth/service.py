"""Authentication business logic — password hashing, JWT, registration, login."""

from datetime import datetime, timedelta, timezone

import jwt
from passlib.context import CryptContext
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import User
from app.auth.schemas import RegisterRequest, TokenResponse
from app.config import settings

# ---------------------------------------------------------------------------
# Password hashing
# ---------------------------------------------------------------------------

_pwd_ctx = CryptContext(schemes=["bcrypt"], deprecated="auto")

SECRET_KEY = settings.auth_secret_key
TOKEN_EXPIRE_MINUTES = settings.access_token_expire_minutes
ALGORITHM = settings.jwt_algorithm


def hash_password(password: str) -> str:
    """Hash a plain-text password with bcrypt."""
    return _pwd_ctx.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    """Verify a plain-text password against a bcrypt hash."""
    return _pwd_ctx.verify(plain, hashed)


# ---------------------------------------------------------------------------
# JWT helpers
# ---------------------------------------------------------------------------

def create_access_token(data: dict) -> str:
    """Create a signed JWT containing *data* with an expiry claim."""
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + timedelta(minutes=TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def decode_access_token(token: str) -> dict:
    """Decode and verify a JWT.  Raises ``jwt.PyJWTError`` on failure."""
    return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])


# ---------------------------------------------------------------------------
# Registration & authentication
# ---------------------------------------------------------------------------

async def register_user(db: AsyncSession, schema: RegisterRequest) -> User:
    """Register a new user.

    Raises ``ValueError`` if the email is already taken.
    """
    result = await db.execute(select(User).where(User.email == schema.email))
    if result.scalars().first() is not None:
        raise ValueError("Email already registered")

    user = User(
        email=schema.email,
        name=schema.name,
        password_hash=hash_password(schema.password),
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


async def authenticate_user(db: AsyncSession, email: str, password: str) -> TokenResponse:
    """Authenticate credentials and return a ``TokenResponse``.

    Raises ``ValueError`` on invalid credentials or inactive account.
    """
    result = await db.execute(select(User).where(User.email == email))
    user = result.scalars().first()

    if user is None or not verify_password(password, user.password_hash):
        raise ValueError("Invalid email or password")

    if not user.is_active:
        raise ValueError("Account is deactivated")

    token = create_access_token({"sub": user.id, "email": user.email, "role": user.role})
    return TokenResponse(access_token=token)
