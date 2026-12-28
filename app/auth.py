"""Internal accounts, access tokens and role checks."""
from __future__ import annotations
import argparse
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import getpass
import logging
import re
import time
from uuid import uuid4

import jwt
import psycopg
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Depends, Request
from psycopg.types.json import Jsonb
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from app.config import Settings, load_config
from app.errors import ApiError, InvalidField
from app.storage import Repository

ALGORITHM = "HS256"
ROLES = ("Admin", "User")
USERNAME = re.compile(r"[a-z0-9._@-]{3,64}")
hasher = PasswordHasher()
# Verified when the account does not exist, so both failures take similar time.
DUMMY_HASH = hasher.hash(str(uuid4()))
bearer = HTTPBearer(auto_error=False)
router = APIRouter(prefix="/v1/auth", tags=["auth"])


@dataclass(frozen=True)
class Principal:
    id: str | None
    username: str
    role: str
    trace_id: str | None = None

    @property
    def is_admin(self) -> bool:
        return self.role == "Admin"

    @property
    def is_guest(self) -> bool:
        return self.role == "Guest"


CLI = Principal(None, "cli", "Admin")


def write_audit(conn, actor: Principal, action: str, document_id: str | None = None,
                outcome: str = "success", target_user_id: str | None = None, detail: dict | None = None) -> None:
    conn.execute("""INSERT INTO audit_log (user_id,username,action,outcome,document_id,trace_id,target_user_id,detail)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
                 (actor.id, actor.username, action, outcome, document_id, actor.trace_id, target_user_id,
                  Jsonb(detail) if detail else None))


def is_locked(user: dict) -> bool:
    """User locks last until opened. Admin locks expire so administration stays reachable."""
    if not user["locked_at"]:
        return False
    lock = timedelta(seconds=load_config("auth.yaml")["admin_lock_seconds"])
    return user["role"] != "Admin" or user["locked_at"] > datetime.now(timezone.utc) - lock


def jwt_secret() -> str:
    secret = Settings().jwt_secret
    if len(secret) < 32:
        raise ApiError("AUTH_NOT_CONFIGURED")
    return secret


def hash_password(password: str, field: str = "password") -> str:
    minimum = load_config("auth.yaml")["password_min_length"]
    if len(password) < minimum:
        raise InvalidField(field, f"Mật khẩu cần tối thiểu {minimum} ký tự")
    return hasher.hash(password)


class Users:
    def __init__(self, repo: Repository | None = None):
        self.repo = repo or Repository(Settings().database_url)

    def by_id(self, user_id: str) -> dict | None:
        with self.repo.connect() as conn:
            return conn.execute("SELECT * FROM users WHERE id=%s", (user_id,)).fetchone()

    def begin_login(self, username: str) -> dict | None:
        """Count an attempt before the password is checked. Return None for unknown or locked accounts.

        Counting first, in one statement, keeps parallel guesses from exceeding the limit.
        A correct password then clears the count through complete_login.
        """
        config = load_config("auth.yaml")
        limit = config["max_failed_logins"] + 1
        with self.repo.connect() as conn:
            row = conn.execute("""
                UPDATE users SET
                    failed_logins = CASE WHEN locked_at IS NULL THEN failed_logins + 1 ELSE 1 END,
                    locked_at = CASE WHEN locked_at IS NULL AND failed_logins + 1 >= %s THEN now() END
                WHERE username=%s AND (locked_at IS NULL
                    OR (role='Admin' AND locked_at <= now() - %s * interval '1 second'))
                RETURNING *""", (limit, username, config["admin_lock_seconds"])).fetchone()
        return row

    def complete_login(self, user_id: str) -> None:
        with self.repo.connect() as conn:
            conn.execute("UPDATE users SET failed_logins=0, locked_at=NULL WHERE id=%s", (user_id,))

    def record_lock(self, user: dict, trace_id: str) -> None:
        with self.repo.connect() as conn:
            write_audit(conn, Principal(user["id"], user["username"], user["role"], trace_id),
                        "account.locked", outcome="denied")

    def check_password(self, username: str, password: str, trace_id: str) -> dict | None:
        """Return the active account when the password matches. Failures count towards the lock."""
        user = self.begin_login(username)
        try:
            hasher.verify(user["password_hash"] if user else DUMMY_HASH, password)
            if user and user["active"]:
                self.complete_login(user["id"])
                return user
        except (VerificationError, InvalidHashError):
            pass
        if user and user["locked_at"]:
            self.record_lock(user, trace_id)
        return None

    def list(self, limit: int, offset: int) -> list[dict]:
        with self.repo.connect() as conn:
            return conn.execute("SELECT *, count(*) OVER () AS total FROM users ORDER BY username LIMIT %s OFFSET %s",
                                (limit, offset)).fetchall()

    def id_of(self, username: str) -> str | None:
        with self.repo.connect() as conn:
            row = conn.execute("SELECT id FROM users WHERE username=%s", (username.lower(),)).fetchone()
        return row["id"] if row else None

    def create(self, username: str, password: str, role: str, actor: Principal = CLI) -> dict:
        username = username.lower()
        if not USERNAME.fullmatch(username):
            raise InvalidField("username", "Tên đăng nhập gồm 3–64 ký tự: chữ không dấu, số và . _ @ -")
        if role not in ROLES:
            raise InvalidField("role", "Role phải là Admin hoặc User")
        password_hash = hash_password(password)
        with self.repo.connect() as conn:
            row = conn.execute("""INSERT INTO users (id,username,password_hash,role) VALUES (%s,%s,%s,%s)
                                  ON CONFLICT (username) DO NOTHING RETURNING *""",
                               (str(uuid4()), username, password_hash, role)).fetchone()
            if not row:
                raise ApiError("USERNAME_TAKEN")
            write_audit(conn, actor, "user.create", target_user_id=row["id"], detail={"role": role})
        return row

    def update(self, user_id: str, role: str | None, active: bool | None, actor: Principal = CLI) -> dict | None:
        with self.repo.connect() as conn:
            # Lock all active Admins so two requests cannot each remove the other one.
            admins = conn.execute("""SELECT id FROM users WHERE role='Admin' AND active
                                     ORDER BY id FOR UPDATE""").fetchall()
            if (role == "User" or active is False) and [row["id"] for row in admins] == [user_id]:
                raise ApiError("LAST_ADMIN")
            before = conn.execute("SELECT * FROM users WHERE id=%s FOR UPDATE", (user_id,)).fetchone()
            if not before:
                return None
            changes = {key: value for key, value in (("role", role), ("active", active))
                       if value is not None and value != before[key]}
            if not changes:
                return before
            after = {**before, **changes}
            # Lock rules differ by role, so a role change starts with a clean count.
            clear = "role" in changes
            row = conn.execute("""UPDATE users SET role=%s, active=%s, token_version=%s, failed_logins=%s, locked_at=%s
                                  WHERE id=%s RETURNING *""",
                               (after["role"], after["active"], before["token_version"] + ("active" in changes),
                                0 if clear else before["failed_logins"], None if clear else before["locked_at"],
                                user_id)).fetchone()
            write_audit(conn, actor, "user.update", target_user_id=user_id, detail=changes)
        return row

    def set_password(self, user_id: str, password: str, actor: Principal = CLI) -> dict | None:
        return self.store_password(user_id, hash_password(password), actor, "user.reset_password")

    def store_password(self, user_id: str, password_hash: str, actor: Principal, action: str) -> dict | None:
        """Replace the password, open any lock and revoke earlier tokens."""
        with self.repo.connect() as conn:
            row = conn.execute("""UPDATE users SET password_hash=%s, token_version=token_version+1,
                                  failed_logins=0, locked_at=NULL WHERE id=%s RETURNING *""",
                               (password_hash, user_id)).fetchone()
            if row:
                write_audit(conn, actor, action, target_user_id=user_id)
        return row

    def unlock(self, user_id: str, actor: Principal = CLI) -> dict | None:
        with self.repo.connect() as conn:
            row = conn.execute("UPDATE users SET failed_logins=0, locked_at=NULL WHERE id=%s RETURNING *",
                               (user_id,)).fetchone()
            if row:
                write_audit(conn, actor, "user.unlock", target_user_id=user_id)
        return row


users = Users()


def issue_token(user: dict) -> tuple[str, int]:
    ttl = load_config("auth.yaml")["access_token_ttl_seconds"]
    now = int(time.time())
    claims = {"sub": user["id"], "ver": user["token_version"], "iat": now, "exp": now + ttl}
    return jwt.encode(claims, jwt_secret(), ALGORITHM), ttl


def current_user(request: Request,
                 credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> Principal:
    trace_id = request.state.trace_id
    if credentials is None:
        raise ApiError("UNAUTHENTICATED")
    try:
        claims = jwt.decode(credentials.credentials, jwt_secret(), algorithms=[ALGORITHM],
                            options={"require": ["sub", "ver", "exp", "iat"]})
        user = users.by_id(claims["sub"])
    except jwt.InvalidTokenError:
        raise ApiError("UNAUTHENTICATED")
    if not user or not user["active"] or user["token_version"] != claims["ver"]:
        raise ApiError("UNAUTHENTICATED")
    return Principal(user["id"], user["username"], user["role"], trace_id)


def current_asker(request: Request,
                  credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> Principal:
    """The signed-in user, or a guest when guests may ask. A refused token never turns into a guest."""
    if "Authorization" not in request.headers and Settings().guest_questions:
        return Principal(None, "guest", "Guest", request.state.trace_id)
    return current_user(request, credentials)


def record_denied(user: Principal, action: str, document_id: str | None = None) -> None:
    """Record a refused request. A logging failure must not change the refusal."""
    try:
        with users.repo.connect() as conn:
            write_audit(conn, user, action, document_id, "denied")
    except psycopg.Error as exc:
        logging.getLogger(__name__).error("Audit write failed: %s", type(exc).__name__)


def require_admin(request: Request, user: Principal = Depends(current_user)) -> Principal:
    if not user.is_admin:
        action = f"{request.method} {request.scope['route'].path}"
        record_denied(user, action, request.path_params.get("document_id"))
        raise ApiError("FORBIDDEN")
    return user


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=1024)


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    role: str


def login_response(user: dict) -> LoginResponse:
    token, ttl = issue_token(user)
    return LoginResponse(access_token=token, expires_in=ttl, role=user["role"])


@router.post("/login", response_model=LoginResponse)
def login(body: LoginRequest, request: Request):
    trace_id = request.state.trace_id
    username = body.username.lower()
    jwt_secret()  # Fail before counting an attempt when sign-in cannot succeed.
    user = users.check_password(username, body.password, trace_id) if USERNAME.fullmatch(username) else None
    if not user:
        # Locked accounts get the same answer, so the response does not confirm names or passwords.
        logging.getLogger(__name__).warning("Login failed trace_id=%s", trace_id)
        raise ApiError("INVALID_CREDENTIALS")
    return login_response(user)


def main():
    parser = argparse.ArgumentParser(description="Quản lý tài khoản")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create-user", help="Tạo tài khoản")
    create.add_argument("--role", choices=ROLES, required=True)
    for command in (create, commands.add_parser("set-password", help="Đổi mật khẩu và thu hồi token cũ"),
                    commands.add_parser("disable", help="Khóa tài khoản"),
                    commands.add_parser("enable", help="Kích hoạt lại tài khoản đã khóa bằng disable"),
                    commands.add_parser("unlock", help="Mở khóa sau nhiều lần nhập sai mật khẩu")):
        command.add_argument("--username", required=True)
    args = parser.parse_args()
    try:
        if args.command in ("create-user", "set-password"):
            password = getpass.getpass("Mật khẩu: ")
            if password != getpass.getpass("Nhập lại mật khẩu: "):
                raise ValueError("Hai lần nhập không khớp")
        if args.command == "create-user":
            users.create(args.username, password, args.role)
        else:
            user_id = users.id_of(args.username)
            if not user_id:
                raise ValueError("Không tìm thấy tài khoản")
            if args.command == "set-password":
                users.set_password(user_id, password)
            elif args.command == "unlock":
                users.unlock(user_id)
            else:
                users.update(user_id, None, args.command == "enable")
    except ApiError as exc:
        raise SystemExit(exc.message)
    except ValueError as exc:
        raise SystemExit(str(exc))
    print("Đã cập nhật", args.username.lower())


if __name__ == "__main__":
    main()
