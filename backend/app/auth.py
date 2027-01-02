from dataclasses import dataclass
from uuid import UUID

from fastapi import Header, HTTPException


@dataclass
class User:
    id: str


def current_user(x_visitor_id: str = Header("")) -> User:
    """There is no login. Each browser makes its own random ID, which keeps its chats and resume apart from others."""
    try:
        return User(id=str(UUID(x_visitor_id)))
    except ValueError:
        raise HTTPException(400, "Please reload the page.")
