"""Dependencies for annotation module, aliased to unified permissions."""

from app.core.permissions import (
    get_current_user_optional,
    get_current_user,
    require_role,
    security,
)
from app.db.session import get_db

__all__ = [
    "get_current_user_optional",
    "get_current_user",
    "require_role",
    "security",
    "get_db",
]
