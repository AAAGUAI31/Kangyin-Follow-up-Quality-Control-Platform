import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session
from .db import SessionLocal
from .models import User

def hash_password(password):
    salt = secrets.token_bytes(16)
    key = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 300000)
    return base64.b64encode(salt + key).decode()

def verify_password(password, stored):
    try:
        raw = base64.b64decode(stored)
        key = hashlib.pbkdf2_hmac("sha256", password.encode(), raw[:16], 300000)
        return hmac.compare_digest(key, raw[16:])
    except Exception:
        return False

def secret():
    value = os.environ.get("SECRET_KEY", "")
    if len(value) < 32:
        raise RuntimeError("SECRET_KEY must contain at least 32 characters")
    return value.encode()

def token_for(user):
    payload = base64.urlsafe_b64encode(json.dumps({"sub": user.id, "exp": int(time.time()) + 12 * 3600}).encode()).decode().rstrip("=")
    signature = hmac.new(secret(), payload.encode(), hashlib.sha256).hexdigest()
    return payload + "." + signature

def db_session():
    with SessionLocal() as db:
        yield db

def current_user(authorization: str = Header(default=""), db: Session = Depends(db_session)):
    try:
        scheme, token = authorization.split(" ", 1)
        payload, signature = token.split(".", 1)
        if scheme.lower() != "bearer" or not hmac.compare_digest(hmac.new(secret(), payload.encode(), hashlib.sha256).hexdigest(), signature):
            raise ValueError()
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        if data["exp"] < time.time():
            raise ValueError()
        user = db.get(User, data["sub"])
        if user:
            return user
    except (ValueError, KeyError, UnicodeDecodeError):
        pass
    raise HTTPException(401, "请登录")

def admin(user: User = Depends(current_user)):
    if user.role != "admin":
        raise HTTPException(403, "需要管理员权限")
    return user

