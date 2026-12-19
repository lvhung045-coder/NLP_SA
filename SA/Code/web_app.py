# -*- coding: utf-8 -*-
"""
web_app.py — Backend FastAPI cho PhoBERT Analytics (Multi-Tenant & Lưu trữ SQLite).
Hỗ trợ đa cửa hàng (cô lập theo shop_id), 2 vai trò thật (Chủ shop / Nhân viên CSKH),
lưu lịch sử phiên phân tích và hàng đợi suy luận PhoBERT dùng chung an toàn.
"""

import io
import os
import queue
import shutil
import sys
import tempfile
import threading
import time
import uuid
import webbrowser
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)
sys.path.insert(0, os.path.join(BASE_DIR, "DOTA"))

from DOTA.analytics import (
    EMOTION_DISPLAY,
    SENTIMENT_DISPLAY,
    column_has_text,
    compute_manual_eval,
    compute_star_agreement,
    compute_urgency,
    detect_star_mismatch,
    export_csv_bom,
    export_xlsx_multisheet,
    extract_top_keywords,
    generate_reply,
    get_excel_sheets,
    is_star_only_row,
    parse_star,
    read_tabular_file,
    suggest_columns,
)
from DOTA.auth import (
    SESSION_COOKIE_NAME,
    extract_token_from_request,
    get_current_user,
    hash_password,
    issue_session_token,
    require_owner,
    revoke_session_token,
    verify_password,
)
from DOTA.config import EMOTION_MAP, SENTIMENT_MAP
from DOTA.database import (
    create_analysis_session,
    create_shop_with_owner,
    create_user,
    delete_analysis_session,
    get_analysis_session,
    get_session_reviews,
    get_shop_by_invite,
    get_shop_config,
    get_single_review,
    get_user_by_id,
    get_user_by_username,
    init_db,
    list_analysis_sessions,
    list_gemini_reports,
    list_shop_users,
    rename_analysis_session,
    rotate_shop_invite,
    save_gemini_report,
    save_shop_config,
    update_review_gemini_advice,
    update_review_note_assign,
    update_review_reply,
    update_reviews_processed,
    update_session_reviews_topics_and_replies,
    update_user_password,
    update_user_status,
)
from DOTA.gemini_advisor import (
    AVAILABLE_GEMINI_MODELS,
    advise_shop_solutions,
    advise_single_review,
    mask_api_key,
)
from DOTA.normalize import is_likely_non_review
from DOTA.predict_bert import BertPredictor
from DOTA.topics import DEFAULT_INDUSTRY_PRESETS, TopicClassifier

WEB_UI_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web_ui")
UPLOAD_TMP_DIR = tempfile.mkdtemp(prefix="phobert_sa_uploads_")


class AppState:
    def __init__(self):
        self.lock = threading.Lock()
        self.predictor = None
        self.model_ready = False
        self.model_error = None
        self.uploaded_files = {}  # file_token -> {"path", "filename", "sheets", "shop_id", "user_id"}
        self.jobs = {}            # job_id -> dict
        self.inference_queue = queue.Queue()
        self._queue_started = False


STATE = AppState()
init_db()


def _load_model_bg():
    try:
        pred = BertPredictor()
        with STATE.lock:
            STATE.predictor = pred
            STATE.model_ready = True
            STATE.model_error = None
    except Exception as exc:
        import traceback
        traceback.print_exc()
        with STATE.lock:
            STATE.model_error = str(exc)


def _inference_queue_worker():
    """Hàng đợi xử lý tuần tự các job suy luận PhoBERT cho nhiều cửa hàng."""
    while True:
        task = STATE.inference_queue.get()
        if task is None:
            STATE.inference_queue.task_done()
            break
        try:
            _run_analysis_worker(*task)
        finally:
            STATE.inference_queue.task_done()


def ensure_queue_worker():
    with STATE.lock:
        if not STATE._queue_started:
            STATE._queue_started = True
            threading.Thread(target=_inference_queue_worker, daemon=True).start()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    ensure_queue_worker()
    threading.Thread(target=_load_model_bg, daemon=True).start()
    yield
    shutil.rmtree(UPLOAD_TMP_DIR, ignore_errors=True)


app = FastAPI(title="PhoBERT Analytics Multi-Tenant", lifespan=lifespan)
os.makedirs(WEB_UI_DIR, exist_ok=True)
app.mount("/static", StaticFiles(directory=WEB_UI_DIR), name="static")


@app.middleware("http")
async def _no_cache_ui(request: Request, call_next):
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return response


# ─────────────────────────────────────────────────────────────────────────────
# REQUEST MODELS
# ─────────────────────────────────────────────────────────────────────────────
class RegisterShopReq(BaseModel):
    shop_name: str
    industry: str = "Thương mại điện tử / Bán lẻ"
    username: str
    full_name: str = ""
    password: str


class RegisterStaffReq(BaseModel):
    invite_code: str
    username: str
    full_name: str = ""
    password: str


class LoginReq(BaseModel):
    username: str
    password: str


class ChangePasswordReq(BaseModel):
    old_password: str
    new_password: str


class CreateStaffReq(BaseModel):
    username: str
    full_name: str = ""
    password: str


class StaffStatusReq(BaseModel):
    is_active: bool


class RenameSessionReq(BaseModel):
    title: str


class AnalyzeTextReq(BaseModel):
    texts: list[str]
    tone: str = "Thân thiện"
    customer_name: str = "bạn"
    title: str | None = None


class AnalyzeFileReq(BaseModel):
    file_token: str
    sheet_name: str | None = None
    text_col: str
    star_col: str | None = None
    date_col: str | None = None
    product_col: str | None = None
    skip_empty: bool = True
    tone: str = "Thân thiện"
    customer_name: str = "bạn"
    title: str | None = None


class PreviewSheetReq(BaseModel):
    file_token: str
    sheet_name: str | None = None


class ConfigUpdateReq(BaseModel):
    shop_name: str
    low_conf_threshold: float
    emoji_mode: str
    max_rows: int
    batch_size: int
    industry: str
    topics_dict: dict[str, list[str]] | None = None
    gemini_api_key: str | None = None
    gemini_model: str | None = None
    clear_gemini_key: bool = False
    session_id: int | None = None


class GeminiSingleReq(BaseModel):
    session_id: int
    stt: int
    tone: str = "Thân thiện"
    customer_name: str = "bạn"


class GeminiShopReq(BaseModel):
    session_id: int
    stts: list[int] | None = None


class ReplyRegenReq(BaseModel):
    session_id: int
    stt: int
    tone: str = "Thân thiện"
    shop_name: str | None = None
    customer_name: str = "bạn"
    edited_reply: str | None = None


class NoteAssignReq(BaseModel):
    session_id: int
    stt: int
    internal_note: str | None = None
    assigned_to: int | None = None
    clear_assign: bool = False


class MarkProcessedReq(BaseModel):
    session_id: int
    stts: list[int]
    processed: bool = True


class AnalyticsSubsetReq(BaseModel):
    session_id: int
    stts: list[int]


class ExportReq(BaseModel):
    session_id: int
    stts: list[int] | None = None
    scope: str = "filtered"


# ─────────────────────────────────────────────────────────────────────────────
# WORKER PHÂN TÍCH NỀN (CHẠY TUẦN TỰ QUA HÀNG ĐỢI)
# ─────────────────────────────────────────────────────────────────────────────
def _run_analysis_worker(
    job_id: str,
    shop_id: int,
    user_id: int,
    rows_meta: list,
    tone: str,
    customer_name: str,
    title: str,
    source_type: str,
    source_name: str,
):
    job = STATE.jobs[job_id]
    stop_event = job["stop_event"]
    t0 = time.time()

    try:
        job["status"] = "running"
        with STATE.lock:
            predictor = STATE.predictor
        if not predictor:
            raise RuntimeError("Mô hình PhoBERT chưa sẵn sàng.")

        cfg = get_shop_config(shop_id)
        threshold = cfg["low_conf_threshold"]
        emoji_mode = cfg["emoji_mode"]
        bs = cfg["batch_size"]
        shop_name = cfg["shop_name"]
        classifier = TopicClassifier(industry=cfg["industry"], presets=cfg["presets"])

        star_only_map = {}
        model_indices = []
        model_texts = []

        for idx, meta in enumerate(rows_meta):
            if is_star_only_row(meta["text"], meta["star"], emoji_mode=emoji_mode):
                star_only_map[idx] = True
            else:
                model_indices.append(idx)
                model_texts.append(meta["text"])

        total_all = len(rows_meta)
        model_results = []
        if model_texts:
            def _cb(done_m, _tot_m):
                done_est = min(done_m + len(star_only_map), total_all)
                elapsed = time.time() - t0
                eta = ((elapsed / done_est) * (total_all - done_est)) if done_est > 0 else 0.0
                job["done"] = done_est
                job["elapsed"] = elapsed
                job["eta"] = eta

            model_results = predictor.predict_batch(
                model_texts,
                batch_size=bs,
                progress_callback=_cb,
                stop_event=stop_event,
                low_conf_threshold=threshold,
                emoji_mode=emoji_mode,
            )

        model_res_by_orig = {model_indices[j]: model_results[j] for j in range(len(model_results))}
        max_orig_idx = (
            model_indices[len(model_results) - 1]
            if (stop_event.is_set() and model_results)
            else (len(rows_meta) - 1 if not stop_event.is_set() else -1)
        )

        final_records = []
        for idx, meta in enumerate(rows_meta):
            if stop_event.is_set() and idx > max_orig_idx and idx not in star_only_map:
                break

            if idx in star_only_map:
                rec = {
                    "stt": idx + 1,
                    "text": meta["text"] or f"[{meta['star']:g} sao]",
                    "normalized_text": "",
                    "star": meta["star"],
                    "date": meta["date"],
                    "product": meta["product"],
                    "sentiment": "chỉ có số sao",
                    "raw_sentiment": "chỉ có số sao",
                    "sentiment_display": SENTIMENT_DISPLAY["chỉ có số sao"],
                    "sentiment_conf": 1.0,
                    "emotion": "chỉ có số sao",
                    "raw_emotion": "chỉ có số sao",
                    "emotion_display": EMOTION_DISPLAY["chỉ có số sao"],
                    "emotion_conf": 1.0,
                    "topics": ["Chung"],
                    "star_mismatch": "",
                    "edge_notes": "Chỉ có số sao",
                    "is_ood": False,
                    "truncated": False,
                    "is_duplicate": False,
                    "low_conf": False,
                    "processed": False,
                }
            else:
                mr = model_res_by_orig.get(idx)
                if mr is None:
                    continue
                topics = (
                    classifier.classify(mr["text"], mr["normalized_text"])
                    if mr["status"] == "OK"
                    else ["Chung"]
                )
                is_ood = (
                    mr["status"] == "OK"
                    and meta["star"] is None
                    and is_likely_non_review(mr["text"], mr["normalized_text"], topics)
                )
                sent_val = "ngoài phạm vi" if is_ood else mr["sentiment"]
                emo_val = "ngoài phạm vi" if is_ood else mr["emotion"]
                mismatch = "" if is_ood else detect_star_mismatch(meta["star"], mr["raw_sentiment"])
                notes = []
                if mr["status"] != "OK":
                    notes.append(mr["status"])
                if is_ood:
                    notes.append("Ngoài phạm vi đánh giá (câu trần thuật)")
                if mr["truncated"]:
                    notes.append("Đã cắt bớt (>128 token)")
                if mr["is_duplicate"]:
                    notes.append("Trùng lặp")
                if mr["low_conf"]:
                    notes.append("Tin cậy thấp")

                rec = {
                    "stt": idx + 1,
                    "text": mr["text"],
                    "normalized_text": mr["normalized_text"],
                    "star": meta["star"],
                    "date": meta["date"],
                    "product": meta["product"],
                    "sentiment": sent_val,
                    "raw_sentiment": mr["raw_sentiment"],
                    "sentiment_display": SENTIMENT_DISPLAY.get(sent_val, sent_val),
                    "sentiment_conf": mr["sentiment_conf"],
                    "emotion": emo_val,
                    "raw_emotion": mr["raw_emotion"],
                    "emotion_display": EMOTION_DISPLAY.get(emo_val, emo_val),
                    "emotion_conf": mr["emotion_conf"],
                    "topics": topics,
                    "star_mismatch": mismatch,
                    "edge_notes": "; ".join(notes),
                    "is_ood": is_ood,
                    "truncated": mr["truncated"],
                    "is_duplicate": mr["is_duplicate"],
                    "low_conf": mr["low_conf"],
                    "processed": False,
                }

            u_score, u_level = compute_urgency(
                rec["sentiment"], rec["raw_sentiment"], rec["emotion"],
                rec["sentiment_conf"], rec["star_mismatch"], rec["star"],
            )
            rec["urgency_score"] = u_score
            rec["priority_level"] = u_level
            rec["reply"] = generate_reply(
                rec["sentiment"], rec["emotion"], rec["topics"],
                tone=tone, shop_name=shop_name, customer_name=customer_name,
            )
            final_records.append(rec)

        session_id = create_analysis_session(
            shop_id=shop_id,
            created_by=user_id,
            title=title,
            source_type=source_type,
            source_name=source_name,
            records=final_records,
        )
        saved_records = get_session_reviews(shop_id, session_id)

        job["session_id"] = session_id
        job["records"] = saved_records
        job["done"] = len(saved_records)
        job["elapsed"] = time.time() - t0
        job["eta"] = 0.0
        job["status"] = "cancelled" if stop_event.is_set() else "done"
    except Exception as exc:
        job["error"] = str(exc)
        job["status"] = "error"


def _set_auth_cookie(response: Response, token: str):
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        max_age=7 * 24 * 3600,
    )


def _enqueue_job(shop_id: int, user_id: int, rows_meta: list, tone: str, customer_name: str, title: str, source_type: str, source_name: str) -> str:
    ensure_queue_worker()
    job_id = uuid.uuid4().hex
    STATE.jobs[job_id] = {
        "shop_id": shop_id,
        "user_id": user_id,
        "status": "queued",
        "done": 0,
        "total": len(rows_meta),
        "elapsed": 0.0,
        "eta": 0.0,
        "stop_event": threading.Event(),
        "session_id": None,
        "records": None,
        "error": None,
    }
    STATE.inference_queue.put((job_id, shop_id, user_id, rows_meta, tone, customer_name, title, source_type, source_name))
    return job_id


# ─────────────────────────────────────────────────────────────────────────────
# ENDPOINTS — ROOT & HEALTH
# ─────────────────────────────────────────────────────────────────────────────
@app.get("/", response_class=HTMLResponse)
def index():
    html_path = os.path.join(WEB_UI_DIR, "index.html")
    if not os.path.exists(html_path):
        return HTMLResponse("<h3>Chưa tìm thấy web_ui/index.html</h3>", status_code=404)
    with open(html_path, "r", encoding="utf-8") as f:
        return HTMLResponse(f.read())


@app.get("/api/health")
def health():
    with STATE.lock:
        device = str(STATE.predictor.device) if STATE.predictor else None
        return {
            "model_ready": STATE.model_ready,
            "model_error": STATE.model_error,
            "device": device,
            "queue_size": STATE.inference_queue.qsize(),
        }


@app.get("/api/industries")
def list_default_industries():
    return {"industries": list(DEFAULT_INDUSTRY_PRESETS.keys())}


# ─────────────────────────────────────────────────────────────────────────────
# ENDPOINTS — AUTH & QUẢN LÝ NHÂN SỰ CỬA HÀNG
# ─────────────────────────────────────────────────────────────────────────────
@app.post("/api/auth/register_shop")
def register_shop(req: RegisterShopReq, response: Response):
    if not req.shop_name.strip():
        raise HTTPException(status_code=400, detail="Vui lòng nhập tên cửa hàng.")
    if len(req.username.strip()) < 3:
        raise HTTPException(status_code=400, detail="Tên đăng nhập cần ít nhất 3 ký tự.")
    if len(req.password) < 6:
        raise HTTPException(status_code=400, detail="Mật khẩu cần ít nhất 6 ký tự.")
    if get_user_by_username(req.username):
        raise HTTPException(status_code=409, detail="Tên đăng nhập đã tồn tại.")

    created = create_shop_with_owner(
        shop_name=req.shop_name,
        industry=req.industry,
        username=req.username,
        full_name=req.full_name,
        password_hash=hash_password(req.password),
    )
    tok = issue_session_token(created["user_id"], created["shop_id"])
    _set_auth_cookie(response, tok)
    user_info = get_user_by_id(created["user_id"])
    return {
        "ok": True,
        "token": tok,
        "user": {
            "user_id": user_info["id"],
            "shop_id": user_info["shop_id"],
            "username": user_info["username"],
            "full_name": user_info["full_name"],
            "role": user_info["role"],
            "shop_name": user_info["shop_name"],
            "shop_industry": user_info["shop_industry"],
            "invite_code": user_info["invite_code"],
        },
    }


@app.post("/api/auth/register_staff")
def register_staff(req: RegisterStaffReq, response: Response):
    shop = get_shop_by_invite(req.invite_code)
    if not shop:
        raise HTTPException(status_code=404, detail="Mã mời cửa hàng không đúng.")
    if len(req.username.strip()) < 3:
        raise HTTPException(status_code=400, detail="Tên đăng nhập cần ít nhất 3 ký tự.")
    if len(req.password) < 6:
        raise HTTPException(status_code=400, detail="Mật khẩu cần ít nhất 6 ký tự.")
    if get_user_by_username(req.username):
        raise HTTPException(status_code=409, detail="Tên đăng nhập đã tồn tại.")

    u = create_user(
        shop_id=shop["id"],
        username=req.username,
        full_name=req.full_name,
        password_hash=hash_password(req.password),
        role="staff",
    )
    tok = issue_session_token(u["id"], shop["id"])
    _set_auth_cookie(response, tok)
    return {
        "ok": True,
        "token": tok,
        "user": {
            "user_id": u["id"],
            "shop_id": shop["id"],
            "username": u["username"],
            "full_name": u["full_name"],
            "role": "staff",
            "shop_name": shop["name"],
            "shop_industry": shop["industry"],
            "invite_code": "",
        },
    }


@app.post("/api/auth/login")
def login(req: LoginReq, response: Response):
    u = get_user_by_username(req.username)
    if not u or not verify_password(req.password, u["password_hash"]):
        raise HTTPException(status_code=401, detail="Sai tên đăng nhập hoặc mật khẩu.")
    if not u["is_active"]:
        raise HTTPException(status_code=403, detail="Tài khoản đã bị khóa bởi Chủ shop.")

    tok = issue_session_token(u["id"], u["shop_id"])
    _set_auth_cookie(response, tok)
    return {
        "ok": True,
        "token": tok,
        "user": {
            "user_id": u["id"],
            "shop_id": u["shop_id"],
            "username": u["username"],
            "full_name": u["full_name"],
            "role": u["role"],
            "shop_name": u["shop_name"],
            "shop_industry": u["shop_industry"],
            "invite_code": u["invite_code"] if u["role"] == "owner" else "",
        },
    }


@app.post("/api/auth/logout")
def logout(request: Request, response: Response):
    raw_tok = extract_token_from_request(request)
    revoke_session_token(raw_tok)
    response.delete_cookie(SESSION_COOKIE_NAME)
    return {"ok": True}


@app.get("/api/auth/me")
def get_me(user: dict = Depends(get_current_user)):
    return {"ok": True, "user": user}


@app.post("/api/auth/change_password")
def change_password(req: ChangePasswordReq, user: dict = Depends(get_current_user)):
    u = get_user_by_id(user["user_id"])
    if not u or not verify_password(req.old_password, u["password_hash"]):
        raise HTTPException(status_code=400, detail="Mật khẩu hiện tại không đúng.")
    if len(req.new_password) < 6:
        raise HTTPException(status_code=400, detail="Mật khẩu mới cần ít nhất 6 ký tự.")
    update_user_password(user["user_id"], hash_password(req.new_password))
    return {"ok": True}


@app.get("/api/staff")
def api_list_staff(user: dict = Depends(get_current_user)):
    users = list_shop_users(user["shop_id"])
    return {
        "staff": users,
        "invite_code": user["invite_code"] if user["role"] == "owner" else "",
    }


@app.post("/api/staff")
def api_create_staff(req: CreateStaffReq, owner: dict = Depends(require_owner)):
    if len(req.username.strip()) < 3:
        raise HTTPException(status_code=400, detail="Tên đăng nhập cần ít nhất 3 ký tự.")
    if len(req.password) < 6:
        raise HTTPException(status_code=400, detail="Mật khẩu cần ít nhất 6 ký tự.")
    if get_user_by_username(req.username):
        raise HTTPException(status_code=409, detail="Tên đăng nhập đã tồn tại.")
    u = create_user(
        shop_id=owner["shop_id"],
        username=req.username,
        full_name=req.full_name,
        password_hash=hash_password(req.password),
        role="staff",
    )
    return {"ok": True, "user": u}


@app.patch("/api/staff/{user_id}")
def api_toggle_staff_status(user_id: int, req: StaffStatusReq, owner: dict = Depends(require_owner)):
    ok = update_user_status(owner["shop_id"], user_id, req.is_active)
    if not ok:
        raise HTTPException(status_code=404, detail="Không tìm thấy nhân viên CSKH phù hợp.")
    return {"ok": True}


@app.post("/api/shop/rotate_invite")
def api_rotate_invite(owner: dict = Depends(require_owner)):
    new_code = rotate_shop_invite(owner["shop_id"])
    return {"ok": True, "invite_code": new_code}


# ─────────────────────────────────────────────────────────────────────────────
# ENDPOINTS — CẤU HÌNH THEO TỪNG CỬA HÀNG
# ─────────────────────────────────────────────────────────────────────────────
@app.get("/api/config")
def get_config(user: dict = Depends(get_current_user)):
    cfg = get_shop_config(user["shop_id"])
    ind = cfg["industry"]
    presets = cfg["presets"]
    return {
        "role": user["role"],
        "shop_name": cfg["shop_name"],
        "low_conf_threshold": cfg["low_conf_threshold"],
        "emoji_mode": cfg["emoji_mode"],
        "max_rows": cfg["max_rows"],
        "batch_size": cfg["batch_size"],
        "industry": ind,
        "industries": list(presets.keys()),
        "topics_dict": presets.get(ind, {}),
        "gemini_has_key": bool(cfg["gemini_api_key"]),
        "gemini_key_masked": mask_api_key(cfg["gemini_api_key"]),
        "gemini_model": cfg["gemini_model"],
        "gemini_models": AVAILABLE_GEMINI_MODELS,
    }


@app.post("/api/config")
def update_config(req: ConfigUpdateReq, owner: dict = Depends(require_owner)):
    if not (0.0 <= req.low_conf_threshold <= 0.85):
        raise HTTPException(status_code=400, detail="Ngưỡng tin cậy phải nằm trong [0.0, 0.85].")
    if req.emoji_mode not in ("label", "keep", "strip"):
        raise HTTPException(status_code=400, detail="Chế độ emoji không hợp lệ.")

    cfg = get_shop_config(owner["shop_id"])
    presets = cfg["presets"]
    if req.topics_dict is not None:
        presets[req.industry] = req.topics_dict
    elif req.industry not in presets and req.industry in DEFAULT_INDUSTRY_PRESETS:
        presets[req.industry] = DEFAULT_INDUSTRY_PRESETS[req.industry]

    new_k = req.gemini_api_key.strip() if (req.gemini_api_key and req.gemini_api_key.strip()) else None
    save_shop_config(
        shop_id=owner["shop_id"],
        display_shop_name=req.shop_name.strip() or cfg["shop_name"],
        industry=req.industry,
        low_conf_threshold=float(req.low_conf_threshold),
        emoji_mode=req.emoji_mode,
        max_rows=max(10, min(50000, int(req.max_rows))),
        batch_size=max(1, min(128, int(req.batch_size))),
        presets=presets,
        gemini_api_key=new_k,
        gemini_model=req.gemini_model,
        clear_gemini_key=req.clear_gemini_key,
    )

    updated_records = []
    if req.session_id:
        sess = get_analysis_session(owner["shop_id"], req.session_id)
        if sess:
            classifier = TopicClassifier(industry=req.industry, presets=presets)
            recs = get_session_reviews(owner["shop_id"], req.session_id)
            updates = []
            shop_disp = req.shop_name.strip() or cfg["shop_name"]
            for r in recs:
                if r["sentiment"] not in ("không đủ nội dung", "chỉ có số sao"):
                    new_topics = classifier.classify(r["text"], r["normalized_text"])
                    new_reply = generate_reply(
                        r["sentiment"], r["emotion"], new_topics,
                        tone="Thân thiện", shop_name=shop_disp, customer_name="bạn",
                    )
                    updates.append((new_topics, new_reply, r["stt"]))
            update_session_reviews_topics_and_replies(owner["shop_id"], req.session_id, updates)
            updated_records = get_session_reviews(owner["shop_id"], req.session_id)

    return {"ok": True, "records": updated_records, "topics_dict": presets.get(req.industry, {})}


# ─────────────────────────────────────────────────────────────────────────────
# ENDPOINTS — PHÂN TÍCH VĂN BẢN & TỆP (THEO HÀNG ĐỢI)
# ─────────────────────────────────────────────────────────────────────────────
@app.post("/api/analyze/text")
def analyze_text(req: AnalyzeTextReq, user: dict = Depends(get_current_user)):
    with STATE.lock:
        if not STATE.model_ready:
            raise HTTPException(status_code=503, detail="Mô hình PhoBERT đang được tải, vui lòng đợi vài giây.")
    if not req.texts:
        raise HTTPException(status_code=400, detail="Vui lòng nhập ít nhất 1 đánh giá.")

    rows_meta = [{"text": t, "star": None, "date": "", "product": ""} for t in req.texts]
    title = (req.title or "").strip() or f"Phân tích văn bản ({len(rows_meta)} dòng)"
    job_id = _enqueue_job(
        shop_id=user["shop_id"],
        user_id=user["user_id"],
        rows_meta=rows_meta,
        tone=req.tone,
        customer_name=req.customer_name,
        title=title,
        source_type="direct",
        source_name="",
    )
    return {"job_id": job_id, "total": len(rows_meta)}


@app.post("/api/file/inspect")
def inspect_uploaded_file(file: UploadFile = File(...), user: dict = Depends(get_current_user)):
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in (".csv", ".txt", ".xlsx", ".xlsm"):
        raise HTTPException(status_code=400, detail="Chỉ hỗ trợ tệp .csv, .txt hoặc .xlsx.")

    cfg = get_shop_config(user["shop_id"])
    token = uuid.uuid4().hex
    dest = os.path.join(UPLOAD_TMP_DIR, f"{token}{ext}")
    with open(dest, "wb") as f:
        shutil.copyfileobj(file.file, f)

    try:
        sheets = get_excel_sheets(dest) if ext in (".xlsx", ".xlsm") else []
        active_sheet = sheets[0] if sheets else None
        df = read_tabular_file(dest, sheet_name=active_sheet, max_rows=cfg["max_rows"])
    except Exception as exc:
        os.remove(dest)
        raise HTTPException(status_code=400, detail=str(exc))

    STATE.uploaded_files[token] = {
        "path": dest,
        "filename": file.filename,
        "sheets": sheets,
        "shop_id": user["shop_id"],
        "user_id": user["user_id"],
    }
    sug = suggest_columns(df)
    return {
        "file_token": token,
        "filename": file.filename,
        "sheets": sheets,
        "sheet": active_sheet,
        "columns": list(df.columns),
        "suggested": sug,
        "preview_rows": df.head(5).to_dict(orient="records"),
        "total_rows": len(df),
        "max_rows": cfg["max_rows"],
    }


@app.post("/api/file/preview_sheet")
def preview_sheet(req: PreviewSheetReq, user: dict = Depends(get_current_user)):
    info = STATE.uploaded_files.get(req.file_token)
    if not info or info["shop_id"] != user["shop_id"]:
        raise HTTPException(status_code=404, detail="Phiên tệp không tồn tại hoặc không thuộc cửa hàng bạn.")
    cfg = get_shop_config(user["shop_id"])
    try:
        df = read_tabular_file(info["path"], sheet_name=req.sheet_name, max_rows=cfg["max_rows"])
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {
        "columns": list(df.columns),
        "suggested": suggest_columns(df),
        "preview_rows": df.head(5).to_dict(orient="records"),
        "total_rows": len(df),
    }


@app.post("/api/analyze/file")
def analyze_file(req: AnalyzeFileReq, user: dict = Depends(get_current_user)):
    with STATE.lock:
        if not STATE.model_ready:
            raise HTTPException(status_code=503, detail="Mô hình PhoBERT đang được tải.")
    info = STATE.uploaded_files.get(req.file_token)
    if not info or info["shop_id"] != user["shop_id"]:
        raise HTTPException(status_code=404, detail="Không tìm thấy tệp thuộc cửa hàng bạn.")

    cfg = get_shop_config(user["shop_id"])
    try:
        df = read_tabular_file(info["path"], sheet_name=req.sheet_name, max_rows=cfg["max_rows"])
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if req.text_col not in df.columns:
        raise HTTPException(status_code=400, detail=f"Không tìm thấy cột '{req.text_col}'.")
    has_star = bool(req.star_col and req.star_col in df.columns)
    if not column_has_text(df[req.text_col]) and not has_star:
        raise HTTPException(
            status_code=400,
            detail=f"Cột '{req.text_col}' không chứa dữ liệu chữ hợp lệ. Vui lòng chọn lại cột nội dung.",
        )

    rows_meta = []
    for _, row in df.iterrows():
        txt = str(row[req.text_col])
        star = parse_star(row[req.star_col]) if has_star else None
        date_s = str(row[req.date_col]).strip() if (req.date_col and req.date_col in df.columns) else ""
        prod_s = str(row[req.product_col]).strip() if (req.product_col and req.product_col in df.columns) else ""
        if req.skip_empty and not txt.strip() and star is None:
            continue
        rows_meta.append({"text": txt, "star": star, "date": date_s, "product": prod_s})

    if not rows_meta:
        raise HTTPException(status_code=400, detail="Không có dòng đánh giá hợp lệ sau khi bỏ dòng trống.")

    title = (req.title or "").strip() or f"{info['filename']} ({len(rows_meta)} dòng)"
    job_id = _enqueue_job(
        shop_id=user["shop_id"],
        user_id=user["user_id"],
        rows_meta=rows_meta,
        tone=req.tone,
        customer_name=req.customer_name,
        title=title,
        source_type="file",
        source_name=info["filename"] or "",
    )
    return {"job_id": job_id, "total": len(rows_meta)}


@app.get("/api/job/{job_id}")
def get_job(job_id: str, user: dict = Depends(get_current_user)):
    job = STATE.jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Không tìm thấy tiến trình.")
    if job["shop_id"] != user["shop_id"]:
        raise HTTPException(status_code=403, detail="Bạn không có quyền truy cập tiến trình của cửa hàng khác.")
    payload = {
        "status": job["status"],
        "done": job["done"],
        "total": job["total"],
        "elapsed": round(job["elapsed"], 2),
        "eta": round(job["eta"], 1),
        "error": job["error"],
        "session_id": job["session_id"],
    }
    if job["status"] in ("done", "cancelled"):
        payload["records"] = job["records"]
    return payload


@app.post("/api/job/{job_id}/cancel")
def cancel_job(job_id: str, user: dict = Depends(get_current_user)):
    job = STATE.jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Không tìm thấy tiến trình.")
    if job["shop_id"] != user["shop_id"]:
        raise HTTPException(status_code=403, detail="Không có quyền hủy tiến trình của cửa hàng khác.")
    job["stop_event"].set()
    return {"ok": True}


# ─────────────────────────────────────────────────────────────────────────────
# ENDPOINTS — LỊCH SỬ PHIÊN PHÂN TÍCH & NGHIỆP VỤ CSKH
# ─────────────────────────────────────────────────────────────────────────────
@app.get("/api/sessions")
def api_list_sessions(user: dict = Depends(get_current_user)):
    return {"sessions": list_analysis_sessions(user["shop_id"])}


@app.get("/api/sessions/{session_id}")
def api_get_session(session_id: int, user: dict = Depends(get_current_user)):
    sess = get_analysis_session(user["shop_id"], session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên phân tích thuộc cửa hàng của bạn.")
    return {
        "session": sess,
        "records": get_session_reviews(user["shop_id"], session_id),
        "gemini_reports": list_gemini_reports(user["shop_id"], session_id),
    }


@app.patch("/api/sessions/{session_id}")
def api_rename_session(session_id: int, req: RenameSessionReq, owner: dict = Depends(require_owner)):
    if not req.title.strip():
        raise HTTPException(status_code=400, detail="Tên phiên không được trống.")
    if not rename_analysis_session(owner["shop_id"], session_id, req.title):
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên phân tích.")
    return {"ok": True}


@app.delete("/api/sessions/{session_id}")
def api_delete_session(session_id: int, owner: dict = Depends(require_owner)):
    if not delete_analysis_session(owner["shop_id"], session_id):
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên phân tích.")
    return {"ok": True}


@app.post("/api/records/reply")
def update_or_regen_reply(req: ReplyRegenReq, user: dict = Depends(get_current_user)):
    rec = get_single_review(user["shop_id"], req.session_id, req.stt)
    if not rec:
        raise HTTPException(status_code=404, detail="Không tìm thấy bản ghi.")
    if req.edited_reply is not None:
        new_reply = req.edited_reply
    else:
        cfg = get_shop_config(user["shop_id"])
        new_reply = generate_reply(
            rec["sentiment"],
            rec["emotion"],
            rec["topics"],
            tone=req.tone,
            shop_name=req.shop_name or cfg["shop_name"],
            customer_name=req.customer_name,
        )
    update_review_reply(user["shop_id"], req.session_id, req.stt, new_reply)
    return {"ok": True, "reply": new_reply}


@app.post("/api/records/note")
def api_update_note_assign(req: NoteAssignReq, user: dict = Depends(get_current_user)):
    rec = get_single_review(user["shop_id"], req.session_id, req.stt)
    if not rec:
        raise HTTPException(status_code=404, detail="Không tìm thấy bản ghi.")
    if req.assigned_to is not None and user["role"] != "owner" and req.assigned_to != user["user_id"]:
        raise HTTPException(status_code=403, detail="Nhân viên CSKH chỉ có thể nhận ca cho chính mình.")
    if req.assigned_to is not None:
        target_u = get_user_by_id(req.assigned_to)
        if not target_u or target_u["shop_id"] != user["shop_id"]:
            raise HTTPException(status_code=404, detail="Nhân viên được phân công không thuộc cửa hàng này.")

    update_review_note_assign(
        shop_id=user["shop_id"],
        session_id=req.session_id,
        stt=req.stt,
        internal_note=req.internal_note,
        assigned_to=req.assigned_to,
        clear_assign=req.clear_assign,
    )
    updated = get_single_review(user["shop_id"], req.session_id, req.stt)
    return {"ok": True, "record": updated}


@app.post("/api/records/mark_processed")
def mark_processed(req: MarkProcessedReq, user: dict = Depends(get_current_user)):
    sess = get_analysis_session(user["shop_id"], req.session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên phân tích.")
    count = update_reviews_processed(
        shop_id=user["shop_id"],
        session_id=req.session_id,
        stts=req.stts,
        processed=req.processed,
        handled_by=user["user_id"],
    )
    return {
        "ok": True,
        "updated": count,
        "handled_by_name": user["full_name"] if req.processed else "",
    }


@app.post("/api/analytics/compute")
def compute_subset_analytics(req: AnalyticsSubsetReq, user: dict = Depends(get_current_user)):
    sess = get_analysis_session(user["shop_id"], req.session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên phân tích.")
    subset = get_session_reviews(user["shop_id"], req.session_id, stts=req.stts)
    return {
        "neg_keywords": extract_top_keywords(subset, "negative", top_n=8),
        "pos_keywords": extract_top_keywords(subset, "positive", top_n=8),
        "star_agreement": _serialize_star_agreement(compute_star_agreement(subset)),
    }


def _serialize_star_agreement(agr: dict) -> dict:
    matrix_rows = []
    sent_cols = ["rất tiêu cực", "tiêu cực", "trung tính", "tích cực", "rất tích cực"]
    for s in range(1, 6):
        matrix_rows.append({
            "star": s,
            "counts": {c: agr["matrix"].get((s, c), 0) for c in sent_cols},
        })
    return {
        "total_with_star": agr["total_with_star"],
        "matched": agr["matched"],
        "mismatched_high": agr["mismatched_high"],
        "mismatched_mild": agr["mismatched_mild"],
        "agreement_pct": round(agr["agreement_pct"], 2),
        "matrix_rows": matrix_rows,
        "sent_cols": sent_cols,
    }


def _select_export_records(shop_id: int, req: ExportReq) -> list:
    all_recs = get_session_reviews(shop_id, req.session_id)
    if req.scope == "all":
        return all_recs
    if req.scope == "unprocessed":
        return [r for r in all_recs if not r["processed"]]
    stt_set = set(req.stts or [])
    return [r for r in all_recs if r["stt"] in stt_set]


@app.post("/api/export/csv")
def api_export_csv(req: ExportReq, user: dict = Depends(get_current_user)):
    sess = get_analysis_session(user["shop_id"], req.session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên phân tích.")
    target = _select_export_records(user["shop_id"], req)
    if not target:
        raise HTTPException(status_code=400, detail="Không có dữ liệu phù hợp để xuất.")
    tmp_path = os.path.join(UPLOAD_TMP_DIR, f"export_{uuid.uuid4().hex}.csv")
    try:
        export_csv_bom(target, tmp_path)
        with open(tmp_path, "rb") as f:
            data = f.read()
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
    return StreamingResponse(
        io.BytesIO(data),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="bao_cao_phan_tich.csv"'},
    )


@app.post("/api/export/xlsx")
def api_export_xlsx(req: ExportReq, user: dict = Depends(get_current_user)):
    sess = get_analysis_session(user["shop_id"], req.session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên phân tích.")
    target = _select_export_records(user["shop_id"], req)
    if not target:
        raise HTTPException(status_code=400, detail="Không có dữ liệu phù hợp để xuất.")
    tmp_path = os.path.join(UPLOAD_TMP_DIR, f"export_{uuid.uuid4().hex}.xlsx")
    try:
        export_xlsx_multisheet(target, tmp_path)
        with open(tmp_path, "rb") as f:
            data = f.read()
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
    return StreamingResponse(
        io.BytesIO(data),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="bao_cao_phan_tich.xlsx"'},
    )


@app.post("/api/verify/manual")
def verify_manual_file(
    file: UploadFile = File(...),
    text_col: str = Form(""),
    sent_col: str = Form(""),
    emo_col: str = Form(""),
    user: dict = Depends(get_current_user),
):
    with STATE.lock:
        if not STATE.model_ready:
            raise HTTPException(status_code=503, detail="Mô hình PhoBERT chưa sẵn sàng.")
        predictor = STATE.predictor

    cfg = get_shop_config(user["shop_id"])
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in (".csv", ".xlsx", ".xlsm"):
        raise HTTPException(status_code=400, detail="Tệp kiểm chứng cần ở định dạng .csv hoặc .xlsx.")

    tmp_path = os.path.join(UPLOAD_TMP_DIR, f"eval_{uuid.uuid4().hex}{ext}")
    with open(tmp_path, "wb") as f:
        shutil.copyfileobj(file.file, f)

    try:
        sheet = get_excel_sheets(tmp_path)[0] if ext in (".xlsx", ".xlsm") else None
        df = read_tabular_file(tmp_path, sheet_name=sheet, max_rows=2000)
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)

    cols = list(df.columns)
    if not text_col or text_col not in cols:
        text_col = suggest_columns(df)["text_col"]
    if not sent_col:
        sent_col = next((c for c in cols if any(k in c.lower() for k in ("sentiment", "sắc thái", "sac thai"))), "")
    if not emo_col:
        emo_col = next((c for c in cols if any(k in c.lower() for k in ("emotion", "cảm xúc", "cam xuc"))), "")

    if not sent_col and not emo_col:
        return JSONResponse({"needs_mapping": True, "columns": cols, "suggested_text": text_col})

    texts = [str(v) for v in df[text_col].tolist()]
    preds = predictor.predict_batch(
        texts, batch_size=cfg["batch_size"], low_conf_threshold=0.0, emoji_mode=cfg["emoji_mode"]
    )

    out = {"needs_mapping": False, "total_rows": len(preds), "sentiment": None, "emotion": None}
    if sent_col and sent_col in cols:
        true_s = [str(v).strip().lower() for v in df[sent_col].tolist()]
        idx_s = [i for i, r in enumerate(preds) if r["status"] == "OK" and true_s[i] in SENTIMENT_MAP]
        if idx_s:
            res_s = compute_manual_eval(
                [true_s[i] for i in idx_s],
                [preds[i]["raw_sentiment"] for i in idx_s],
                list(SENTIMENT_MAP.keys()),
            )
            out["sentiment"] = {
                "count": len(idx_s),
                "accuracy": round(res_s["accuracy"] * 100, 2),
                "labels": [SENTIMENT_DISPLAY[l] for l in res_s["labels"]],
                "matrix": res_s["confusion_matrix"].tolist(),
                "report": res_s["report"],
            }
    if emo_col and emo_col in cols:
        true_e = [str(v).strip().lower() for v in df[emo_col].tolist()]
        idx_e = [i for i, r in enumerate(preds) if r["status"] == "OK" and true_e[i] in EMOTION_MAP]
        if idx_e:
            res_e = compute_manual_eval(
                [true_e[i] for i in idx_e],
                [preds[i]["raw_emotion"] for i in idx_e],
                list(EMOTION_MAP.keys()),
            )
            out["emotion"] = {
                "count": len(idx_e),
                "accuracy": round(res_e["accuracy"] * 100, 2),
                "labels": [EMOTION_DISPLAY[l] for l in res_e["labels"]],
                "matrix": res_e["confusion_matrix"].tolist(),
                "report": res_e["report"],
            }
    return out


# ─────────────────────────────────────────────────────────────────────────────
# ENDPOINTS — GEMINI AI (THEO TỪNG CỬA HÀNG & LƯU LỊCH SỬ BÁO CÁO)
# ─────────────────────────────────────────────────────────────────────────────
@app.post("/api/gemini/advise_single")
def api_gemini_advise_single(req: GeminiSingleReq, user: dict = Depends(get_current_user)):
    rec = get_single_review(user["shop_id"], req.session_id, req.stt)
    if not rec:
        raise HTTPException(status_code=404, detail="Không tìm thấy đánh giá đã chọn.")

    cfg = get_shop_config(user["shop_id"])
    try:
        res = advise_single_review(
            rec,
            api_key=cfg["gemini_api_key"],
            model_name=cfg["gemini_model"],
            shop_name=cfg["shop_name"],
            tone=req.tone,
            customer_name=req.customer_name,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))

    used_model = res.pop("_used_model", cfg["gemini_model"])
    advice_obj = {**res, "model": used_model}
    update_review_gemini_advice(
        shop_id=user["shop_id"],
        session_id=req.session_id,
        stt=req.stt,
        advice=advice_obj,
        reply=res["suggested_reply"],
    )

    return {
        "ok": True,
        "model": used_model,
        "root_cause": res["root_cause"],
        "internal_actions": res["internal_actions"],
        "suggested_reply": res["suggested_reply"],
    }


@app.post("/api/gemini/advise_shop")
def api_gemini_advise_shop(req: GeminiShopReq, owner: dict = Depends(require_owner)):
    sess = get_analysis_session(owner["shop_id"], req.session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên phân tích.")
    subset = get_session_reviews(owner["shop_id"], req.session_id, stts=req.stts)
    if not subset:
        raise HTTPException(status_code=400, detail="Chưa có dữ liệu phân tích để đề xuất giải pháp.")

    cfg = get_shop_config(owner["shop_id"])
    try:
        res = advise_shop_solutions(
            subset,
            api_key=cfg["gemini_api_key"],
            model_name=cfg["gemini_model"],
            industry=cfg["industry"],
            shop_name=cfg["shop_name"],
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))

    used_model = res.pop("_used_model", cfg["gemini_model"])
    scope_desc = f"{len(subset)} đánh giá"
    report_id = save_gemini_report(
        shop_id=owner["shop_id"],
        session_id=req.session_id,
        created_by=owner["user_id"],
        model_used=used_model,
        scope_desc=scope_desc,
        report=res,
    )
    return {"ok": True, "id": report_id, "model": used_model, **res}


@app.get("/api/gemini/reports/{session_id}")
def api_list_gemini_reports(session_id: int, user: dict = Depends(get_current_user)):
    sess = get_analysis_session(user["shop_id"], session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên phân tích.")
    return {"reports": list_gemini_reports(user["shop_id"], session_id)}


if __name__ == "__main__":
    import uvicorn

    url = "http://127.0.0.1:8000"
    threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="warning")
