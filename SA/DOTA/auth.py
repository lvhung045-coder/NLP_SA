# -*- coding: utf-8 -*-
"""
auth.py — Xác thực mật khẩu (scrypt), quản lý phiên đăng nhập và phân quyền RBAC (owner / staff).
"""

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException, Request

try:
    from DOTA.database import (
        create_auth_session,
        delete_auth_session,
        get_auth_session,
    )
except ImportError:
    from database import (
        create_auth_session,
        delete_auth_session,
        get_auth_session,
    )

SESSION_COOKIE_NAME = "phobert_session"
SESSION_TTL_DAYS = 7


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1)
    return f"{salt.hex()}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt_hex, dk_hex = stored_hash.split("$", 1)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(dk_hex)
        actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1)
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def issue_session_token(user_id: int, shop_id: int) -> str:
    raw = secrets.token_urlsafe(32)
    expires = (datetime.now(timezone.utc) + timedelta(days=SESSION_TTL_DAYS)).strftime("%Y-%m-%d %H:%M:%S")
    create_auth_session(_hash_token(raw), user_id, shop_id, expires)
    return raw


def revoke_session_token(raw_token: str):
    if raw_token:
        delete_auth_session(_hash_token(raw_token))


def extract_token_from_request(request: Request) -> str:
    cookie_tok = request.cookies.get(SESSION_COOKIE_NAME, "")
    if cookie_tok:
        return cookie_tok
    auth_hdr = request.headers.get("Authorization", "")
    if auth_hdr.lower().startswith("bearer "):
        return auth_hdr[7:].strip()
    return ""


def get_current_user(request: Request) -> dict:
    raw_tok = extract_token_from_request(request)
    if not raw_tok:
        raise HTTPException(status_code=401, detail="Vui lòng đăng nhập để tiếp tục.")
    sess = get_auth_session(_hash_token(raw_tok))
    if not sess:
        raise HTTPException(status_code=401, detail="Phiên đăng nhập không hợp lệ hoặc đã hết hạn.")
    if not sess["is_active"]:
        raise HTTPException(status_code=403, detail="Tài khoản đã bị khóa bởi Chủ shop.")

    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    if sess["expires_at"] < now_str:
        delete_auth_session(_hash_token(raw_tok))
        raise HTTPException(status_code=401, detail="Phiên đăng nhập đã hết hạn, vui lòng đăng nhập lại.")

    return {
        "user_id": sess["user_id"],
        "shop_id": sess["shop_id"],
        "username": sess["username"],
        "full_name": sess["full_name"],
        "role": sess["role"],
        "shop_name": sess["shop_name"],
        "shop_industry": sess["shop_industry"],
        "invite_code": sess["invite_code"] if sess["role"] == "owner" else "",
    }


def require_owner(user: dict = Depends(get_current_user)) -> dict:
    if user["role"] != "owner":
        raise HTTPException(status_code=403, detail="Chỉ Chủ shop mới có quyền thực hiện thao tác này.")
    return user
