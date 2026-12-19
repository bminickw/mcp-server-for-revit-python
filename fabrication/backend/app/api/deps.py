from typing import Optional

import jwt
from fastapi import Depends, Header, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.database import get_db
from ..core.security import decode_access_token
from ..models import User, UserRole

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login", auto_error=False)


def get_current_user(token: Optional[str] = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> User:
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    try:
        payload = decode_access_token(token)
    except jwt.PyJWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")
    user = db.get(User, payload.get("sub"))
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found or inactive")
    return user


def require_roles(*roles: UserRole):
    def _dep(user: User = Depends(get_current_user)) -> User:
        if user.role == UserRole.admin or user.role in roles:
            return user
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail=f"Requires role: {', '.join(r.value for r in roles)}")
    return _dep


require_admin = require_roles()
require_office = require_roles(UserRole.office)
require_production = require_roles(UserRole.office, UserRole.shop, UserRole.qc, UserRole.field)


def get_ingest_user(
    x_api_key: Optional[str] = Header(default=None),
    token: Optional[str] = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> Optional[User]:
    """Ingest accepts either a logged-in office/admin user or the shared
    machine API key used by the Revit add-in / MCP tool."""
    settings = get_settings()
    if x_api_key and x_api_key == settings.ingest_api_key:
        return None
    if token:
        user = get_current_user(token, db)
        if user.role in (UserRole.admin, UserRole.office):
            return user
        raise HTTPException(status_code=403, detail="Only office or admin users can push from Revit")
    raise HTTPException(status_code=401, detail="Provide X-API-Key or a bearer token")
