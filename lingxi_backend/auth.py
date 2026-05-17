from __future__ import annotations

import base64
import hmac
import hashlib
import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from fastapi import APIRouter, Form, HTTPException

try:
    import bcrypt
except ImportError:
    bcrypt = None

try:
    import jwt
except ImportError:
    jwt = None

from .shared import (
    _app_dir,
    _get_data_key,
    _get_db_path,
    _get_jwt_secret,
    _get_sms_provider,
    _require_data_key_bytes,
)

router = APIRouter()

AUTH_TOKEN_TTL_SEC = 8 * 3600
GUEST_TOKEN_TTL_SEC = 7 * 24 * 3600
MAX_LOGIN_FAILURES = 5
LOGIN_LOCK_SEC = 15 * 60
SMS_CODE_TTL_SEC = 5 * 60
SMS_RESEND_SEC = 60
JWT_ALGORITHM = "HS256"
JWT_ISSUER = "lingxi-assistant"

_SMS_CODES: dict[str, dict] = {}
def _jwt_b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _jwt_b64decode(data: str) -> bytes:
    padding_len = (-len(data)) % 4
    return base64.urlsafe_b64decode((data + ("=" * padding_len)).encode("ascii"))


def _jwt_encode(payload: dict, secret: str) -> str:
    if jwt is not None:
        return jwt.encode(payload, secret, algorithm=JWT_ALGORITHM)
    header = {"alg": JWT_ALGORITHM, "typ": "JWT"}
    signing_input = ".".join(
        [
            _jwt_b64encode(json.dumps(header, separators=(",", ":")).encode("utf-8")),
            _jwt_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")),
        ]
    )
    signature = hmac.new(secret.encode("utf-8"), signing_input.encode("ascii"), hashlib.sha256).digest()
    return signing_input + "." + _jwt_b64encode(signature)


def _jwt_decode(token: str, secret: str) -> dict:
    if jwt is not None:
        return jwt.decode(token, secret, algorithms=[JWT_ALGORITHM], issuer=JWT_ISSUER)
    try:
        header_b64, payload_b64, signature_b64 = str(token or "").split(".", 2)
    except ValueError as exc:
        raise ValueError("invalid_token") from exc
    signing_input = f"{header_b64}.{payload_b64}"
    expected = hmac.new(secret.encode("utf-8"), signing_input.encode("ascii"), hashlib.sha256).digest()
    if not secrets.compare_digest(_jwt_b64encode(expected), signature_b64):
        raise ValueError("invalid_signature")
    payload = json.loads(_jwt_b64decode(payload_b64).decode("utf-8"))
    if str(payload.get("iss") or "") != JWT_ISSUER:
        raise ValueError("invalid_issuer")
    exp = int(payload.get("exp") or 0)
    if exp and exp <= int(time.time()):
        raise ValueError("token_expired")
    return payload if isinstance(payload, dict) else {}


def _lookup_hash(value: str) -> str:
    key = _require_data_key_bytes()
    return hashlib.sha256((value.strip() + "|" + key.hex()).encode("utf-8")).hexdigest()


def _encrypt_text(value: str) -> tuple[str, str]:
    plain = (value or "").encode("utf-8")
    key = _require_data_key_bytes()
    iv = secrets.token_bytes(16)
    padder = padding.PKCS7(128).padder()
    padded = padder.update(plain) + padder.finalize()
    cipher = Cipher(algorithms.AES(key), modes.CBC(iv))
    encryptor = cipher.encryptor()
    ciphertext = encryptor.update(padded) + encryptor.finalize()
    return base64.b64encode(ciphertext).decode("ascii"), base64.b64encode(iv).decode("ascii")


def _decrypt_text(ciphertext_b64: str, iv_b64: str) -> str:
    if not ciphertext_b64 or not iv_b64:
        return ""
    key = _require_data_key_bytes()
    ciphertext = base64.b64decode(ciphertext_b64.encode("ascii"))
    iv = base64.b64decode(iv_b64.encode("ascii"))
    cipher = Cipher(algorithms.AES(key), modes.CBC(iv))
    decryptor = cipher.decryptor()
    padded = decryptor.update(ciphertext) + decryptor.finalize()
    unpadder = padding.PKCS7(128).unpadder()
    plain = unpadder.update(padded) + unpadder.finalize()
    return plain.decode("utf-8")


def _db_connect() -> sqlite3.Connection:
    db_path = _get_db_path()
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def _ensure_auth_db():
    with closing(_db_connect()) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id TEXT PRIMARY KEY,
                phone_lookup TEXT UNIQUE NOT NULL,
                phone_ciphertext TEXT NOT NULL,
                phone_iv TEXT NOT NULL,
                username_ciphertext TEXT NOT NULL,
                username_iv TEXT NOT NULL,
                nickname_ciphertext TEXT NOT NULL,
                nickname_iv TEXT NOT NULL,
                email_lookup TEXT DEFAULT '',
                email_ciphertext TEXT DEFAULT '',
                email_iv TEXT DEFAULT '',
                avatar_url_ciphertext TEXT DEFAULT '',
                avatar_url_iv TEXT DEFAULT '',
                id_card_ciphertext TEXT DEFAULT '',
                id_card_iv TEXT DEFAULT '',
                profile_json_ciphertext TEXT NOT NULL,
                profile_json_iv TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                failed_login_count INTEGER NOT NULL DEFAULT 0,
                locked_until REAL NOT NULL DEFAULT 0,
                session_version INTEGER NOT NULL DEFAULT 1,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS auth_sessions (
                jti TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                role TEXT NOT NULL,
                guest_session_id TEXT DEFAULT '',
                created_at REAL NOT NULL,
                expires_at REAL NOT NULL,
                revoked_at REAL NOT NULL DEFAULT 0
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_auth_sessions_user_id ON auth_sessions(user_id)")
        conn.commit()


def _cleanup_auth_sessions(now: float):
    _ensure_auth_db()
    with closing(_db_connect()) as conn:
        conn.execute("DELETE FROM auth_sessions WHERE expires_at <= ?", (float(now),))
        conn.commit()


def _serialize_profile(profile: dict) -> tuple[str, str]:
    payload = json.dumps(profile, ensure_ascii=False, separators=(",", ":"))
    return _encrypt_text(payload)


def _deserialize_profile(ciphertext: str, iv: str) -> dict:
    raw = _decrypt_text(ciphertext, iv)
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _build_user_profile_payload(
    name: str,
    age: int,
    visual_impairment_type: str,
    visual_impairment_custom: str,
    gender: str,
    phone: str,
    id_card: str,
    nickname: str = "",
    email: str = "",
    avatar_url: str = "",
) -> dict:
    return {
        "name": name,
        "nickname": nickname or name,
        "age": int(age),
        "visual_impairment_type": visual_impairment_type,
        "visual_impairment_custom": visual_impairment_custom,
        "gender": gender,
        "phone": phone,
        "id_card": id_card,
        "email": email,
        "avatar_url": avatar_url,
    }


def _row_to_user(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    profile = _deserialize_profile(str(row["profile_json_ciphertext"] or ""), str(row["profile_json_iv"] or ""))
    name = str(profile.get("name") or _decrypt_text(str(row["username_ciphertext"] or ""), str(row["username_iv"] or "")) or "用户")
    nickname = str(profile.get("nickname") or name or "用户")
    phone = str(profile.get("phone") or _decrypt_text(str(row["phone_ciphertext"] or ""), str(row["phone_iv"] or "")) or "")
    email = str(profile.get("email") or "")
    avatar_url = str(profile.get("avatar_url") or "")
    return {
        "user_id": str(row["user_id"] or ""),
        "name": name,
        "nickname": nickname,
        "phone": phone,
        "email": email,
        "avatar_url": avatar_url,
        "age": int(profile.get("age") or 0),
        "visual_impairment_type": str(profile.get("visual_impairment_type") or ""),
        "visual_impairment_custom": str(profile.get("visual_impairment_custom") or ""),
        "gender": str(profile.get("gender") or ""),
        "id_card": str(profile.get("id_card") or ""),
        "password_hash": str(row["password_hash"] or ""),
        "failed_login_count": int(row["failed_login_count"] or 0),
        "locked_until": float(row["locked_until"] or 0.0),
        "session_version": int(row["session_version"] or 1),
        "created_at": float(row["created_at"] or 0.0),
        "updated_at": float(row["updated_at"] or 0.0),
    }


def _get_user_by_phone(phone: str) -> dict | None:
    _ensure_auth_db()
    with closing(_db_connect()) as conn:
        row = conn.execute("SELECT * FROM users WHERE phone_lookup = ?", (_lookup_hash(phone),)).fetchone()
    return _row_to_user(row)


def _get_user_by_id(user_id: str) -> dict | None:
    _ensure_auth_db()
    with closing(_db_connect()) as conn:
        row = conn.execute("SELECT * FROM users WHERE user_id = ?", ((user_id or "").strip(),)).fetchone()
    return _row_to_user(row)


def _upsert_user_record(user: dict):
    _ensure_auth_db()
    profile_payload = _build_user_profile_payload(
        name=str(user.get("name") or ""),
        age=int(user.get("age") or 0),
        visual_impairment_type=str(user.get("visual_impairment_type") or ""),
        visual_impairment_custom=str(user.get("visual_impairment_custom") or ""),
        gender=str(user.get("gender") or ""),
        phone=str(user.get("phone") or ""),
        id_card=str(user.get("id_card") or ""),
        nickname=str(user.get("nickname") or user.get("name") or ""),
        email=str(user.get("email") or ""),
        avatar_url=str(user.get("avatar_url") or ""),
    )
    phone_ct, phone_iv = _encrypt_text(str(user.get("phone") or ""))
    username_ct, username_iv = _encrypt_text(str(user.get("name") or ""))
    nickname_ct, nickname_iv = _encrypt_text(str(user.get("nickname") or user.get("name") or ""))
    email_ct, email_iv = _encrypt_text(str(user.get("email") or ""))
    avatar_ct, avatar_iv = _encrypt_text(str(user.get("avatar_url") or ""))
    id_ct, id_iv = _encrypt_text(str(user.get("id_card") or ""))
    profile_ct, profile_iv = _serialize_profile(profile_payload)
    now = float(user.get("updated_at") or time.time())
    created_at = float(user.get("created_at") or now)
    with closing(_db_connect()) as conn:
        conn.execute(
            """
            INSERT INTO users (
                user_id, phone_lookup, phone_ciphertext, phone_iv,
                username_ciphertext, username_iv,
                nickname_ciphertext, nickname_iv,
                email_lookup, email_ciphertext, email_iv,
                avatar_url_ciphertext, avatar_url_iv,
                id_card_ciphertext, id_card_iv,
                profile_json_ciphertext, profile_json_iv,
                password_hash, failed_login_count, locked_until, session_version,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                phone_lookup=excluded.phone_lookup,
                phone_ciphertext=excluded.phone_ciphertext,
                phone_iv=excluded.phone_iv,
                username_ciphertext=excluded.username_ciphertext,
                username_iv=excluded.username_iv,
                nickname_ciphertext=excluded.nickname_ciphertext,
                nickname_iv=excluded.nickname_iv,
                email_lookup=excluded.email_lookup,
                email_ciphertext=excluded.email_ciphertext,
                email_iv=excluded.email_iv,
                avatar_url_ciphertext=excluded.avatar_url_ciphertext,
                avatar_url_iv=excluded.avatar_url_iv,
                id_card_ciphertext=excluded.id_card_ciphertext,
                id_card_iv=excluded.id_card_iv,
                profile_json_ciphertext=excluded.profile_json_ciphertext,
                profile_json_iv=excluded.profile_json_iv,
                password_hash=excluded.password_hash,
                failed_login_count=excluded.failed_login_count,
                locked_until=excluded.locked_until,
                session_version=excluded.session_version,
                updated_at=excluded.updated_at
            """,
            (
                str(user.get("user_id") or ""),
                _lookup_hash(str(user.get("phone") or "")),
                phone_ct,
                phone_iv,
                username_ct,
                username_iv,
                nickname_ct,
                nickname_iv,
                _lookup_hash(str(user.get("email") or "")) if str(user.get("email") or "").strip() else "",
                email_ct,
                email_iv,
                avatar_ct,
                avatar_iv,
                id_ct,
                id_iv,
                profile_ct,
                profile_iv,
                str(user.get("password_hash") or ""),
                int(user.get("failed_login_count") or 0),
                float(user.get("locked_until") or 0.0),
                int(user.get("session_version") or 1),
                created_at,
                now,
            ),
        )
        conn.commit()


def _issue_auth_token(role: str, subject_id: str, display_name: str = "", phone: str = "", guest_session_id: str = "") -> str:
    now = time.time()
    _cleanup_auth_sessions(now)
    secret = _get_jwt_secret()
    if not secret:
        raise HTTPException(status_code=500, detail="未配置 LINGXI_JWT_SECRET 或 LINGXI_DATA_KEY，无法签发登录令牌。")
    ttl = GUEST_TOKEN_TTL_SEC if role == "guest" else AUTH_TOKEN_TTL_SEC
    jti = secrets.token_urlsafe(18)
    session_version = 1
    if role == "user":
        user = _get_user_by_id(subject_id)
        if not user:
            raise HTTPException(status_code=404, detail="用户不存在，无法签发登录令牌。")
        session_version = int(user.get("session_version") or 1)
    payload = {
        "iss": JWT_ISSUER,
        "sub": subject_id,
        "role": role,
        "jti": jti,
        "name": display_name,
        "phone": phone,
        "guest_session_id": guest_session_id,
        "sv": session_version,
        "iat": int(now),
        "exp": int(now + ttl),
    }
    token = _jwt_encode(payload, secret)
    _ensure_auth_db()
    with closing(_db_connect()) as conn:
        conn.execute(
            """
            INSERT INTO auth_sessions (jti, user_id, role, guest_session_id, created_at, expires_at, revoked_at)
            VALUES (?, ?, ?, ?, ?, ?, 0)
            """,
            (jti, subject_id, role, guest_session_id, now, now + ttl),
        )
        conn.commit()
    return token


def _get_auth_context(token: str) -> dict | None:
    clean_token = (token or "").strip()
    if not clean_token:
        return None
    secret = _get_jwt_secret()
    if not secret:
        return None
    try:
        payload = _jwt_decode(clean_token, secret)
    except Exception:
        return None
    _cleanup_auth_sessions(time.time())
    _ensure_auth_db()
    with closing(_db_connect()) as conn:
        row = conn.execute(
            "SELECT * FROM auth_sessions WHERE jti = ? AND revoked_at = 0 AND expires_at > ?",
            (str(payload.get("jti") or ""), time.time()),
        ).fetchone()
    if row is None:
        return None
    role = str(payload.get("role") or "")
    subject_id = str(payload.get("sub") or "")
    info = {
        "role": role,
        "subject_id": subject_id,
        "display_name": str(payload.get("name") or ""),
        "phone": str(payload.get("phone") or ""),
        "guest_session_id": str(payload.get("guest_session_id") or ""),
        "jti": str(payload.get("jti") or ""),
    }
    if role == "user":
        user = _get_user_by_id(subject_id)
        if not user:
            return None
        if int(payload.get("sv") or 0) != int(user.get("session_version") or 1):
            return None
        info["display_name"] = str(user.get("nickname") or user.get("name") or "用户")
        info["phone"] = str(user.get("phone") or "")
        info["user"] = user
    return info


def _revoke_session(token: str):
    meta = _get_auth_context(token)
    if not meta:
        return
    _ensure_auth_db()
    with closing(_db_connect()) as conn:
        conn.execute("UPDATE auth_sessions SET revoked_at = ? WHERE jti = ?", (time.time(), str(meta.get("jti") or "")))
        conn.commit()
def _cleanup_sms_codes(now: float):
    for key, meta in list(_SMS_CODES.items()):
        if now >= float(meta.get("expires_at", 0.0)):
            _SMS_CODES.pop(key, None)


def _require_auth_token(auth_token: str, allow_guest: bool = True) -> dict:
    meta = _get_auth_context(auth_token)
    if not isinstance(meta, dict):
        raise HTTPException(status_code=401, detail="请先选择游客模式或登录账号。")
    if not allow_guest and str(meta.get("role") or "") != "user":
        raise HTTPException(status_code=403, detail="游客模式无权访问敏感数据，请登录正式账号。")
    return meta


def _mask_phone(phone: str) -> str:
    value = (phone or "").strip()
    if len(value) != 11:
        return value
    return value[:3] + "****" + value[-4:]


def _validate_name(name: str) -> str:
    value = (name or "").strip()
    if not re.fullmatch(r"[A-Za-z\u4e00-\u9fff]{2,20}", value):
        raise HTTPException(status_code=400, detail="姓名需为 2 到 20 位汉字或字母，且不能包含特殊符号。")
    return value


def _validate_age(age: str) -> int:
    value = str(age or "").strip()
    if not re.fullmatch(r"\d{1,3}", value):
        raise HTTPException(status_code=400, detail="年龄必须是 1 到 120 的整数。")
    num = int(value)
    if not (1 <= num <= 120):
        raise HTTPException(status_code=400, detail="年龄必须在 1 到 120 之间。")
    return num


def _extract_birth_year(id_card: str) -> int | None:
    value = (id_card or "").strip().upper()
    if not value:
        return None
    if not re.fullmatch(r"\d{17}[\dX]", value):
        raise HTTPException(status_code=400, detail="身份证号格式不正确。")
    year = int(value[6:10])
    month = int(value[10:12])
    day = int(value[12:14])
    try:
        datetime(year, month, day)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="身份证出生日期无效。") from exc
    return year


def _validate_visual_impairment(visual_type: str, visual_custom: str) -> tuple[str, str]:
    base = (visual_type or "").strip()
    custom = (visual_custom or "").strip()
    allowed = {"全盲", "低视力", "色盲", "其他"}
    if base not in allowed:
        raise HTTPException(status_code=400, detail="视觉障碍类型不合法。")
    if base == "其他" and not custom:
        raise HTTPException(status_code=400, detail="当视觉障碍类型选择“其他”时，必须填写补充说明。")
    return base, custom[:40]


def _validate_gender(gender: str) -> str:
    value = (gender or "").strip()
    if value not in {"男", "女", "不愿透露"}:
        raise HTTPException(status_code=400, detail="性别选项不合法。")
    return value


def _validate_phone(phone: str) -> str:
    value = (phone or "").strip()
    if not re.fullmatch(r"1[3-9]\d{9}", value):
        raise HTTPException(status_code=400, detail="手机号必须是大陆 11 位数字。")
    return value


def _validate_password(password: str) -> str:
    value = password or ""
    if not 8 <= len(value) <= 20:
        raise HTTPException(status_code=400, detail="密码长度必须在 8 到 20 位之间。")
    if not re.search(r"[a-z]", value) or not re.search(r"[A-Z]", value) or not re.search(r"\d", value):
        raise HTTPException(status_code=400, detail="密码必须同时包含大写字母、小写字母和数字。")
    return value


def _validate_nickname(nickname: str, fallback: str = "用户") -> str:
    value = (nickname or "").strip() or fallback
    value = re.sub(r"\s+", " ", value)
    if len(value) < 2 or len(value) > 20 or not re.fullmatch(r"[A-Za-z0-9\u4e00-\u9fff ]{2,20}", value):
        raise HTTPException(status_code=400, detail="昵称需为 2 到 20 位汉字、字母、数字或空格。")
    return value


def _validate_email(email: str) -> str:
    value = (email or "").strip()
    if not value:
        return ""
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
        raise HTTPException(status_code=400, detail="邮箱格式不正确。")
    return value


def _validate_avatar_url(url: str) -> str:
    value = (url or "").strip()
    if not value:
        return ""
    if not re.fullmatch(r"https?://[^\s]+", value):
        raise HTTPException(status_code=400, detail="头像地址必须是有效的 http 或 https URL。")
    return value[:300]


def _password_hash(password: str) -> str:
    if bcrypt is not None:
        return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120000)
    return f"pbkdf2_sha256${salt}${base64.b64encode(digest).decode('ascii')}"


def _password_matches(password: str, password_hash: str) -> bool:
    try:
        if bcrypt is not None and not str(password_hash or "").startswith("pbkdf2_sha256$"):
            return bcrypt.checkpw((password or "").encode("utf-8"), (password_hash or "").encode("utf-8"))
        scheme, salt, digest_b64 = str(password_hash or "").split("$", 2)
        if scheme != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac("sha256", (password or "").encode("utf-8"), salt.encode("utf-8"), 120000)
        return secrets.compare_digest(base64.b64encode(digest).decode("ascii"), digest_b64)
    except Exception:
        return False


def _public_user_profile(user: dict) -> dict:
    return {
        "user_id": str(user.get("user_id") or ""),
        "display_name": str(user.get("nickname") or user.get("name") or "用户"),
        "nickname": str(user.get("nickname") or user.get("name") or "用户"),
        "phone_masked": _mask_phone(str(user.get("phone") or "")),
        "email": str(user.get("email") or ""),
        "avatar_url": str(user.get("avatar_url") or ""),
        "role": "user",
        "visual_impairment_type": str(user.get("visual_impairment_type") or ""),
    }


def _sms_key(phone: str, purpose: str) -> str:
    return f"{purpose}:{phone}"


def _send_sms_code(phone: str, purpose: str) -> dict:
    now = time.time()
    _cleanup_sms_codes(now)
    key = _sms_key(phone, purpose)
    existing = _SMS_CODES.get(key)
    if isinstance(existing, dict):
        remaining = int(float(existing.get("sent_at", 0.0)) + SMS_RESEND_SEC - now)
        if remaining > 0:
            raise HTTPException(status_code=429, detail=f"验证码发送过于频繁，请 {remaining} 秒后再试。")
    code = f"{secrets.randbelow(1000000):06d}"
    _SMS_CODES[key] = {"code": code, "sent_at": now, "expires_at": now + SMS_CODE_TTL_SEC}
    payload = {
        "ok": True,
        "sms_provider": _get_sms_provider(),
        "resend_after_sec": SMS_RESEND_SEC,
        "expires_in_sec": SMS_CODE_TTL_SEC,
    }
    if _get_sms_provider() == "mock":
        payload["dev_code"] = code
    return payload


def _consume_sms_code(phone: str, purpose: str, code: str):
    now = time.time()
    _cleanup_sms_codes(now)
    key = _sms_key(phone, purpose)
    meta = _SMS_CODES.get(key)
    if not isinstance(meta, dict):
        raise HTTPException(status_code=400, detail="验证码不存在或已失效，请重新发送。")
    if str(meta.get("code") or "") != str(code or "").strip():
        raise HTTPException(status_code=400, detail="验证码错误。")
    if now >= float(meta.get("expires_at", 0.0)):
        _SMS_CODES.pop(key, None)
        raise HTTPException(status_code=400, detail="验证码已过期，请重新发送。")
    _SMS_CODES.pop(key, None)


@router.get("/api/auth/status")
async def auth_status(auth_token: str = ""):
    meta = _get_auth_context(auth_token) if auth_token else None
    user = meta.get("user") if isinstance(meta, dict) and isinstance(meta.get("user"), dict) else None
    return {
        "ok": True,
        "authenticated": bool(meta),
        "role": str(meta.get("role") or "") if isinstance(meta, dict) else "",
        "display_name": str(meta.get("display_name") or "") if isinstance(meta, dict) else "",
        "phone_masked": _mask_phone(str(meta.get("phone") or "")) if isinstance(meta, dict) else "",
        "user": _public_user_profile(user) if isinstance(user, dict) else None,
        "guest_allowed": True,
        "sms_provider": _get_sms_provider(),
        "data_key_configured": bool(_get_data_key()),
        "db_ready": True,
    }


@router.post("/api/auth/guest")
async def auth_guest_login(guest_session_id: str = Form("")):
    guest_id = (guest_session_id or "").strip() or ("guest_" + secrets.token_hex(8))
    token = _issue_auth_token("guest", guest_id, "游客", guest_session_id=guest_id)
    return {
        "ok": True,
        "token": token,
        "role": "guest",
        "guest_session_id": guest_id,
        "display_name": "游客",
        "limitations": "游客模式可使用基础对话与导航，但无法访问账号资料导出、删除等敏感功能。",
    }


@router.post("/api/auth/request-code")
async def auth_request_code(phone: str = Form(""), purpose: str = Form("register")):
    cleaned_phone = _validate_phone(phone)
    cleaned_purpose = (purpose or "").strip().lower()
    if cleaned_purpose not in {"register", "reset"}:
        raise HTTPException(status_code=400, detail="验证码用途不合法。")
    exists = _get_user_by_phone(cleaned_phone) is not None
    if cleaned_purpose == "register" and exists:
        raise HTTPException(status_code=400, detail="该手机号已注册，请直接登录。")
    if cleaned_purpose == "reset" and not exists:
        raise HTTPException(status_code=404, detail="该手机号尚未注册，无法找回密码。")
    return _send_sms_code(cleaned_phone, cleaned_purpose)


@router.post("/api/auth/register", status_code=201)
async def auth_register(
    name: str = Form(""),
    age: str = Form(""),
    visual_impairment_type: str = Form(""),
    visual_impairment_custom: str = Form(""),
    gender: str = Form(""),
    phone: str = Form(""),
    sms_code: str = Form(""),
    password: str = Form(""),
    id_card: str = Form(""),
    nickname: str = Form(""),
    email: str = Form(""),
):
    cleaned_name = _validate_name(name)
    cleaned_age = _validate_age(age)
    cleaned_visual_type, cleaned_visual_custom = _validate_visual_impairment(visual_impairment_type, visual_impairment_custom)
    cleaned_gender = _validate_gender(gender)
    cleaned_phone = _validate_phone(phone)
    cleaned_password = _validate_password(password)
    cleaned_nickname = _validate_nickname(nickname, cleaned_name)
    cleaned_email = _validate_email(email)
    cleaned_id_card = (id_card or "").strip().upper()
    birth_year = _extract_birth_year(cleaned_id_card)
    if birth_year is not None:
        current_year = datetime.now().year
        inferred_age = current_year - birth_year
        if abs(inferred_age - cleaned_age) > 1:
            raise HTTPException(status_code=400, detail="年龄与身份证出生年份不一致，请检查后重试。")
    _consume_sms_code(cleaned_phone, "register", sms_code)
    if _get_user_by_phone(cleaned_phone):
        raise HTTPException(status_code=400, detail="该手机号已注册，请直接登录。")
    now = time.time()
    user = {
        "user_id": "u_" + secrets.token_hex(10),
        "name": cleaned_name,
        "nickname": cleaned_nickname,
        "email": cleaned_email,
        "avatar_url": "",
        "age": cleaned_age,
        "visual_impairment_type": cleaned_visual_type,
        "visual_impairment_custom": cleaned_visual_custom,
        "gender": cleaned_gender,
        "phone": cleaned_phone,
        "id_card": cleaned_id_card,
        "password_hash": _password_hash(cleaned_password),
        "failed_login_count": 0,
        "locked_until": 0.0,
        "session_version": 1,
        "created_at": now,
        "updated_at": now,
    }
    _upsert_user_record(user)
    token = _issue_auth_token("user", user["user_id"], cleaned_nickname, cleaned_phone)
    return {"ok": True, "token": token, "role": "user", "user": _public_user_profile(user)}


@router.post("/api/auth/login")
async def auth_login(phone: str = Form(""), password: str = Form("")):
    cleaned_phone = _validate_phone(phone)
    user = _get_user_by_phone(cleaned_phone)
    if not user:
        raise HTTPException(status_code=404, detail="账号不存在，请先注册。")
    now = time.time()
    locked_until = float(user.get("locked_until") or 0.0)
    if locked_until > now:
        remain = int(locked_until - now)
        raise HTTPException(status_code=429, detail=f"密码错误次数过多，请 {remain} 秒后再试。")
    if not _password_matches(password, str(user.get("password_hash") or "")):
        user["failed_login_count"] = int(user.get("failed_login_count") or 0) + 1
        if int(user["failed_login_count"]) >= MAX_LOGIN_FAILURES:
            user["locked_until"] = now + LOGIN_LOCK_SEC
            user["failed_login_count"] = 0
        user["updated_at"] = now
        _upsert_user_record(user)
        raise HTTPException(status_code=401, detail="手机号或密码错误。")
    user["failed_login_count"] = 0
    user["locked_until"] = 0.0
    user["updated_at"] = now
    _upsert_user_record(user)
    token = _issue_auth_token("user", str(user.get("user_id") or ""), str(user.get("nickname") or user.get("name") or "用户"), cleaned_phone)
    return {"ok": True, "token": token, "role": "user", "user": _public_user_profile(user)}


@router.post("/api/auth/password/reset")
async def auth_password_reset(phone: str = Form(""), sms_code: str = Form(""), new_password: str = Form("")):
    cleaned_phone = _validate_phone(phone)
    cleaned_password = _validate_password(new_password)
    _consume_sms_code(cleaned_phone, "reset", sms_code)
    user = _get_user_by_phone(cleaned_phone)
    if not user:
        raise HTTPException(status_code=404, detail="账号不存在。")
    user["password_hash"] = _password_hash(cleaned_password)
    user["failed_login_count"] = 0
    user["locked_until"] = 0.0
    user["session_version"] = int(user.get("session_version") or 1) + 1
    user["updated_at"] = time.time()
    _upsert_user_record(user)
    token = _issue_auth_token("user", str(user.get("user_id") or ""), str(user.get("nickname") or user.get("name") or "用户"), cleaned_phone)
    return {"ok": True, "token": token, "role": "user", "user": _public_user_profile(user)}


@router.post("/api/auth/logout")
async def auth_logout(auth_token: str = Form("")):
    token = (auth_token or "").strip()
    if token:
        _revoke_session(token)
    return {"ok": True}


@router.get("/api/auth/docs")
async def auth_docs():
    return {
        "ok": True,
        "routes": [
            {"method": "GET", "path": "/api/auth/status", "desc": "校验当前登录状态"},
            {"method": "POST", "path": "/api/auth/guest", "desc": "游客模式进入"},
            {"method": "POST", "path": "/api/auth/request-code", "desc": "发送注册/找回密码验证码"},
            {"method": "POST", "path": "/api/auth/register", "desc": "注册并返回 JWT"},
            {"method": "POST", "path": "/api/auth/login", "desc": "登录并返回 JWT"},
            {"method": "POST", "path": "/api/auth/password/reset", "desc": "验证码重置密码"},
            {"method": "POST", "path": "/api/auth/logout", "desc": "退出登录并吊销当前会话"},
            {"method": "GET", "path": "/api/profile", "desc": "读取当前用户资料"},
            {"method": "POST", "path": "/api/profile", "desc": "更新昵称、邮箱、手机号、头像"},
            {"method": "GET", "path": "/api/privacy/export", "desc": "导出个人数据"},
            {"method": "POST", "path": "/api/privacy/delete", "desc": "删除个人数据"},
        ],
    }


@router.get("/api/profile")
async def profile_get(auth_token: str = ""):
    meta = _require_auth_token(auth_token, allow_guest=False)
    user = meta.get("user") if isinstance(meta, dict) else None
    if not isinstance(user, dict):
        raise HTTPException(status_code=404, detail="未找到当前账号资料。")
    return {
        "ok": True,
        "profile": {
            "user_id": str(user.get("user_id") or ""),
            "name": str(user.get("name") or ""),
            "nickname": str(user.get("nickname") or user.get("name") or ""),
            "email": str(user.get("email") or ""),
            "phone": str(user.get("phone") or ""),
            "phone_masked": _mask_phone(str(user.get("phone") or "")),
            "avatar_url": str(user.get("avatar_url") or ""),
            "age": int(user.get("age") or 0),
            "visual_impairment_type": str(user.get("visual_impairment_type") or ""),
            "visual_impairment_custom": str(user.get("visual_impairment_custom") or ""),
            "gender": str(user.get("gender") or ""),
        },
    }


@router.post("/api/profile")
async def profile_update(
    auth_token: str = Form(""),
    nickname: str = Form(""),
    email: str = Form(""),
    phone: str = Form(""),
    avatar_url: str = Form(""),
):
    meta = _require_auth_token(auth_token, allow_guest=False)
    user = meta.get("user") if isinstance(meta, dict) else None
    if not isinstance(user, dict):
        raise HTTPException(status_code=404, detail="未找到当前账号资料。")
    next_phone = _validate_phone(phone or str(user.get("phone") or ""))
    if next_phone != str(user.get("phone") or ""):
        existing = _get_user_by_phone(next_phone)
        if existing and str(existing.get("user_id") or "") != str(user.get("user_id") or ""):
            raise HTTPException(status_code=400, detail="该手机号已被其他账号使用。")
    user["nickname"] = _validate_nickname(nickname, str(user.get("name") or "用户"))
    user["email"] = _validate_email(email)
    user["avatar_url"] = _validate_avatar_url(avatar_url)
    user["phone"] = next_phone
    user["updated_at"] = time.time()
    _upsert_user_record(user)
    return {"ok": True, "user": _public_user_profile(user)}


@router.get("/api/privacy/export")
async def privacy_export(auth_token: str = ""):
    meta = _require_auth_token(auth_token, allow_guest=False)
    user = meta.get("user") if isinstance(meta, dict) else None
    if not isinstance(user, dict):
        raise HTTPException(status_code=404, detail="未找到当前账号数据。")
    export_payload = {
        "exported_at": datetime.now().isoformat(),
        "legal_basis": "GDPR/PIPL data export",
        "profile": {
            "user_id": str(user.get("user_id") or ""),
            "name": str(user.get("name") or ""),
            "age": int(user.get("age") or 0),
            "visual_impairment_type": str(user.get("visual_impairment_type") or ""),
            "visual_impairment_custom": str(user.get("visual_impairment_custom") or ""),
            "gender": str(user.get("gender") or ""),
            "phone": str(user.get("phone") or ""),
            "id_card": str(user.get("id_card") or ""),
            "created_at": float(user.get("created_at") or 0.0),
            "updated_at": float(user.get("updated_at") or 0.0),
        },
    }
    return {"ok": True, "data": export_payload}


@router.post("/api/privacy/delete")
async def privacy_delete(auth_token: str = Form(""), password: str = Form(""), confirmation: str = Form("")):
    meta = _require_auth_token(auth_token, allow_guest=False)
    if (confirmation or "").strip().upper() != "DELETE":
        raise HTTPException(status_code=400, detail="删除确认词不正确，请输入 DELETE。")
    target_user = meta.get("user") if isinstance(meta, dict) else None
    if not isinstance(target_user, dict):
        raise HTTPException(status_code=404, detail="未找到当前账号数据。")
    if not _password_matches(password, str(target_user.get("password_hash") or "")):
        raise HTTPException(status_code=401, detail="密码校验失败，无法执行删除。")
    _ensure_auth_db()
    with closing(_db_connect()) as conn:
        conn.execute("DELETE FROM auth_sessions WHERE user_id = ?", (str(target_user.get("user_id") or ""),))
        conn.execute("DELETE FROM users WHERE user_id = ?", (str(target_user.get("user_id") or ""),))
        conn.commit()
    return {"ok": True, "deleted": True}
