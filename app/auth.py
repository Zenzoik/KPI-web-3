from __future__ import annotations

import hashlib
import secrets
from typing import Annotated

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pymongo.database import Database

from app.database import get_db


security = HTTPBasic()


def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def verify_password(password: str, hashed_password: str) -> bool:
    return secrets.compare_digest(hash_password(password), hashed_password)


def get_object_id(value: str) -> ObjectId | None:
    try:
        return ObjectId(value)
    except (InvalidId, TypeError):
        return None


def authenticate_user(db: Database, username: str, password: str) -> dict | None:
    user = db.users.find_one({"username": username})
    if not user or not verify_password(password, user["hashed_password"]):
        return None
    user["id"] = str(user["_id"])
    return user


def get_current_user_from_session(request: Request, db: Database = Depends(get_db)) -> dict | None:
    user_id = request.session.get("user_id")
    object_id = get_object_id(user_id)
    if not object_id:
        return None

    user = db.users.find_one({"_id": object_id})
    if not user:
        return None
    user["id"] = str(user["_id"])
    return user


def get_api_user(
    credentials: Annotated[HTTPBasicCredentials, Depends(security)],
    db: Database = Depends(get_db),
) -> dict:
    user = authenticate_user(db, credentials.username, credentials.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Невірний логін або пароль",
            headers={"WWW-Authenticate": "Basic"},
        )
    return user


def require_api_admin(user: Annotated[dict, Depends(get_api_user)]) -> dict:
    if user["role"] != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Доступ лише для адміністратора")
    return user


def set_flash(request: Request, message: str) -> None:
    request.session["flash_message"] = message


def pop_flash(request: Request) -> str | None:
    return request.session.pop("flash_message", None)
