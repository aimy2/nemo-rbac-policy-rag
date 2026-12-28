from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from app.db import get_db
from app.limiter import limiter
from app.models import User
from app.roles import ACCESS_LEVELS
from app.schemas import LoginResponse, UserCreate, UserOut
from app.security import (
    LocalJWTProvider,
    Principal,
    get_auth_provider,
    get_current_principal,
    hash_password,
    require_admin,
)
from app.services import audit
from app.settings import get_settings

router = APIRouter(tags=["auth"])
_s = get_settings()


@router.post("/auth/login", response_model=LoginResponse)
@limiter.limit(_s.rate_limit_login)
def login(
    request: Request,
    form: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
    provider=Depends(get_auth_provider),
):
    if not provider.supports_login:
        raise HTTPException(404, "Local login disabled; authenticate via the identity provider")
    assert isinstance(provider, LocalJWTProvider)
    user = provider.authenticate(db, form.username, form.password)
    if user is None:
        audit.record(db, None, "login_failed", {"username": form.username})
        raise HTTPException(401, "Incorrect username or password")
    audit.record(db, Principal(user.id, user.username, user.role), "login", {})
    return LoginResponse(
        access_token=provider.create_token(user), role=user.role, username=user.username
    )


@router.get("/auth/me")
def me(principal: Principal = Depends(get_current_principal)):
    return {"username": principal.username, "role": principal.role}


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(
    body: UserCreate, db: Session = Depends(get_db), admin: Principal = Depends(require_admin)
):
    if body.role not in ACCESS_LEVELS:
        raise HTTPException(422, f"role must be one of {ACCESS_LEVELS}")
    if db.query(User).filter(User.username == body.username).first():
        raise HTTPException(409, "Username already exists")
    user = User(username=body.username, password_hash=hash_password(body.password), role=body.role)
    db.add(user)
    db.commit()
    audit.record(db, admin, "user_create", {"username": body.username, "role": body.role})
    return user


@router.get("/users", response_model=List[UserOut])
def list_users(db: Session = Depends(get_db), _: Principal = Depends(require_admin)):
    return db.query(User).order_by(User.created_at).all()
