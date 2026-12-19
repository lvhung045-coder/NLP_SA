# -*- coding: utf-8 -*-
"""
normalize.py — Chuẩn hóa văn bản tiếng Việt trước khi đưa vào mô hình PhoBERT.

- Mở rộng từ viết tắt / teencode phổ biến trong bình luận thương mại điện tử.
- Rút gọn ký tự lặp ("đẹppppp" -> "đẹp"), chuẩn hóa dấu câu và khoảng trắng.
- Xử lý emoji (giữ nguyên hoặc chuyển thành nhãn chữ tiếng Việt để PhoBERT hiểu).
- Giữ nguyên văn bản gốc để hiển thị; chỉ dùng văn bản đã chuẩn hóa cho suy luận.
"""

import re
import unicodedata

# Từ điển viết tắt / teencode phổ biến (khớp theo ranh giới từ)
ABBREV_MAP = {
    "ko": "không",
    "k": "không",
    "kh": "không",
    "khg": "không",
    "khong": "không",
    "hok": "không",
    "hem": "không",
    "dc": "được",
    "đc": "được",
    "sp": "sản phẩm",
    "nv": "nhân viên",
    "cskh": "chăm sóc khách hàng",
    "đh": "đơn hàng",
    "sl": "số lượng",
    "tg": "thời gian",
    "sd": "sử dụng",
    "bt": "bình thường",
    "bth": "bình thường",
    "bthg": "bình thường",
    "tl": "trả lời",
    "rep": "trả lời",
    "ib": "nhắn tin",
    "vs": "với",
    "cx": "cũng",
    "r": "rồi",
    "z": "vậy",
    "lun": "luôn",
    "nhìu": "nhiều",
    "wa": "quá",
    "wá": "quá",
    "ok": "tốt",
    "oke": "tốt",
    "okie": "tốt",
    "okay": "tốt",
    "okela": "tốt",
    "tks": "cảm ơn",
    "thks": "cảm ơn",
    "thank": "cảm ơn",
    "thanks": "cảm ơn",
    "t": "tôi",
    "m": "mình",
    "mk": "mình",
    "mik": "mình",
    "mn": "mọi người",
    "qc": "quảng cáo",
    "hđ": "hoạt động",
    "ntn": "như thế nào",
    "bn": "bao nhiêu",
    "trc": "trước",
    "bh": "bảo hành",
    "dt": "điện thoại",
    "đt": "điện thoại",
    "tn": "tai nghe",
    "nx": "nhận xét",
    "đg": "đóng gói",
    "ship": "giao hàng",
    "shipper": "người giao hàng",
}

# Biên dịch regex 1 lần để chạy nhanh trên hàng nghìn dòng
# Tránh biến đổi "100k", "50k" thành "100không" bằng (?<!\d)
_ABBREV_PATTERNS = [
    (
        re.compile(rf"(?<!\w)(?<!\d){re.escape(abbr)}(?!\w)", re.IGNORECASE | re.UNICODE),
        full,
    )
    for abbr, full in sorted(ABBREV_MAP.items(), key=lambda kv: -len(kv[0]))
]

# Bảng ánh xạ emoji phổ biến sang từ khóa cảm xúc tiếng Việt
EMOJI_LABEL_MAP = {
    "😊": " vui vẻ hài lòng ",
    "😄": " vui vẻ hài lòng ",
    "😁": " vui vẻ hài lòng ",
    "😃": " vui vẻ hài lòng ",
    "😆": " vui vẻ ",
    "🥰": " rất thích ",
    "😍": " rất thích ",
    "🤩": " rất ấn tượng ",
    "😘": " rất thích ",
    "🥳": " vui mừng ",
    "❤️": " rất thích ",
    "❤": " rất thích ",
    "💖": " rất thích ",
    "💕": " rất thích ",
    "👍": " rất tốt ",
    "👏": " tuyệt vời ",
    "💯": " xuất sắc ",
    "✨": " tuyệt vời ",
    "🌟": " tốt ",
    "⭐": " sao ",
    "🔥": " rất tuyệt ",
    "🎉": " vui mừng ",
    "👌": " ổn ",
    "😢": " buồn bã ",
    "😭": " rất buồn ",
    "😔": " buồn bã thất vọng ",
    "😞": " thất vọng ",
    "😟": " lo lắng ",
    "🙁": " không hài lòng ",
    "☹️": " không hài lòng ",
    "☹": " không hài lòng ",
    "💔": " thất vọng ",
    "😿": " buồn bã ",
    "😡": " tức giận ",
    "🤬": " rất tức giận ",
    "😠": " tức giận ",
    "👎": " rất tệ ",
    "💢": " bực mình ",
    "😤": " bực bội ",
    "😨": " sợ hãi ",
    "😱": " hoảng hốt sợ hãi ",
    "😰": " lo sợ ",
    "😥": " lo lắng ",
    "😓": " lo lắng ",
    "😲": " ngạc nhiên ",
    "😮": " ngạc nhiên ",
    "🤯": " rất bất ngờ ",
    "😳": " bất ngờ ",
}

_EMOJI_KEYS = sorted(EMOJI_LABEL_MAP.keys(), key=len, reverse=True)
_EMOJI_RE = re.compile("|".join(re.escape(e) for e in _EMOJI_KEYS))

# Khớp ký tự unicode ngoài nhóm chữ cái/số/dấu câu chuẩn (emoji khác / ký hiệu thừa)
_OTHER_SYMBOL_RE = re.compile(r"[\U00010000-\U0010ffff\u2600-\u27bf\ufe0f]+", flags=re.UNICODE)
_REPEAT_CHAR_RE = re.compile(r"([^\W\d_])\1{2,}", flags=re.UNICODE)
_REPEAT_PUNCT_RE = re.compile(r"([!?.,])\1+")
_WHITESPACE_RE = re.compile(r"\s+")


def _replace_emojis(text: str, emoji_mode: str) -> str:
    if emoji_mode == "keep":
        return text
    if emoji_mode == "strip":
        text = _EMOJI_RE.sub(" ", text)
        return _OTHER_SYMBOL_RE.sub(" ", text)

    # Mặc định: emoji_mode == "label" -> chuyển emoji sang nhãn chữ tiếng Việt
    def _repl(match):
        return EMOJI_LABEL_MAP.get(match.group(0), " ")

    text = _EMOJI_RE.sub(_repl, text)
    # Xóa emoji lạ không nằm trong từ điển để tránh <unk>
    text = _OTHER_SYMBOL_RE.sub(" ", text)
    return text


def has_meaningful_content(text: str, emoji_mode: str = "label") -> bool:
    """Kiểm tra văn bản có đủ nội dung có nghĩa hay chỉ toàn khoảng trắng / ký tự đặc biệt."""
    if not text or not isinstance(text, str):
        return False
    stripped = text.strip()
    if not stripped:
        return False

    # Nếu chứa emoji cảm xúc đã biết thì vẫn có ý nghĩa khi đổi sang nhãn
    if emoji_mode == "label" and _EMOJI_RE.search(stripped):
        return True

    # Kiểm tra có ít nhất 2 ký tự chữ cái (hoặc chữ + số hợp lệ)
    alpha_chars = [ch for ch in stripped if ch.isalpha()]
    if len(alpha_chars) >= 2:
        return True

    # Trường hợp từ đơn hợp lệ như "ổn", "tệ", "5*"... nếu chỉ 1 ký tự chữ thì chưa đủ
    return False


def normalize_text(text: str, emoji_mode: str = "label", expand_abbrev: bool = True) -> str:
    """
    Chuẩn hóa một câu tiếng Việt để đưa vào mô hình PhoBERT.

    Parameters
    ----------
    text : str
        Văn bản gốc (hàm không làm thay đổi chuỗi gốc phía caller).
    emoji_mode : {'label', 'keep', 'strip'}
        Cách xử lý emoji.
    expand_abbrev : bool
        Có mở rộng từ viết tắt / teencode hay không.
    """
    if not isinstance(text, str):
        return ""

    # Chuẩn hóa Unicode NFC để đồng bộ dấu tiếng Việt
    norm = unicodedata.normalize("NFC", text).strip()
    if not norm:
        return ""

    # Xử lý emoji trước khi tách từ
    norm = _replace_emojis(norm, emoji_mode=emoji_mode)

    # Rút gọn ký tự lặp ("đẹppppp" -> "đẹp", "quáaaaa" -> "quá") và dấu câu lặp
    norm = _REPEAT_CHAR_RE.sub(r"\1", norm)
    norm = _REPEAT_PUNCT_RE.sub(r"\1", norm)

    # Mở rộng từ viết tắt phổ biến
    if expand_abbrev:
        for pattern, replacement in _ABBREV_PATTERNS:
            norm = pattern.sub(replacement, norm)

    # Chuẩn hóa khoảng trắng
    norm = _WHITESPACE_RE.sub(" ", norm).strip()
    return norm


def prepare_for_model(text: str, emoji_mode: str = "label", expand_abbrev: bool = True):
    """
    Trả về tuple (normalized_text, is_valid, reason).
    - is_valid = False khi dòng trống hoặc không đủ nội dung có nghĩa.
    """
    if text is None:
        return "", False, "Không đủ nội dung"

    raw = str(text)
    if not has_meaningful_content(raw, emoji_mode=emoji_mode):
        return "", False, "Không đủ nội dung"

    norm = normalize_text(raw, emoji_mode=emoji_mode, expand_abbrev=expand_abbrev)
    if not norm or len([c for c in norm if c.isalpha()]) < 2:
        return "", False, "Không đủ nội dung"

    return norm, True, ""


# Từ khóa dấu hiệu đánh giá / cảm xúc / trải nghiệm sản phẩm-dịch vụ
_REVIEW_OPINION_CUES = {
    "tốt", "xấu", "đẹp", "tệ", "dở", "ổn", "ngon", "kém", "xuất sắc", "tuyệt",
    "hài lòng", "thất vọng", "hụt hẫng", "ưng", "thích", "ghét", "yêu", "mê", "chê",
    "bực", "tức", "giận", "buồn", "sợ", "lo", "hoảng", "ngạc nhiên", "bất ngờ", "sốc",
    "hỏng", "lỗi", "nứt", "vỡ", "móp", "xước", "rách", "nóng", "cháy", "nổ", "khét",
    "nhanh", "chậm", "trễ", "đắt", "rẻ", "xịn", "rởm", "đểu", "lừa", "nhái", "giả",
    "đáng tiền", "phí tiền", "bình thường", "tạm", "chấp nhận", "khuyên", "ủng hộ",
    "quay lại", "hoàn tiền", "đổi trả", "bảo hành", "chất lượng", "giao hàng", "đóng gói",
    "sản phẩm", "dịch vụ", "shop", "khách", "nhân viên", "phục vụ", "mô tả", "giá",
    "mua", "đặt hàng", "nhận hàng", "sử dụng", "dùng", "trải nghiệm", "cảm ơn", "xin lỗi",
    "hối hận", "hoàn hảo", "ấn tượng", "nhiệt tình", "thân thiện", "chuyên nghiệp",
    "độ bền", "pin", "màn hình", "âm thanh", "tai nghe", "chuột", "bàn phím", "sạc",
    "món", "quán", "nhà hàng", "khách sạn", "bệnh viện", "phòng khám", "ứng dụng",
}
_REVIEW_CUE_RE = re.compile(
    r"(?<!\w)(?:" + "|".join(re.escape(w) for w in sorted(_REVIEW_OPINION_CUES, key=len, reverse=True)) + r")(?!\w)",
    re.IGNORECASE | re.UNICODE,
)


def is_likely_non_review(raw_text: str, norm_text: str, topics: list | None = None) -> bool:
    """
    Nhận diện câu trần thuật sinh hoạt ngoài phạm vi đánh giá (Out-of-Domain),
    ví dụ: 'hôm nay tôi đi chợ vào buổi sáng'.
    Chỉ gắn cờ khi câu có >= 4 từ, không khớp chủ đề cụ thể nào và không chứa từ khóa đánh giá/cảm xúc.
    """
    if not norm_text:
        return False
    # Nếu đã khớp chủ đề cụ thể (khác 'Chung') thì thuộc miền đánh giá
    if topics and any(t != "Chung" for t in topics):
        return False
    # Nếu có emoji cảm xúc đã biết trong bản gốc thì có tính biểu cảm
    if raw_text and _EMOJI_RE.search(raw_text):
        return False
    words = norm_text.split()
    if len(words) < 4:
        return False
    combined = f"{raw_text or ''} {norm_text}"
    if _REVIEW_CUE_RE.search(combined):
        return False
    return True
