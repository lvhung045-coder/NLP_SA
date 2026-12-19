# -*- coding: utf-8 -*-
"""
database.py — Tầng lưu trữ SQLite cho hệ thống PhoBERT Analytics (Multi-Tenant).
Quản lý 7 bảng: shops, shop_configs, users, auth_sessions, analysis_sessions, reviews, gemini_reports.
"""

import base64
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from config import BATCH_SIZE, DATA_DIR
from gemini_advisor import DEFAULT_GEMINI_MODEL, load_gemini_config
from topics import DEFAULT_INDUSTRY_PRESETS

DB_PATH = os.path.join(DATA_DIR, "phobert_analytics.db")
SECRET_KEY_PATH = os.path.join(DATA_DIR, ".server_secret")


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _get_server_secret() -> bytes:
    env_sec = os.environ.get("PHOBERT_SECRET_KEY", "").strip()
    if env_sec:
        return hashlib.sha256(env_sec.encode("utf-8")).digest()
    os.makedirs(os.path.dirname(SECRET_KEY_PATH), exist_ok=True)
    if os.path.exists(SECRET_KEY_PATH):
        with open(SECRET_KEY_PATH, "rb") as f:
            raw = f.read().strip()
        if len(raw) >= 32:
            return hashlib.sha256(raw).digest()
    raw = secrets.token_bytes(32)
    with open(SECRET_KEY_PATH, "wb") as f:
        f.write(raw)
    return hashlib.sha256(raw).digest()


def encrypt_secret(plaintext: str) -> str:
    """Mã hóa API key bằng HMAC-SHA256 CTR + tag xác thực trước khi lưu DB."""
    if not plaintext:
        return ""
    key = _get_server_secret()
    nonce = secrets.token_bytes(16)
    pt = plaintext.encode("utf-8")
    stream = bytearray()
    counter = 0
    while len(stream) < len(pt):
        block = hmac.new(key, nonce + counter.to_bytes(4, "big"), hashlib.sha256).digest()
        stream.extend(block)
        counter += 1
    ct = bytes(a ^ b for a, b in zip(pt, stream[: len(pt)]))
    tag = hmac.new(key, nonce + ct, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(nonce + tag + ct).decode("ascii")


def decrypt_secret(token: str) -> str:
    if not token:
        return ""
    try:
        raw = base64.urlsafe_b64decode(token.encode("ascii"))
        if len(raw) < 48:
            return ""
        nonce, tag, ct = raw[:16], raw[16:48], raw[48:]
        key = _get_server_secret()
        expected = hmac.new(key, nonce + ct, hashlib.sha256).digest()
        if not hmac.compare_digest(tag, expected):
            return ""
        stream = bytearray()
        counter = 0
        while len(stream) < len(ct):
            stream.extend(hmac.new(key, nonce + counter.to_bytes(4, "big"), hashlib.sha256).digest())
            counter += 1
        return bytes(a ^ b for a, b in zip(ct, stream[: len(ct)])).decode("utf-8")
    except Exception:
        return ""


@contextmanager
def get_conn():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS shops (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                industry TEXT NOT NULL,
                invite_code TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS shop_configs (
                shop_id INTEGER PRIMARY KEY,
                display_shop_name TEXT NOT NULL,
                low_conf_threshold REAL NOT NULL DEFAULT 0.45,
                emoji_mode TEXT NOT NULL DEFAULT 'label',
                max_rows INTEGER NOT NULL DEFAULT 5000,
                batch_size INTEGER NOT NULL DEFAULT 16,
                topics_json TEXT NOT NULL,
                gemini_api_key_enc TEXT NOT NULL DEFAULT '',
                gemini_model TEXT NOT NULL DEFAULT 'gemini-3.8-flash',
                updated_at TEXT NOT NULL,
                FOREIGN KEY (shop_id) REFERENCES shops(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                shop_id INTEGER NOT NULL,
                username TEXT NOT NULL UNIQUE,
                full_name TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('owner', 'staff')),
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                FOREIGN KEY (shop_id) REFERENCES shops(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS auth_sessions (
                token_hash TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                shop_id INTEGER NOT NULL,
                expires_at TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY (shop_id) REFERENCES shops(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS analysis_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                shop_id INTEGER NOT NULL,
                created_by INTEGER NOT NULL,
                title TEXT NOT NULL,
                source_type TEXT NOT NULL DEFAULT 'direct',
                source_name TEXT NOT NULL DEFAULT '',
                total_rows INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                FOREIGN KEY (shop_id) REFERENCES shops(id) ON DELETE CASCADE,
                FOREIGN KEY (created_by) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS reviews (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL,
                shop_id INTEGER NOT NULL,
                stt INTEGER NOT NULL,
                text TEXT NOT NULL,
                normalized_text TEXT NOT NULL DEFAULT '',
                star REAL,
                date TEXT NOT NULL DEFAULT '',
                product TEXT NOT NULL DEFAULT '',
                sentiment TEXT NOT NULL,
                raw_sentiment TEXT NOT NULL DEFAULT '',
                sentiment_display TEXT NOT NULL,
                sentiment_conf REAL NOT NULL DEFAULT 0.0,
                emotion TEXT NOT NULL,
                emotion_display TEXT NOT NULL,
                emotion_conf REAL NOT NULL DEFAULT 0.0,
                is_ood INTEGER NOT NULL DEFAULT 0,
                truncated INTEGER NOT NULL DEFAULT 0,
                is_duplicate INTEGER NOT NULL DEFAULT 0,
                low_conf INTEGER NOT NULL DEFAULT 0,
                edge_notes TEXT NOT NULL DEFAULT '',
                topics_json TEXT NOT NULL DEFAULT '[]',
                star_mismatch TEXT NOT NULL DEFAULT '',
                urgency_score INTEGER NOT NULL DEFAULT 0,
                priority_level TEXT NOT NULL DEFAULT 'Thấp',
                reply TEXT NOT NULL DEFAULT '',
                gemini_advice_json TEXT NOT NULL DEFAULT '',
                processed INTEGER NOT NULL DEFAULT 0,
                assigned_to INTEGER,
                handled_by INTEGER,
                handled_at TEXT NOT NULL DEFAULT '',
                internal_note TEXT NOT NULL DEFAULT '',
                FOREIGN KEY (session_id) REFERENCES analysis_sessions(id) ON DELETE CASCADE,
                FOREIGN KEY (shop_id) REFERENCES shops(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_reviews_shop_session
                ON reviews(shop_id, session_id, stt);

            CREATE TABLE IF NOT EXISTS gemini_reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL,
                shop_id INTEGER NOT NULL,
                created_by INTEGER NOT NULL,
                model_used TEXT NOT NULL,
                scope_desc TEXT NOT NULL DEFAULT '',
                report_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (session_id) REFERENCES analysis_sessions(id) ON DELETE CASCADE,
                FOREIGN KEY (shop_id) REFERENCES shops(id) ON DELETE CASCADE,
                FOREIGN KEY (created_by) REFERENCES users(id) ON DELETE CASCADE
            );
            """
        )


def _gen_invite_code() -> str:
    return secrets.token_hex(4).upper()


def create_shop_with_owner(
    shop_name: str,
    industry: str,
    username: str,
    full_name: str,
    password_hash: str,
) -> dict:
    """Tạo cửa hàng mới, cấu hình mặc định và tài khoản Chủ shop đầu tiên."""
    ind = industry if industry in DEFAULT_INDUSTRY_PRESETS else next(iter(DEFAULT_INDUSTRY_PRESETS))
    now = _utc_now()
    presets = {ind: DEFAULT_INDUSTRY_PRESETS[ind]}
    for k, v in DEFAULT_INDUSTRY_PRESETS.items():
        if k not in presets:
            presets[k] = v

    with get_conn() as conn:
        shop_count = conn.execute("SELECT COUNT(*) FROM shops").fetchone()[0]
        legacy_key_enc = ""
        legacy_model = DEFAULT_GEMINI_MODEL
        if shop_count == 0:
            lg = load_gemini_config()
            if lg.get("api_key"):
                legacy_key_enc = encrypt_secret(lg["api_key"])
            if lg.get("model"):
                legacy_model = lg["model"]

        invite_code = _gen_invite_code()
        cur = conn.execute(
            "INSERT INTO shops (name, industry, invite_code, created_at) VALUES (?, ?, ?, ?)",
            (shop_name.strip(), ind, invite_code, now),
        )
        shop_id = cur.lastrowid

        conn.execute(
            """
            INSERT INTO shop_configs (
                shop_id, display_shop_name, low_conf_threshold, emoji_mode,
                max_rows, batch_size, topics_json, gemini_api_key_enc, gemini_model, updated_at
            ) VALUES (?, ?, 0.45, 'label', 5000, ?, ?, ?, ?, ?)
            """,
            (
                shop_id,
                shop_name.strip(),
                BATCH_SIZE,
                json.dumps(presets, ensure_ascii=False),
                legacy_key_enc,
                legacy_model,
                now,
            ),
        )

        ucur = conn.execute(
            """
            INSERT INTO users (shop_id, username, full_name, password_hash, role, is_active, created_at)
            VALUES (?, ?, ?, ?, 'owner', 1, ?)
            """,
            (shop_id, username.strip().lower(), full_name.strip() or username.strip(), password_hash, now),
        )
        user_id = ucur.lastrowid

    return {
        "shop_id": shop_id,
        "shop_name": shop_name.strip(),
        "invite_code": invite_code,
        "user_id": user_id,
        "username": username.strip().lower(),
        "role": "owner",
    }


def get_shop_by_invite(invite_code: str) -> dict | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM shops WHERE UPPER(invite_code) = ?",
            (invite_code.strip().upper(),),
        ).fetchone()
        return dict(row) if row else None


def get_shop_by_id(shop_id: int) -> dict | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM shops WHERE id = ?", (shop_id,)).fetchone()
        return dict(row) if row else None


def rotate_shop_invite(shop_id: int) -> str:
    new_code = _gen_invite_code()
    with get_conn() as conn:
        conn.execute("UPDATE shops SET invite_code = ? WHERE id = ?", (new_code, shop_id))
    return new_code


def create_user(shop_id: int, username: str, full_name: str, password_hash: str, role: str = "staff") -> dict:
    now = _utc_now()
    uname = username.strip().lower()
    fname = full_name.strip() or uname
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO users (shop_id, username, full_name, password_hash, role, is_active, created_at)
            VALUES (?, ?, ?, ?, ?, 1, ?)
            """,
            (shop_id, uname, fname, password_hash, role, now),
        )
        uid = cur.lastrowid
    return {"id": uid, "shop_id": shop_id, "username": uname, "full_name": fname, "role": role, "is_active": 1}


def get_user_by_username(username: str) -> dict | None:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT u.*, s.name AS shop_name, s.industry AS shop_industry, s.invite_code AS invite_code
            FROM users u JOIN shops s ON u.shop_id = s.id
            WHERE u.username = ?
            """,
            (username.strip().lower(),),
        ).fetchone()
        return dict(row) if row else None


def get_user_by_id(user_id: int) -> dict | None:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT u.*, s.name AS shop_name, s.industry AS shop_industry, s.invite_code AS invite_code
            FROM users u JOIN shops s ON u.shop_id = s.id
            WHERE u.id = ?
            """,
            (user_id,),
        ).fetchone()
        return dict(row) if row else None


def list_shop_users(shop_id: int) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, shop_id, username, full_name, role, is_active, created_at FROM users WHERE shop_id = ? ORDER BY id ASC",
            (shop_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def update_user_status(shop_id: int, user_id: int, is_active: bool) -> bool:
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE users SET is_active = ? WHERE id = ? AND shop_id = ? AND role != 'owner'",
            (1 if is_active else 0, user_id, shop_id),
        )
        if not is_active and cur.rowcount > 0:
            conn.execute("DELETE FROM auth_sessions WHERE user_id = ?", (user_id,))
        return cur.rowcount > 0


def update_user_password(user_id: int, new_hash: str):
    with get_conn() as conn:
        conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (new_hash, user_id))


def create_auth_session(token_hash: str, user_id: int, shop_id: int, expires_at: str):
    now = _utc_now()
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO auth_sessions (token_hash, user_id, shop_id, expires_at, created_at) VALUES (?, ?, ?, ?, ?)",
            (token_hash, user_id, shop_id, expires_at, now),
        )


def get_auth_session(token_hash: str) -> dict | None:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT a.token_hash, a.expires_at, u.id AS user_id, u.shop_id, u.username,
                   u.full_name, u.role, u.is_active, s.name AS shop_name, s.industry AS shop_industry, s.invite_code
            FROM auth_sessions a
            JOIN users u ON a.user_id = u.id
            JOIN shops s ON a.shop_id = s.id
            WHERE a.token_hash = ?
            """,
            (token_hash,),
        ).fetchone()
        return dict(row) if row else None


def delete_auth_session(token_hash: str):
    with get_conn() as conn:
        conn.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (token_hash,))


def get_shop_config(shop_id: int) -> dict:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT sc.*, s.industry AS shop_industry, s.name AS raw_shop_name
            FROM shop_configs sc JOIN shops s ON sc.shop_id = s.id
            WHERE sc.shop_id = ?
            """,
            (shop_id,),
        ).fetchone()
    if not row:
        raise KeyError(f"Không tìm thấy cấu hình cho shop #{shop_id}")
    d = dict(row)
    presets = json.loads(d["topics_json"])
    return {
        "shop_id": shop_id,
        "shop_name": d["display_shop_name"],
        "industry": d["shop_industry"],
        "presets": presets,
        "low_conf_threshold": float(d["low_conf_threshold"]),
        "emoji_mode": d["emoji_mode"],
        "max_rows": int(d["max_rows"]),
        "batch_size": int(d["batch_size"]),
        "gemini_api_key": decrypt_secret(d["gemini_api_key_enc"]),
        "gemini_model": d["gemini_model"] or DEFAULT_GEMINI_MODEL,
    }


def save_shop_config(
    shop_id: int,
    display_shop_name: str,
    industry: str,
    low_conf_threshold: float,
    emoji_mode: str,
    max_rows: int,
    batch_size: int,
    presets: dict,
    gemini_api_key: str | None = None,
    gemini_model: str | None = None,
    clear_gemini_key: bool = False,
):
    cur = get_shop_config(shop_id)
    now = _utc_now()
    if clear_gemini_key:
        enc_key = ""
    elif gemini_api_key is not None:
        enc_key = encrypt_secret(gemini_api_key.strip())
    else:
        enc_key = encrypt_secret(cur["gemini_api_key"]) if cur["gemini_api_key"] else ""
    mdl = gemini_model or cur["gemini_model"]

    with get_conn() as conn:
        conn.execute("UPDATE shops SET industry = ? WHERE id = ?", (industry, shop_id))
        conn.execute(
            """
            UPDATE shop_configs
            SET display_shop_name = ?, low_conf_threshold = ?, emoji_mode = ?,
                max_rows = ?, batch_size = ?, topics_json = ?,
                gemini_api_key_enc = ?, gemini_model = ?, updated_at = ?
            WHERE shop_id = ?
            """,
            (
                display_shop_name,
                float(low_conf_threshold),
                emoji_mode,
                int(max_rows),
                int(batch_size),
                json.dumps(presets, ensure_ascii=False),
                enc_key,
                mdl,
                now,
                shop_id,
            ),
        )


def create_analysis_session(
    shop_id: int,
    created_by: int,
    title: str,
    source_type: str,
    source_name: str,
    records: list[dict],
) -> int:
    now = _utc_now()
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO analysis_sessions (shop_id, created_by, title, source_type, source_name, total_rows, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (shop_id, created_by, title, source_type, source_name, len(records), now),
        )
        session_id = cur.lastrowid

        rows_to_insert = []
        for r in records:
            rows_to_insert.append(
                (
                    session_id,
                    shop_id,
                    r["stt"],
                    r["text"],
                    r.get("normalized_text", ""),
                    r.get("star"),
                    r.get("date", ""),
                    r.get("product", ""),
                    r["sentiment"],
                    r.get("raw_sentiment", ""),
                    r["sentiment_display"],
                    float(r.get("sentiment_conf", 0.0)),
                    r["emotion"],
                    r["emotion_display"],
                    float(r.get("emotion_conf", 0.0)),
                    1 if r.get("is_ood") else 0,
                    1 if r.get("truncated") else 0,
                    1 if r.get("is_duplicate") else 0,
                    1 if r.get("low_conf") else 0,
                    r.get("edge_notes", ""),
                    json.dumps(r.get("topics") or ["Chung"], ensure_ascii=False),
                    r.get("star_mismatch", ""),
                    int(r.get("urgency_score", 0)),
                    r.get("priority_level", "Thấp"),
                    r.get("reply", ""),
                    json.dumps(r["gemini_advice"], ensure_ascii=False) if r.get("gemini_advice") else "",
                    1 if r.get("processed") else 0,
                    r.get("assigned_to"),
                    r.get("handled_by"),
                    r.get("handled_at", ""),
                    r.get("internal_note", ""),
                )
            )
        conn.executemany(
            """
            INSERT INTO reviews (
                session_id, shop_id, stt, text, normalized_text, star, date, product,
                sentiment, raw_sentiment, sentiment_display, sentiment_conf,
                emotion, emotion_display, emotion_conf,
                is_ood, truncated, is_duplicate, low_conf, edge_notes,
                topics_json, star_mismatch, urgency_score, priority_level,
                reply, gemini_advice_json, processed, assigned_to, handled_by, handled_at, internal_note
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows_to_insert,
        )
    return session_id


def list_analysis_sessions(shop_id: int) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT a.id, a.shop_id, a.created_by, u.full_name AS created_by_name,
                   a.title, a.source_type, a.source_name, a.total_rows, a.created_at,
                   COALESCE((SELECT SUM(processed) FROM reviews r WHERE r.session_id = a.id), 0) AS processed_count
            FROM analysis_sessions a
            LEFT JOIN users u ON a.created_by = u.id
            WHERE a.shop_id = ?
            ORDER BY a.id DESC
            """,
            (shop_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def get_analysis_session(shop_id: int, session_id: int) -> dict | None:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT a.*, u.full_name AS created_by_name
            FROM analysis_sessions a
            LEFT JOIN users u ON a.created_by = u.id
            WHERE a.id = ? AND a.shop_id = ?
            """,
            (session_id, shop_id),
        ).fetchone()
        return dict(row) if row else None


def rename_analysis_session(shop_id: int, session_id: int, title: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE analysis_sessions SET title = ? WHERE id = ? AND shop_id = ?",
            (title.strip(), session_id, shop_id),
        )
        return cur.rowcount > 0


def delete_analysis_session(shop_id: int, session_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute(
            "DELETE FROM analysis_sessions WHERE id = ? AND shop_id = ?",
            (session_id, shop_id),
        )
        return cur.rowcount > 0


def _row_to_record(r: sqlite3.Row) -> dict:
    d = dict(r)
    return {
        "id": d["id"],
        "session_id": d["session_id"],
        "stt": d["stt"],
        "text": d["text"],
        "normalized_text": d["normalized_text"],
        "star": d["star"],
        "date": d["date"],
        "product": d["product"],
        "sentiment": d["sentiment"],
        "raw_sentiment": d["raw_sentiment"],
        "sentiment_display": d["sentiment_display"],
        "sentiment_conf": float(d["sentiment_conf"]),
        "emotion": d["emotion"],
        "emotion_display": d["emotion_display"],
        "emotion_conf": float(d["emotion_conf"]),
        "is_ood": bool(d["is_ood"]),
        "truncated": bool(d["truncated"]),
        "is_duplicate": bool(d["is_duplicate"]),
        "low_conf": bool(d["low_conf"]),
        "edge_notes": d["edge_notes"],
        "topics": json.loads(d["topics_json"] or '["Chung"]'),
        "star_mismatch": d["star_mismatch"],
        "urgency_score": int(d["urgency_score"]),
        "priority_level": d["priority_level"],
        "reply": d["reply"],
        "gemini_advice": json.loads(d["gemini_advice_json"]) if d["gemini_advice_json"] else None,
        "processed": bool(d["processed"]),
        "assigned_to": d["assigned_to"],
        "assigned_to_name": d.get("assigned_to_name") or "",
        "handled_by": d["handled_by"],
        "handled_by_name": d.get("handled_by_name") or "",
        "handled_at": d["handled_at"] or "",
        "internal_note": d["internal_note"] or "",
    }


def get_session_reviews(shop_id: int, session_id: int, stts: list[int] | None = None) -> list[dict]:
    with get_conn() as conn:
        sql = """
            SELECT r.*,
                   ua.full_name AS assigned_to_name,
                   uh.full_name AS handled_by_name
            FROM reviews r
            LEFT JOIN users ua ON r.assigned_to = ua.id
            LEFT JOIN users uh ON r.handled_by = uh.id
            WHERE r.shop_id = ? AND r.session_id = ?
        """
        params: list = [shop_id, session_id]
        if stts is not None:
            if not stts:
                return []
            placeholders = ",".join("?" for _ in stts)
            sql += f" AND r.stt IN ({placeholders})"
            params.extend(stts)
        sql += " ORDER BY r.stt ASC"
        rows = conn.execute(sql, params).fetchall()
        return [_row_to_record(r) for r in rows]


def get_single_review(shop_id: int, session_id: int, stt: int) -> dict | None:
    res = get_session_reviews(shop_id, session_id, stts=[stt])
    return res[0] if res else None


def update_review_reply(shop_id: int, session_id: int, stt: int, reply: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE reviews SET reply = ? WHERE shop_id = ? AND session_id = ? AND stt = ?",
            (reply, shop_id, session_id, stt),
        )
        return cur.rowcount > 0


def update_review_note_assign(
    shop_id: int,
    session_id: int,
    stt: int,
    internal_note: str | None = None,
    assigned_to: int | None = None,
    clear_assign: bool = False,
) -> bool:
    sets = []
    params: list = []
    if internal_note is not None:
        sets.append("internal_note = ?")
        params.append(internal_note)
    if clear_assign:
        sets.append("assigned_to = NULL")
    elif assigned_to is not None:
        sets.append("assigned_to = ?")
        params.append(assigned_to)
    if not sets:
        return False
    params.extend([shop_id, session_id, stt])
    with get_conn() as conn:
        cur = conn.execute(
            f"UPDATE reviews SET {', '.join(sets)} WHERE shop_id = ? AND session_id = ? AND stt = ?",
            params,
        )
        return cur.rowcount > 0


def update_reviews_processed(
    shop_id: int,
    session_id: int,
    stts: list[int],
    processed: bool,
    handled_by: int,
) -> int:
    if not stts:
        return 0
    now = _utc_now() if processed else ""
    hid = handled_by if processed else None
    placeholders = ",".join("?" for _ in stts)
    with get_conn() as conn:
        cur = conn.execute(
            f"""
            UPDATE reviews
            SET processed = ?, handled_by = ?, handled_at = ?
            WHERE shop_id = ? AND session_id = ? AND stt IN ({placeholders})
            """,
            [1 if processed else 0, hid, now, shop_id, session_id, *stts],
        )
        return cur.rowcount


def update_review_gemini_advice(shop_id: int, session_id: int, stt: int, advice: dict, reply: str):
    with get_conn() as conn:
        conn.execute(
            "UPDATE reviews SET gemini_advice_json = ?, reply = ? WHERE shop_id = ? AND session_id = ? AND stt = ?",
            (json.dumps(advice, ensure_ascii=False), reply, shop_id, session_id, stt),
        )


def update_session_reviews_topics_and_replies(shop_id: int, session_id: int, updates: list[tuple[list, str, int]]):
    """updates: list of (topics_list, reply_str, stt)."""
    if not updates:
        return
    with get_conn() as conn:
        conn.executemany(
            "UPDATE reviews SET topics_json = ?, reply = ? WHERE shop_id = ? AND session_id = ? AND stt = ?",
            [(json.dumps(t, ensure_ascii=False), rep, shop_id, session_id, stt) for t, rep, stt in updates],
        )


def save_gemini_report(
    shop_id: int,
    session_id: int,
    created_by: int,
    model_used: str,
    scope_desc: str,
    report: dict,
) -> int:
    now = _utc_now()
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO gemini_reports (session_id, shop_id, created_by, model_used, scope_desc, report_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (session_id, shop_id, created_by, model_used, scope_desc, json.dumps(report, ensure_ascii=False), now),
        )
        return cur.lastrowid


def list_gemini_reports(shop_id: int, session_id: int) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT g.*, u.full_name AS created_by_name
            FROM gemini_reports g
            LEFT JOIN users u ON g.created_by = u.id
            WHERE g.shop_id = ? AND g.session_id = ?
            ORDER BY g.id DESC
            """,
            (shop_id, session_id),
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            rep = json.loads(d["report_json"])
            out.append({
                "id": d["id"],
                "session_id": d["session_id"],
                "model": d["model_used"],
                "scope_desc": d["scope_desc"],
                "created_by_name": d.get("created_by_name") or "",
                "created_at": d["created_at"],
                **rep,
            })
        return out
