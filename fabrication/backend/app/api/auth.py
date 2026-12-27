from datetime import datetime, timezone
from typing import List

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..core.security import create_access_token, hash_password, verify_password
from ..models import User, UserRole
from ..schemas.auth import LoginRequest, Token, UserCreate, UserOut, UserUpdate
from .deps import get_current_user, require_admin

router = APIRouter()


def _login(db: Session, email: str, password: str) -> Token:
    user = db.scalars(select(User).where(User.email == email.lower().strip())).first()
    if user is None or not verify_password(password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Account is disabled")
    user.last_login_at = datetime.now(timezone.utc)
    db.commit()
    return Token(access_token=create_access_token(user.id, {"role": user.role.value, "name": user.full_name}))


@router.post("/auth/login", response_model=Token)
def login(form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    return _login(db, form.username, form.password)


@router.post("/auth/login/json", response_model=Token)
def login_json(body: LoginRequest, db: Session = Depends(get_db)):
    return _login(db, body.email, body.password)


@router.get("/auth/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user


@router.get("/users", response_model=List[UserOut])
def list_users(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return db.scalars(select(User).order_by(User.full_name)).all()


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(body: UserCreate, db: Session = Depends(get_db), _: User = Depends(require_admin)):
    if db.scalars(select(User).where(User.email == body.email.lower())).first():
        raise HTTPException(status_code=409, detail="Email already registered")
    user = User(email=body.email.lower().strip(), full_name=body.full_name, role=body.role,
                badge_id=body.badge_id, hashed_password=hash_password(body.password))
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(user_id: str, body: UserUpdate, db: Session = Depends(get_db), me: User = Depends(require_admin)):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    data = body.model_dump(exclude_unset=True)
    if user.id == me.id:
        if data.get("is_active") is False:
            raise HTTPException(status_code=422, detail="You cannot deactivate your own account")
        if "role" in data and data["role"] != UserRole.admin:
            raise HTTPException(status_code=422, detail="You cannot remove your own admin role")
    pw = data.pop("password", None)
    for k, v in data.items():
        setattr(user, k, v)
    if pw:
        user.hashed_password = hash_password(pw)
    db.commit()
    db.refresh(user)
    return user
