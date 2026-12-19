# -*- coding: utf-8 -*-
"""
gemini_advisor.py — Tích hợp Google Gemini API để phân tích nguyên nhân
và đề xuất giải pháp khắc phục cho từng đánh giá lẫn toàn bộ dữ liệu shop.
"""

import json
import os
import time
from collections import Counter

import httpx

from config import DATA_DIR
from analytics import SENTIMENT_DISPLAY, EMOTION_DISPLAY, extract_top_keywords

GEMINI_CONFIG_PATH = os.path.join(DATA_DIR, "gemini_config.json")
DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
AVAILABLE_GEMINI_MODELS = [
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.1-pro-preview",
    "gemini-4-argon",
    "gemini-4-carbon",
]


def load_gemini_config() -> dict:
    env_key = os.environ.get("GEMINI_API_KEY", "").strip()
    cfg = {"api_key": env_key, "model": DEFAULT_GEMINI_MODEL}
    if os.path.exists(GEMINI_CONFIG_PATH):
        try:
            with open(GEMINI_CONFIG_PATH, "r", encoding="utf-8") as f:
                saved = json.load(f)
            if saved.get("api_key"):
                cfg["api_key"] = str(saved["api_key"]).strip()
            if saved.get("model") in AVAILABLE_GEMINI_MODELS:
                cfg["model"] = saved["model"]
        except Exception:
            pass
    return cfg


def save_gemini_config(api_key: str | None = None, model: str | None = None) -> dict:
    cur = load_gemini_config()
    if api_key is not None:
        cur["api_key"] = api_key.strip()
    if model and model in AVAILABLE_GEMINI_MODELS:
        cur["model"] = model
    os.makedirs(os.path.dirname(GEMINI_CONFIG_PATH), exist_ok=True)
    with open(GEMINI_CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cur, f, ensure_ascii=False, indent=2)
    return cur


def mask_api_key(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 10:
        return "*" * len(key)
    return f"{key[:6]}...{key[-4:]}"


def _call_gemini_json(prompt: str, api_key: str, model_name: str, response_schema: dict) -> dict:
    if not api_key or not api_key.strip():
        raise ValueError(
            "Chưa có Gemini API Key. Vui lòng bấm 'Cấu hình' ở thanh trên để nhập API Key (lấy miễn phí tại Google AI Studio)."
        )

    key = api_key.strip()
    fallback_chain = ["gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-4-argon", "gemini-3.1-pro-preview"]
    active_model = model_name if model_name in AVAILABLE_GEMINI_MODELS else DEFAULT_GEMINI_MODEL
    models_to_try = [active_model] + [m for m in fallback_chain if m != active_model]

    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.4,
            "responseMimeType": "application/json",
            "responseSchema": response_schema,
        },
    }

    resp = None
    last_err = None
    used_model = active_model
    try:
        with httpx.Client(timeout=45.0) as client:
            for m_idx, mdl in enumerate(models_to_try):
                endpoints = (
                    [
                        f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent",
                        f"https://aiplatform.googleapis.com/v1/publishers/google/models/{mdl}:generateContent",
                    ]
                    if key.startswith("AQ.")
                    else [
                        f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent",
                    ]
                )
                for e_idx, url in enumerate(endpoints):
                    resp = client.post(url, params={"key": key}, json=payload)
                    if resp.status_code == 503:
                        time.sleep(0.8)
                        resp = client.post(url, params={"key": key}, json=payload)
                    if resp.status_code < 400:
                        last_err = None
                        used_model = mdl
                        break
                    last_err = resp
                    if e_idx + 1 < len(endpoints) and resp.status_code in (400, 401, 403, 404):
                        continue
                    break
                if resp is not None and resp.status_code < 400:
                    break
                if m_idx + 1 < len(models_to_try) and resp is not None and resp.status_code in (404, 429, 503):
                    continue
                break
    except httpx.ConnectError:
        raise ConnectionError("Không thể kết nối tới Google Gemini API (kiểm tra kết nối Internet).")
    except httpx.TimeoutException:
        raise TimeoutError("Kết nối Gemini API bị quá thời gian chờ (45s). Vui lòng thử lại.")

    if resp is None:
        raise RuntimeError("Không nhận được phản hồi từ Gemini API.")
    if resp.status_code >= 400 and last_err is not None:
        resp = last_err

    if resp.status_code in (400, 401, 403):
        try:
            err_msg = resp.json().get("error", {}).get("message", resp.text)
        except Exception:
            err_msg = resp.text
        raise PermissionError(f"Gemini API Key không hợp lệ hoặc chưa được cấp quyền ({resp.status_code}): {err_msg}")
    if resp.status_code == 429:
        raise RuntimeError("Gemini API đang vượt giới hạn tần suất/quota (429). Vui lòng đợi ít phút rồi thử lại.")
    if resp.status_code == 503:
        raise RuntimeError(
            "Máy chủ Gemini đang quá tải tạm thời (503). Đã thử tự động chuyển sang model dự phòng nhưng đều đang bận — vui lòng bấm thử lại sau 15–30 giây."
        )
    if resp.status_code >= 400:
        raise RuntimeError(f"Lỗi Gemini API ({resp.status_code}): {resp.text[:300]}")

    data = resp.json()
    try:
        raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
        parsed = json.loads(raw_text)
        if isinstance(parsed, dict):
            parsed["_used_model"] = used_model
        return parsed
    except Exception as exc:
        raise ValueError(f"Không thể đọc phản hồi JSON từ Gemini: {exc}")


def advise_single_review(
    rec: dict,
    api_key: str,
    model_name: str = DEFAULT_GEMINI_MODEL,
    shop_name: str = "Shop",
    tone: str = "Thân thiện",
    customer_name: str = "bạn",
) -> dict:
    """Phân tích nguyên nhân và đề xuất hướng xử lý + câu trả lời riêng cho 1 đánh giá."""
    schema = {
        "type": "OBJECT",
        "properties": {
            "root_cause": {"type": "STRING"},
            "internal_actions": {"type": "ARRAY", "items": {"type": "STRING"}},
            "suggested_reply": {"type": "STRING"},
        },
        "required": ["root_cause", "internal_actions", "suggested_reply"],
    }

    star_txt = f"{rec['star']} sao" if rec.get("star") is not None else "Không có số sao"
    mismatch_txt = rec.get("star_mismatch") or "Không có"
    topics_txt = ", ".join(rec.get("topics") or ["Chung"])

    prompt = f"""Bạn là chuyên gia CSKH và quản trị vận hành cửa hàng trực tuyến '{shop_name}'.
Hãy phân tích phản hồi khách hàng sau đây và đưa ra giải pháp cụ thể bằng tiếng Việt:

- Nội dung khách hàng viết: "{rec.get('text', '')}"
- Số sao: {star_txt} (Lệch sao: {mismatch_txt})
- Sắc thái AI dự đoán: {SENTIMENT_DISPLAY.get(rec.get('sentiment', ''), rec.get('sentiment', ''))} ({round(rec.get('sentiment_conf', 0)*100)}%)
- Cảm xúc AI dự đoán: {EMOTION_DISPLAY.get(rec.get('emotion', ''), rec.get('emotion', ''))}
- Chủ đề liên quan: {topics_txt}
- Mức ưu tiên: {rec.get('priority_level', '')}
- Ghi chú đặc biệt: {rec.get('edge_notes') or 'Không'}
- Tên khách hàng để xưng hô: {customer_name or 'bạn'}
- Giọng điệu câu trả lời: {tone}

Yêu cầu:
1. root_cause: Xác định ngắn gọn nguyên nhân cốt lõi hoặc mục đích thật của bình luận (ví dụ: hỏng sản phẩm, giao chậm, hỏi tư vấn trước khi mua, mỉa mai 5 sao nhưng chê, hoặc câu ngoài phạm vi).
2. internal_actions: 2–3 bước hành động nội bộ thực tế để shop xử lý dứt điểm ca này.
3. suggested_reply: Câu trả lời hoàn chỉnh, tự nhiên, lịch sự đúng giọng điệu '{tone}', khớp chính xác nội dung khách viết (nếu là câu hỏi tư vấn thì trả lời hướng dẫn hỏi lại mẫu/size, không cảm ơn đánh giá nhầm; nếu là khiếu nại thì nhận lỗi đúng trọng tâm vấn đề)."""

    return _call_gemini_json(prompt, api_key, model_name, schema)


def build_issues_digest(records: list, industry: str) -> dict:
    """Tổng hợp các vấn đề & nguyên nhân định lượng từ tập đánh giá để gửi cho Gemini."""
    total = len(records)
    sent_counts = Counter(SENTIMENT_DISPLAY.get(r.get("sentiment", ""), r.get("sentiment", "")) for r in records)
    emo_counts = Counter(EMOTION_DISPLAY.get(r.get("emotion", ""), r.get("emotion", "")) for r in records)

    neg_records = [r for r in records if r.get("sentiment") in ("tiêu cực", "rất tiêu cực")]
    neg_topics = Counter(t for r in neg_records for t in (r.get("topics") or ["Chung"]))

    stars = [r["star"] for r in records if r.get("star") is not None]
    avg_star = round(sum(stars) / len(stars), 2) if stars else None
    mismatch_high = [r for r in records if (r.get("star_mismatch") or "").startswith("Lệch cao")]

    neg_kw = extract_top_keywords(records, "negative", top_n=10)

    prod_neg = Counter(
        str(r.get("product", "")).strip()
        for r in neg_records
        if str(r.get("product", "")).strip()
    )

    urgent_sorted = sorted(
        [r for r in records if r.get("sentiment") not in ("không đủ nội dung", "chỉ có số sao", "ngoài phạm vi")],
        key=lambda x: (-x.get("urgency_score", 0), x.get("stt", 0)),
    )
    sample_quotes = [
        {
            "stt": r.get("stt"),
            "text": str(r.get("text", ""))[:220],
            "sentiment": r.get("sentiment_display") or r.get("sentiment"),
            "emotion": r.get("emotion_display") or r.get("emotion"),
            "topics": r.get("topics", []),
            "star": r.get("star"),
            "star_mismatch": r.get("star_mismatch", ""),
        }
        for r in urgent_sorted[:10]
    ]

    return {
        "industry": industry,
        "total_reviews": total,
        "negative_count": len(neg_records),
        "negative_pct": round(len(neg_records) / total * 100, 1) if total else 0.0,
        "urgent_or_high_count": sum(1 for r in records if r.get("priority_level") in ("Khẩn cấp", "Cao")),
        "avg_star": avg_star,
        "star_mismatch_high_count": len(mismatch_high),
        "sentiment_distribution": dict(sent_counts),
        "emotion_distribution": dict(emo_counts),
        "top_complained_topics": neg_topics.most_common(6),
        "top_negative_keywords": neg_kw,
        "top_negative_products": prod_neg.most_common(5),
        "sample_priority_reviews": sample_quotes,
    }


def advise_shop_solutions(
    records: list,
    api_key: str,
    model_name: str = DEFAULT_GEMINI_MODEL,
    industry: str = "Thương mại điện tử / Bán lẻ",
    shop_name: str = "Shop",
) -> dict:
    """Phân tích tổng hợp nguyên nhân từ tập đánh giá và đề xuất kế hoạch giải pháp bằng Gemini API."""
    if not records:
        raise ValueError("Chưa có dữ liệu phân tích để tổng hợp giải pháp.")

    digest = build_issues_digest(records, industry)
    schema = {
        "type": "OBJECT",
        "properties": {
            "executive_summary": {"type": "STRING"},
            "issue_solutions": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "issue": {"type": "STRING"},
                        "severity": {"type": "STRING"},
                        "evidence": {"type": "STRING"},
                        "root_cause": {"type": "STRING"},
                        "solutions": {"type": "ARRAY", "items": {"type": "STRING"}},
                        "expected_impact": {"type": "STRING"},
                    },
                    "required": ["issue", "severity", "evidence", "root_cause", "solutions", "expected_impact"],
                },
            },
            "cskh_checklist": {"type": "ARRAY", "items": {"type": "STRING"}},
        },
        "required": ["executive_summary", "issue_solutions", "cskh_checklist"],
    }

    prompt = f"""Bạn là cố vấn vận hành và tối ưu trải nghiệm khách hàng cho '{shop_name}' thuộc ngành '{industry}'.
Dưới đây là bản tổng hợp nguyên nhân & phản hồi thực tế do hệ thống PhoBERT Multi-Task phân tích được từ dữ liệu của shop:

{json.dumps(digest, ensure_ascii=False, indent=2)}

Dựa sát vào các con số, chủ đề bị phàn nàn, từ khóa tiêu cực, sản phẩm lỗi (nếu có), ca lệch sao và các trích dẫn ưu tiên ở trên, hãy đề xuất bộ giải pháp thực tế bằng tiếng Việt:
1. executive_summary: Tóm tắt bức tranh vấn đề trọng tâm nhất của shop (2–3 câu rõ số liệu).
2. issue_solutions: Danh sách 3–5 nhóm vấn đề nổi cộm nhất (sắp theo mức độ ưu tiên giảm dần: Khẩn cấp / Cao / Trung bình). Mỗi mục ghi rõ: dẫn chứng số liệu/từ khóa (evidence), nguyên nhân gốc (root_cause), 2–3 giải pháp khắc phục cụ thể gắn với quy trình shop (solutions), và tác động kỳ vọng (expected_impact).
3. cskh_checklist: 3–5 việc ưu tiên đội CSKH & chủ shop cần làm ngay trong 24h tới và ngắn hạn."""

    result = _call_gemini_json(prompt, api_key, model_name, schema)
    result["digest_stats"] = {
        "total_reviews": digest["total_reviews"],
        "negative_count": digest["negative_count"],
        "negative_pct": digest["negative_pct"],
        "urgent_or_high_count": digest["urgent_or_high_count"],
    }
    return result
