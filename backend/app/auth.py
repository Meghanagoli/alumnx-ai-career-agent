from dataclasses import dataclass
from functools import lru_cache

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import get_settings

bearer = HTTPBearer(auto_error=False)


@dataclass
class User:
    id: str
    email: str

    @property
    def is_admin(self) -> bool:
        return get_settings().is_admin(self.email)


@lru_cache
def _keys() -> jwt.PyJWKClient:
    return jwt.PyJWKClient(f"{get_settings().supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json")


def current_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> User:
    if creds is None:
        raise HTTPException(401, "Please log in.")
    try:
        key = _keys().get_signing_key_from_jwt(creds.credentials)
        claims = jwt.decode(
            creds.credentials, key.key, algorithms=["ES256", "RS256"], audience="authenticated",
            issuer=f"{get_settings().supabase_url.rstrip('/')}/auth/v1",
            options={"require": ["exp", "sub"]},
        )
    except jwt.PyJWKClientConnectionError:
        raise HTTPException(503, "Login service is unavailable. Please try again.")
    except jwt.PyJWTError:
        raise HTTPException(401, "Your session has expired. Please log in again.")
    return User(id=claims["sub"], email=claims.get("email", ""))


def admin_user(user: User = Depends(current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(403, "Only admins can open the dashboard.")
    return user
