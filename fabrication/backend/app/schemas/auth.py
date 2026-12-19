from datetime import datetime
from typing import Optional

from pydantic import BaseModel, EmailStr

from ..models import UserRole
from .common import ORMModel


class LoginRequest(BaseModel):
    email: str
    password: str


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserOut(ORMModel):
    id: str
    email: str
    full_name: str
    role: UserRole
    is_active: bool
    badge_id: Optional[str] = None
    last_login_at: Optional[datetime] = None


class UserCreate(BaseModel):
    email: str
    full_name: str
    password: str
    role: UserRole = UserRole.shop
    badge_id: Optional[str] = None


class UserUpdate(BaseModel):
    full_name: Optional[str] = None
    role: Optional[UserRole] = None
    is_active: Optional[bool] = None
    badge_id: Optional[str] = None
    password: Optional[str] = None
