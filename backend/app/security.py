"""Authentication.

`AuthProvider` is the seam for swapping in Keycloak/OIDC later: an OIDC provider only has to
implement `verify_token` (validate the IdP's JWT against its JWKS and map claims to a
`Principal`). Local username/password login is optional (`supports_login`).
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional, Protocol

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.models import User
from app.roles import ACCESS_LEVELS
from app.settings import get_settings


@dataclass(frozen=True)
class Principal:
    user_id: str
    username: str
    role: str


class AuthProvider(Protocol):
    supports_login: bool

    def verify_token(self, token: str) -> Principal: ...


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), password_hash.encode())
    except ValueError:
        return False


class LocalJWTProvider:
    supports_login = True

    def authenticate(self, db: Session, username: str, password: str) -> Optional[User]:
        user = db.query(User).filter(User.username == username).one_or_none()
        if user is None or not user.is_active or not verify_password(password, user.password_hash):
            return None
        return user

    def create_token(self, user: User) -> str:
        s = get_settings()
        now = datetime.now(timezone.utc)
        claims = {
            "sub": user.id,
            "username": user.username,
            "role": user.role,
            "iat": now,
            "exp": now + timedelta(minutes=s.access_token_minutes),
        }
        return jwt.encode(claims, s.jwt_secret, algorithm=s.jwt_algorithm)

    def verify_token(self, token: str) -> Principal:
        s = get_settings()
        try:
            claims = jwt.decode(token, s.jwt_secret, algorithms=[s.jwt_algorithm])
        except jwt.PyJWTError as exc:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token") from exc
        role = claims.get("role")
        if role not in ACCESS_LEVELS:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid role claim")
        return Principal(user_id=claims["sub"], username=claims.get("username", ""), role=role)


_provider = LocalJWTProvider()


def get_auth_provider() -> AuthProvider:
    return _provider


oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login", auto_error=False)


def get_current_principal(
    token: Optional[str] = Depends(oauth2_scheme),
    provider: AuthProvider = Depends(get_auth_provider),
) -> Principal:
    if not token:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "Not authenticated", headers={"WWW-Authenticate": "Bearer"}
        )
    return provider.verify_token(token)


def require_admin(principal: Principal = Depends(get_current_principal)) -> Principal:
    if principal.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admin role required")
    return principal


def ensure_bootstrap_admin(db: Session) -> None:
    s = get_settings()
    if not s.bootstrap_admin_password:
        return
    if db.query(User).count() > 0:
        return
    db.add(
        User(
            username=s.bootstrap_admin_username,
            password_hash=hash_password(s.bootstrap_admin_password),
            role="admin",
        )
    )
    db.commit()


def rate_limit_key(request) -> str:
    """Per-user bucket when a valid token is present, otherwise per-IP."""
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        try:
            return "user:" + get_auth_provider().verify_token(auth[7:]).user_id
        except HTTPException:
            pass
    return "ip:" + (request.client.host if request.client else "unknown")
