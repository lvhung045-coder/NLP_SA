# -*- coding: utf-8 -*-
"""
analytics.py — Các tiện ích nghiệp vụ cho Công cụ Phân tích Phản hồi Khách hàng:
- Đọc file (.txt, .csv, .xlsx) và tự động gợi ý ánh xạ cột.
- Phát hiện "Lệch sao" (mâu thuẫn giữa số sao và sắc thái).
- Tính điểm khẩn cấp và mức ưu tiên xử lý.
- Sinh câu gợi ý trả lời khách hàng theo (sắc thái × cảm xúc × chủ đề, giọng điệu, biến shop/khách).
- Thống kê từ khóa phổ biến, đối chiếu số sao ↔ sắc thái, tính độ chính xác kiểm chứng.
- Xuất báo cáo CSV (UTF-8 BOM) và Excel (.xlsx nhiều sheet).
"""

import csv
import os
import re
from collections import Counter

import pandas as pd
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix

from normalize import has_meaningful_content

# Stopwords tiếng Việt cơ bản phục vụ trích xuất từ khóa nổi bật
VI_STOPWORDS = {
    "và", "là", "của", "có", "không", "rất", "quá", "lắm", "được", "thì",
    "mà", "nhưng", "tuy", "nhiên", "vì", "nên", "cho", "với", "từ", "trong",
    "trên", "dưới", "này", "kia", "đó", "đây", "vậy", "như", "thế", "nào",
    "tôi", "mình", "bạn", "shop", "khách", "hàng", "sản", "phẩm", "mua", "dùng",
    "về", "ra", "vào", "lại", "cũng", "đã", "đang", "sẽ", "vẫn", "còn",
    "hơn", "nhất", "chỉ", "hơi", "chút", "một", "hai", "cái", "chiếc", "khi",
    "lúc", "sau", "trước", "nhiều", "ít", "thấy", "cảm", "giác", "bị", "do",
    "ở", "tại", "đến", "đi", "làm", "sao", "gì", "ai", "nếu", "hay", "hoặc",
    "chứ", "ạ", "nhé", "nha", "luôn", "thật", "sự", "rồi", "mới", "tạm",
}

SENTIMENT_DISPLAY = {
    "rất tiêu cực": "Rất tiêu cực",
    "tiêu cực": "Tiêu cực",
    "trung tính": "Trung tính",
    "trung tính / không rõ": "Trung tính / Không rõ",
    "ngoài phạm vi": "Trung tính (Ngoài phạm vi)",
    "tích cực": "Tích cực",
    "rất tích cực": "Rất tích cực",
    "chỉ có số sao": "Chỉ có số sao",
    "không đủ nội dung": "Không đủ nội dung",
}

EMOTION_DISPLAY = {
    "hạnh phúc": "Hạnh phúc",
    "buồn bã": "Buồn bã",
    "sợ hãi": "Sợ hãi",
    "tức giận": "Tức giận",
    "ngạc nhiên": "Ngạc nhiên",
    "không rõ": "Không rõ",
    "ngoài phạm vi": "Không rõ",
    "chỉ có số sao": "Chỉ có số sao",
    "không đủ nội dung": "Không đủ nội dung",
}


# ─────────────────────────────────────────────────────────────────────────────
# 1. ĐỌC FILE & ÁNH XẠ CỘT
# ─────────────────────────────────────────────────────────────────────────────
def get_excel_sheets(filepath: str) -> list:
    with pd.ExcelFile(filepath, engine="openpyxl") as xls:
        return list(xls.sheet_names)


def read_tabular_file(filepath: str, sheet_name=None, max_rows: int = 5000) -> pd.DataFrame:
    """
    Đọc dữ liệu từ .txt, .csv hoặc .xlsx.
    - .txt: mỗi dòng là 1 đánh giá -> DataFrame cột 'Nội dung'.
    - .csv: thử utf-8-sig, utf-8, cp1258, tự nhận dấu phân cách.
    - .xlsx: đọc sheet được chọn qua openpyxl.
    """
    if not os.path.exists(filepath):
        raise FileNotFoundError(f"Không tìm thấy tệp: {filepath}")

    ext = os.path.splitext(filepath)[1].lower()
    if ext == ".txt":
        content = None
        for enc in ("utf-8-sig", "utf-8", "cp1258", "latin1"):
            try:
                with open(filepath, "r", encoding=enc) as f:
                    content = f.read().splitlines()
                break
            except UnicodeDecodeError:
                continue
        if content is None:
            raise ValueError("Không thể giải mã tệp .txt (lỗi encoding).")
        lines = [line for line in content if line.strip()]
        if max_rows and len(lines) > max_rows:
            lines = lines[:max_rows]
        return pd.DataFrame({"Nội dung": lines})

    if ext == ".csv":
        df = None
        last_err = None
        for enc in ("utf-8-sig", "utf-8", "cp1258", "latin1"):
            try:
                df = pd.read_csv(
                    filepath,
                    encoding=enc,
                    sep=None,
                    engine="python",
                    dtype=str,
                    keep_default_na=False,
                )
                break
            except Exception as exc:
                last_err = exc
                continue
        if df is None:
            raise ValueError(f"Không thể đọc tệp CSV: {last_err}")
    elif ext in (".xlsx", ".xlsm"):
        try:
            target_sheet = sheet_name if sheet_name is not None else 0
            df = pd.read_excel(
                filepath,
                sheet_name=target_sheet,
                engine="openpyxl",
                dtype=str,
                keep_default_na=False,
            )
        except Exception as exc:
            raise ValueError(f"Không thể đọc tệp Excel: {exc}")
    else:
        raise ValueError(f"Định dạng '{ext}' chưa được hỗ trợ. Vui lòng chọn .csv, .txt hoặc .xlsx.")

    if df.empty or len(df.columns) == 0:
        raise ValueError("Tệp không có dữ liệu hoặc thiếu cột.")

    # Chuẩn hóa tên cột thành chuỗi
    df.columns = [str(c).strip() if str(c).strip() else f"Cột_{idx+1}" for idx, c in enumerate(df.columns)]
    if max_rows and len(df) > max_rows:
        df = df.iloc[:max_rows].copy()
    return df


def column_has_text(series: pd.Series) -> bool:
    """Kiểm tra cột có ít nhất một giá trị chứa chữ cái thực sự."""
    for val in series.head(200):
        s = str(val).strip()
        if any(ch.isalpha() for ch in s):
            return True
    return False


def suggest_columns(df: pd.DataFrame) -> dict:
    """Tự động gợi ý ánh xạ cột (nội dung dài nhất, sao, ngày, sản phẩm)."""
    cols = list(df.columns)
    text_col = None
    best_avg_len = -1.0

    for col in cols:
        sample = [str(v).strip() for v in df[col].head(200) if str(v).strip()]
        if not sample:
            continue
        alpha_ratio = sum(1 for s in sample if any(ch.isalpha() for ch in s)) / len(sample)
        avg_len = sum(len(s) for s in sample) / len(sample)
        if alpha_ratio >= 0.2 and avg_len > best_avg_len:
            best_avg_len = avg_len
            text_col = col

    if text_col is None and cols:
        text_col = cols[0]

    def _find_by_keywords(keywords, exclude=()):
        for col in cols:
            if col in exclude:
                continue
            low = col.lower()
            if any(k in low for k in keywords):
                return col
        return None

    star_col = _find_by_keywords(
        ("sao", "star", "rating", "rate", "điểm", "diem", "score"), exclude=(text_col,)
    )
    date_col = _find_by_keywords(
        ("ngày", "ngay", "date", "time", "thời gian", "thoi gian", "created"), exclude=(text_col, star_col)
    )
    product_col = _find_by_keywords(
        ("sản phẩm", "san pham", "product", "item", "mã đơn", "ma don", "order", "sku", "tên sp"),
        exclude=(text_col, star_col, date_col),
    )

    return {
        "text_col": text_col,
        "star_col": star_col or "(Không có)",
        "date_col": date_col or "(Không có)",
        "product_col": product_col or "(Không có)",
    }


def parse_star(val) -> float | None:
    if val is None:
        return None
    s = str(val).strip()
    if not s:
        return None
    m = re.search(r"(\d+(?:[.,]\d+)?)", s)
    if not m:
        return None
    try:
        num = float(m.group(1).replace(",", "."))
        if 0.5 <= num <= 5.0:
            return num
    except ValueError:
        return None
    return None


def is_star_only_row(raw_text: str, star_val: float | None, emoji_mode: str = "label") -> bool:
    """Đánh giá chỉ có số sao (1-5) và không có nội dung chữ/emoji."""
    return star_val is not None and not has_meaningful_content(raw_text, emoji_mode=emoji_mode)


# ─────────────────────────────────────────────────────────────────────────────
# 2. LỆCH SAO & MỨC ƯU TIÊN
# ─────────────────────────────────────────────────────────────────────────────
def detect_star_mismatch(star_val: float | None, raw_sentiment: str) -> str:
    """So sánh số sao với sắc thái dự đoán để phát hiện mâu thuẫn (mỉa mai / bấm nhầm)."""
    if star_val is None:
        return ""
    if raw_sentiment in ("không đủ nội dung", "chỉ có số sao"):
        return ""

    if star_val >= 4.0 and raw_sentiment in ("tiêu cực", "rất tiêu cực"):
        return "Lệch cao (Sao cao / Chê)"
    if star_val <= 2.0 and raw_sentiment in ("tích cực", "rất tích cực"):
        return "Lệch cao (Sao thấp / Khen)"
    if 2.5 <= star_val <= 3.5 and raw_sentiment in ("rất tiêu cực", "rất tích cực"):
        return "Lệch nhẹ (3 sao / Cực đoan)"
    return "Khớp"


def compute_urgency(
    sentiment: str,
    raw_sentiment: str,
    emotion: str,
    sentiment_conf: float,
    star_mismatch: str,
    star_val: float | None = None,
) -> tuple[int, str]:
    """
    Tính điểm khẩn cấp (0–100) và nhãn mức ưu tiên ('Khẩn cấp', 'Cao', 'Trung bình', 'Thấp').
    """
    if sentiment in ("không đủ nội dung", "ngoài phạm vi"):
        return 0, "Thấp"
    if sentiment == "chỉ có số sao":
        if star_val is not None and star_val <= 2.0:
            return 35, "Trung bình"
        return 5, "Thấp"

    sent_weights = {
        "rất tiêu cực": 45,
        "tiêu cực": 30,
        "trung tính / không rõ": 15,
        "trung tính": 8,
        "tích cực": 0,
        "rất tích cực": 0,
    }
    emo_weights = {
        "tức giận": 25,
        "sợ hãi": 25,
        "buồn bã": 12,
        "ngạc nhiên": 6 if raw_sentiment in ("tiêu cực", "rất tiêu cực") else 0,
        "không rõ": 8,
        "hạnh phúc": 0,
    }

    score = sent_weights.get(sentiment, sent_weights.get(raw_sentiment, 5))
    score += emo_weights.get(emotion, 0)

    if sentiment in ("rất tiêu cực", "tiêu cực") or raw_sentiment in ("rất tiêu cực", "tiêu cực"):
        score += int(round(max(0.0, min(1.0, sentiment_conf)) * 15))

    if star_mismatch.startswith("Lệch cao"):
        score += 15
    elif star_mismatch.startswith("Lệch nhẹ"):
        score += 6

    score = max(0, min(100, int(score)))
    if score >= 70:
        level = "Khẩn cấp"
    elif score >= 45:
        level = "Cao"
    elif score >= 20:
        level = "Trung bình"
    else:
        level = "Thấp"

    return score, level


# ─────────────────────────────────────────────────────────────────────────────
# 3. GỢI Ý CÂU TRẢ LỜI CHO SHOP
# ─────────────────────────────────────────────────────────────────────────────
_TOPIC_ACTION_FRIENDLY = {
    "Chất lượng": "kiểm tra lại lô hàng và hỗ trợ đổi/bảo hành cho mình",
    "Giao hàng": "làm việc lại với đơn vị vận chuyển để khắc phục thời gian giao hàng",
    "Đóng gói": "tăng cường bọc chống sốc cẩn thận hơn cho các đơn hàng sau",
    "Giá cả": "ghi nhận góp ý về mức giá và cân nhắc thêm ưu đãi phù hợp",
    "CSKH": "chấn chỉnh ngay thái độ phục vụ và phản hồi nhanh hơn",
    "Đúng mô tả": "kiểm tra lại thông tin hình ảnh/mô tả sản phẩm và hỗ trợ đổi trả nếu giao nhầm",
    "Món ăn": "kiểm tra lại khâu chế biến tại bếp để đảm bảo hương vị",
    "Phục vụ": "nhắc nhở đội ngũ phục vụ nhanh nhẹn và chu đáo hơn",
    "Không gian": "cải thiện lại không gian quán để mang lại sự thoải mái hơn",
    "Vệ sinh": "kiểm tra và vệ sinh kỹ lưỡng khu vực phục vụ ngay lập tức",
}

_TOPIC_ACTION_FORMAL = {
    "Chất lượng": "kiểm tra kỹ thuật sản phẩm và thực hiện chính sách đổi trả/bảo hành theo quy định",
    "Giao hàng": "phản ánh trực tiếp với đối tác vận chuyển nhằm cải thiện tiến độ giao nhận",
    "Đóng gói": "siết chặt quy trình đóng gói bảo vệ hàng hóa trước khi xuất kho",
    "Giá cả": "tiếp thu ý kiến về chính sách giá để tối ưu quyền lợi khách hàng",
    "CSKH": "rà soát lại quy trình chăm sóc khách hàng và nâng cao chất lượng phục vụ",
    "Đúng mô tả": "đối chiếu thông tin hiển thị với hàng thực tế và hỗ trợ xử lý đơn hàng sai lệch",
    "Món ăn": "rà soát lại quy trình chế biến và kiểm soát chất lượng món ăn",
    "Phục vụ": "đào tạo lại tác phong và tốc độ phục vụ của nhân viên",
    "Không gian": "nâng cấp và điều chỉnh tiện nghi không gian phục vụ",
    "Vệ sinh": "tổng kiểm tra quy trình vệ sinh an toàn thực phẩm ngay lập tức",
}


def generate_reply(
    sentiment: str,
    emotion: str,
    topics: list,
    tone: str = "Thân thiện",
    shop_name: str = "Shop",
    customer_name: str = "bạn",
) -> str:
    """Sinh gợi ý câu trả lời khách hàng theo (sắc thái × cảm xúc × chủ đề) và giọng điệu."""
    shop = (shop_name or "Shop").strip()
    cust = (customer_name or "bạn").strip()
    primary_topic = topics[0] if topics else "Chung"
    is_formal = tone == "Trang trọng"
    salutation = f"Kính chào Quý khách {cust}" if (is_formal and cust != "bạn") else (
        "Kính chào Quý khách" if is_formal else f"Chào {cust}"
    )

    if sentiment == "chỉ có số sao":
        if is_formal:
            return f"{salutation}, {shop} trân trọng cảm ơn Quý khách đã dành thời gian đánh giá đơn hàng. Nếu có nội dung cần hỗ trợ thêm, xin vui lòng liên hệ với {shop}."
        return f"{salutation} ơi, {shop} cảm ơn {cust} đã chấm điểm cho đơn hàng nhé! Nếu cần hỗ trợ thêm điều gì {cust} cứ nhắn {shop} nha."

    if sentiment == "ngoài phạm vi":
        return "Câu trần thuật ngoài phạm vi đánh giá sản phẩm/dịch vụ — chưa cần phản hồi bán hàng."

    if sentiment == "không đủ nội dung":
        if is_formal:
            return f"{salutation}, {shop} cảm ơn Quý khách đã phản hồi. Xin vui lòng chia sẻ thêm chi tiết để {shop} có thể hỗ trợ tốt nhất."
        return f"{salutation} ơi, {shop} cảm ơn phản hồi của {cust}! Nếu có góp ý chi tiết hơn {cust} nhắn để {shop} hỗ trợ nhé."

    action_map = _TOPIC_ACTION_FORMAL if is_formal else _TOPIC_ACTION_FRIENDLY
    action_phrase = action_map.get(primary_topic, "kiểm tra lại vấn đề và hỗ trợ xử lý sớm nhất")

    # Nhóm Rất tiêu cực / Tiêu cực
    if sentiment in ("rất tiêu cực", "tiêu cực"):
        if emotion == "sợ hãi":
            if is_formal:
                return (
                    f"{salutation}, {shop} thành thật xin lỗi vì sự cố gây lo ngại về an toàn cho Quý khách. "
                    f"Xin Quý khách tạm ngưng sử dụng và nhắn mã đơn hàng qua hộp thư để {shop} {action_phrase} ngay lập tức."
                )
            return (
                f"{salutation} ơi, {shop} thật sự xin lỗi vì trải nghiệm khiến {cust} lo lắng ạ! "
                f"{cust} tạm ngưng dùng và nhắn mã đơn cho {shop} để bên mình {action_phrase} và đổi/hoàn tiền ngay nhé."
            )
        if emotion == "tức giận":
            if is_formal:
                return (
                    f"{salutation}, {shop} vô cùng xin lỗi về trải nghiệm không tốt mà Quý khách đã gặp phải. "
                    f"Chúng tôi xin nhận trách nhiệm và cam kết {action_phrase}. Xin Quý khách gửi mã đơn hàng để bộ phận CSKH xử lý ưu tiên."
                )
            return (
                f"{salutation} ơi, {shop} thành thật xin lỗi vì đã làm {cust} bực mình ạ! "
                f"Bên mình sẽ {action_phrase} ngay. {cust} nhắn tin mã đơn cho {shop} để xử lý ưu tiên cho mình liền nha."
            )
        # buồn bã / ngạc nhiên / khác
        if is_formal:
            return (
                f"{salutation}, {shop} rất lấy làm tiếc khi sản phẩm/dịch vụ chưa đáp ứng kỳ vọng của Quý khách. "
                f"{shop} xin phép {action_phrase} và rất mong được khắc phục trải nghiệm này cho Quý khách."
            )
        return (
            f"{salutation} ơi, {shop} rất tiếc khi để {cust} phải thất vọng ạ. "
            f"{shop} sẽ {action_phrase}, {cust} nhắn {shop} hỗ trợ lại cho mình thật chu đáo nhé!"
        )

    # Nhóm Trung tính / Không rõ
    if sentiment in ("trung tính", "trung tính / không rõ"):
        if emotion == "sợ hãi":
            if is_formal:
                return (
                    f"{salutation}, {shop} cảm ơn Quý khách đã phản hồi. Với những băn khoăn của Quý khách, "
                    f"xin vui lòng nhắn tin để bộ phận kỹ thuật/CSKH của {shop} tư vấn và bảo đảm quyền lợi bảo hành đầy đủ."
                )
            return (
                f"{salutation} ơi, cảm ơn {cust} đã chia sẻ nhé! Nếu {cust} còn băn khoăn về độ bền hay cách dùng thì nhắn {shop} hỗ trợ bảo hành và hướng dẫn kỹ hơn nha."
            )
        if is_formal:
            return (
                f"{salutation}, {shop} trân trọng cảm ơn những góp ý khách quan của Quý khách. "
                f"Chúng tôi sẽ ghi nhận để hoàn thiện chất lượng và phục vụ Quý khách tốt hơn trong những lần tiếp theo."
            )
        return (
            f"{salutation} ơi, {shop} cảm ơn góp ý chân thành của {cust} ạ! "
            f"Bên mình sẽ ghi nhận để cải thiện tốt hơn nữa. Nếu cần hỗ trợ gì thêm {cust} cứ nhắn {shop} nha!"
        )

    # Nhóm Rất tích cực / Tích cực
    if emotion == "buồn bã":
        if is_formal:
            return (
                f"{salutation}, {shop} cảm ơn Quý khách đã yêu thích sản phẩm/dịch vụ của chúng tôi. "
                f"Rất tiếc về sự bất tiện còn sót lại, xin Quý khách liên hệ để {shop} hỗ trợ chu đáo nhất."
            )
        return (
            f"{salutation} ơi, {shop} vui lắm khi {cust} thích chất lượng bên mình, và rất tiếc về điểm khiến {cust} chưa trọn vẹn niềm vui ạ. "
            f"Nhắn {shop} ngay để bên mình hỗ trợ thêm cho {cust} nhé!"
        )
    if is_formal:
        return (
            f"{salutation}, {shop} xin chân thành cảm ơn Quý khách đã tin tưởng và dành đánh giá tích cực. "
            f"Sự hài lòng của Quý khách là động lực để {shop} tiếp tục duy trì chất lượng phục vụ."
        )
    return (
        f"{salutation} ơi, {shop} cảm ơn {cust} rất nhiều vì đã tin tưởng và đánh giá tích cực ạ! "
        f"Chúc {cust} trải nghiệm thật vui và hẹn gặp lại {cust} ở những đơn hàng tiếp theo nhé!"
    )


# ─────────────────────────────────────────────────────────────────────────────
# 4. THỐNG KÊ TỪ KHÓA, KIỂM CHỨNG & XUẤT BÁO CÁO
# ─────────────────────────────────────────────────────────────────────────────
def extract_top_keywords(records: list, polarity: str = "negative", top_n: int = 12) -> list:
    """Trích xuất từ khóa phổ biến trong nhóm tích cực hoặc tiêu cực."""
    if polarity == "negative":
        targets = {"tiêu cực", "rất tiêu cực"}
    else:
        targets = {"tích cực", "rất tích cực"}

    counter = Counter()
    for r in records:
        if r.get("sentiment") not in targets and r.get("raw_sentiment") not in targets:
            continue
        txt = (r.get("normalized_text") or r.get("text") or "").lower()
        tokens = re.findall(r"[a-zàáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ]+", txt)
        for tok in tokens:
            if len(tok) >= 2 and tok not in VI_STOPWORDS:
                counter[tok] += 1
    return counter.most_common(top_n)


def compute_star_agreement(records: list) -> dict:
    """Đối chiếu số sao (1-5) với sắc thái dự đoán để ước lượng tỷ lệ khớp."""
    total_with_star = 0
    matched = 0
    mismatched_high = 0
    mismatched_mild = 0
    matrix = {}  # (star_bucket, sent_bucket) -> count

    for r in records:
        star = r.get("star")
        raw_sent = r.get("raw_sentiment")
        if star is None or raw_sent in ("không đủ nội dung", "chỉ có số sao"):
            continue
        total_with_star += 1
        star_int = int(round(star))
        matrix[(star_int, raw_sent)] = matrix.get((star_int, raw_sent), 0) + 1

        mm = r.get("star_mismatch", "")
        if mm == "Khớp":
            matched += 1
        elif mm.startswith("Lệch cao"):
            mismatched_high += 1
        elif mm.startswith("Lệch nhẹ"):
            mismatched_mild += 1

    agreement_pct = (matched / total_with_star * 100.0) if total_with_star else 0.0
    return {
        "total_with_star": total_with_star,
        "matched": matched,
        "mismatched_high": mismatched_high,
        "mismatched_mild": mismatched_mild,
        "agreement_pct": agreement_pct,
        "matrix": matrix,
    }


def compute_manual_eval(y_true: list, y_pred: list, labels: list) -> dict:
    """Tính Accuracy, Classification Report và Confusion Matrix cho kiểm chứng nhãn tay."""
    acc = accuracy_score(y_true, y_pred)
    cm = confusion_matrix(y_true, y_pred, labels=labels)
    report = classification_report(y_true, y_pred, labels=labels, zero_division=0)
    return {"accuracy": acc, "confusion_matrix": cm, "report": report, "labels": labels}


def _records_to_export_df(records: list) -> pd.DataFrame:
    rows = []
    for r in records:
        rows.append(
            {
                "STT": r.get("stt", ""),
                "Văn bản gốc": r.get("text", ""),
                "Số sao": "" if r.get("star") is None else r.get("star"),
                "Ngày": r.get("date", ""),
                "Sản phẩm / Mã đơn": r.get("product", ""),
                "Sắc thái": SENTIMENT_DISPLAY.get(r.get("sentiment", ""), r.get("sentiment", "")),
                "Độ tin cậy Sắc thái (%)": round(r.get("sentiment_conf", 0.0) * 100, 1),
                "Cảm xúc": EMOTION_DISPLAY.get(r.get("emotion", ""), r.get("emotion", "")),
                "Độ tin cậy Cảm xúc (%)": round(r.get("emotion_conf", 0.0) * 100, 1),
                "Chủ đề": ", ".join(r.get("topics", [])),
                "Lệch sao": r.get("star_mismatch", ""),
                "Điểm khẩn cấp": r.get("urgency_score", 0),
                "Mức ưu tiên": r.get("priority_level", ""),
                "Gợi ý trả lời": r.get("reply", ""),
                "Trạng thái xử lý": "Đã xử lý" if r.get("processed") else "Chưa xử lý",
                "Ghi chú biên": r.get("edge_notes", ""),
            }
        )
    return pd.DataFrame(rows)


def export_csv_bom(records: list, filepath: str) -> None:
    df = _records_to_export_df(records)
    df.to_csv(filepath, index=False, encoding="utf-8-sig")


def export_xlsx_multisheet(records: list, filepath: str) -> None:
    df_detail = _records_to_export_df(records)

    sent_counts = Counter(SENTIMENT_DISPLAY.get(r.get("sentiment", ""), r.get("sentiment", "")) for r in records)
    emo_counts = Counter(EMOTION_DISPLAY.get(r.get("emotion", ""), r.get("emotion", "")) for r in records)
    topic_counts = Counter(t for r in records for t in r.get("topics", []))

    summary_rows = [{"Nhóm": "Tổng quan", "Hạng mục": "Tổng số đánh giá", "Số lượng": len(records)}]
    summary_rows.append(
        {
            "Nhóm": "Tổng quan",
            "Hạng mục": "Cần xử lý gấp (Khẩn cấp / Cao)",
            "Số lượng": sum(1 for r in records if r.get("priority_level") in ("Khẩn cấp", "Cao")),
        }
    )
    summary_rows.append(
        {
            "Nhóm": "Tổng quan",
            "Hạng mục": "Đã xử lý",
            "Số lượng": sum(1 for r in records if r.get("processed")),
        }
    )
    for k, v in sent_counts.most_common():
        summary_rows.append({"Nhóm": "Sắc thái", "Hạng mục": k, "Số lượng": v})
    for k, v in emo_counts.most_common():
        summary_rows.append({"Nhóm": "Cảm xúc", "Hạng mục": k, "Số lượng": v})
    for k, v in topic_counts.most_common():
        summary_rows.append({"Nhóm": "Chủ đề", "Hạng mục": k, "Số lượng": v})

    df_summary = pd.DataFrame(summary_rows)

    with pd.ExcelWriter(filepath, engine="openpyxl") as writer:
        df_detail.to_excel(writer, sheet_name="Chi_tiet_phan_tich", index=False)
        df_summary.to_excel(writer, sheet_name="Thong_ke_tong_hop", index=False)

        # Thêm sheet thống kê theo sản phẩm nếu có dữ liệu cột sản phẩm
        prod_records = [r for r in records if str(r.get("product", "")).strip()]
        if prod_records:
            prod_stats = {}
            for r in prod_records:
                p = str(r.get("product", "")).strip()
                st = prod_stats.setdefault(p, {"Sản phẩm / Mã đơn": p, "Tổng": 0, "Tiêu cực": 0, "Tích cực": 0})
                st["Tổng"] += 1
                if r.get("sentiment") in ("tiêu cực", "rất tiêu cực"):
                    st["Tiêu cực"] += 1
                elif r.get("sentiment") in ("tích cực", "rất tích cực"):
                    st["Tích cực"] += 1
            df_prod = pd.DataFrame(sorted(prod_stats.values(), key=lambda x: -x["Tiêu cực"]))
            df_prod.to_excel(writer, sheet_name="Theo_san_pham", index=False)
