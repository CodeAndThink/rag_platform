"""Account management. Routes under /v1/users are for Admin only."""
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from app import auth
from app.auth import LoginResponse, Principal, current_user, jwt_secret, login_response, require_admin
from app.errors import ApiError, invalid
from app.storage import total_count

router = APIRouter(tags=["users"])
Role = Literal["Admin", "User"]


class UserView(BaseModel):
    id: str
    username: str
    role: Role
    active: bool
    locked: bool
    created_at: datetime


class Me(BaseModel):
    id: str
    username: str
    role: Role


class UserCreate(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=1024)
    role: Role


class UserUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Role | None = None
    active: bool | None = None


class PasswordReset(BaseModel):
    password: str = Field(min_length=1, max_length=1024)


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(min_length=1, max_length=1024)


def view(row: dict | None) -> UserView:
    if not row:
        raise ApiError("RESOURCE_NOT_FOUND", "Không tìm thấy tài khoản.")
    return UserView(**{**row, "locked": auth.is_locked(row)})


@router.get("/v1/users", response_model=list[UserView])
def list_users(response: Response, limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
               admin: Principal = Depends(require_admin)):
    rows = auth.users.list(limit, offset)
    response.headers["X-Total-Count"] = str(total_count(rows, offset, lambda: auth.users.list(1, 0)))
    return [view(row) for row in rows]


@router.post("/v1/users", response_model=UserView, status_code=201)
def create_user(body: UserCreate, admin: Principal = Depends(require_admin)):
    return view(auth.users.create(body.username, body.password, body.role, admin))


@router.patch("/v1/users/{user_id}", response_model=UserView)
def update_user(user_id: str, body: UserUpdate, admin: Principal = Depends(require_admin)):
    if body.role is None and body.active is None:
        raise invalid("body", "Cần gửi role hoặc active.")
    return view(auth.users.update(user_id, body.role, body.active, admin))


@router.post("/v1/users/{user_id}/unlock", response_model=UserView)
def unlock_user(user_id: str, admin: Principal = Depends(require_admin)):
    return view(auth.users.unlock(user_id, admin))


@router.post("/v1/users/{user_id}/reset-password", response_model=UserView)
def reset_password(user_id: str, body: PasswordReset, admin: Principal = Depends(require_admin)):
    return view(auth.users.set_password(user_id, body.password, admin))


@router.get("/v1/auth/me", response_model=Me)
def me(user: Principal = Depends(current_user)):
    return Me(id=user.id, username=user.username, role=user.role)


@router.post("/v1/auth/change-password", response_model=LoginResponse)
def change_password(body: PasswordChange, user: Principal = Depends(current_user)):
    """Change the caller's password. Earlier tokens stop working; the response has a new one."""
    jwt_secret()
    new_hash = auth.hash_password(body.new_password, "new_password")
    if not auth.users.check_password(user.username, body.current_password, user.trace_id):
        raise invalid("current_password", "Mật khẩu hiện tại không đúng hoặc tài khoản đang bị khóa.")
    row = auth.users.store_password(user.id, new_hash, user, "user.change_password")
    if not row:
        raise ApiError("UNAUTHENTICATED")
    return login_response(row)
