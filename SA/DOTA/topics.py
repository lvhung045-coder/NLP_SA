# -*- coding: utf-8 -*-
"""
topics.py — Phân loại chủ đề (aspect) cho đánh giá khách hàng theo từ khóa cấu hình được.

Hỗ trợ:
- Bộ từ khóa mặc định theo ngành (Thương mại điện tử / Bán lẻ, Nhà hàng / Ẩm thực).
- Lưu và tải cấu hình từ khóa từ file JSON (SA/Data/topics_config.json) để shop tự bổ sung.
- Một đánh giá có thể thuộc nhiều chủ đề cùng lúc.
"""

import copy
import json
import os
import re

from config import DATA_DIR

TOPICS_CONFIG_PATH = os.path.join(DATA_DIR, "topics_config.json")

DEFAULT_INDUSTRY_PRESETS = {
    "Thương mại điện tử / Bán lẻ": {
        "Chất lượng": [
            "chất lượng", "bền", "hỏng", "lỗi", "xịn", "dở", "tệ", "kém",
            "mỏng", "nóng", "rò điện", "chập", "chập chờn", "pin", "màn hình",
            "âm thanh", "chính hãng", "hàng giả", "nhái", "hoạt động", "mượt",
            "lag", "đơ", "cháy nổ", "mùi khét", "sử dụng", "tốt", "xuất sắc",
        ],
        "Giao hàng": [
            "giao hàng", "giao", "ship", "shipper", "người giao hàng", "vận chuyển",
            "đúng hẹn", "trễ", "chậm", "nhanh", "nhận hàng", "bưu cục", "đúng ngày",
        ],
        "Đóng gói": [
            "đóng gói", "gói hàng", "hộp", "bọc", "chống sốc", "móp", "méo",
            "vỡ", "bể", "xước", "rách", "cẩn thận", "nguyên vẹn", "sơ sài",
            "thiếu phụ kiện", "đủ đồ", "nguyên seal",
        ],
        "Giá cả": [
            "giá", "đắt", "rẻ", "tiền", "hợp lý", "tầm giá", "đáng tiền",
            "phí tiền", "mắc", "giảm giá", "khuyến mãi", "sale", "hoàn tiền", "giá cao",
        ],
        "CSKH": [
            "nhân viên", "shop", "tư vấn", "chăm sóc", "hỗ trợ", "phản hồi",
            "trả lời", "nhắn tin", "thái độ", "nhiệt tình", "thân thiện",
            "hỗn", "bảo hành", "đổi trả", "phục vụ", "khiếu nại",
        ],
        "Đúng mô tả": [
            "mô tả", "hình ảnh", "ảnh", "quảng cáo", "màu sắc", "kích thước",
            "size", "giống", "khác ảnh", "sai mẫu", "lừa đảo", "treo đầu dê",
            "sai size", "đúng mẫu",
        ],
    },
    "Nhà hàng / Ẩm thực": {
        "Món ăn": [
            "món", "đồ ăn", "ngon", "dở", "mặn", "nhạt", "ngọt", "cay",
            "tươi", "nguội", "nóng hổi", "khẩu vị", "chế biến", "nước dùng",
            "thức uống", "đồ uống", "trình bày", "hương vị",
        ],
        "Phục vụ": [
            "phục vụ", "nhân viên", "lên món", "chờ", "nhanh", "chậm",
            "thái độ", "nhiệt tình", "thân thiện", "quên món", "chuyên nghiệp",
        ],
        "Không gian": [
            "không gian", "chỗ ngồi", "bàn", "mát", "ồn", "yên tĩnh",
            "rộng rãi", "chật", "view", "trang trí", "máy lạnh", "chỗ để xe",
        ],
        "Vệ sinh": [
            "sạch", "sạch sẽ", "bẩn", "dơ", "vệ sinh", "tóc", "côn trùng",
            "an toàn thực phẩm", "bát đũa", "toilet",
        ],
        "Giá cả": [
            "giá", "đắt", "rẻ", "hợp lý", "chát", "hóa đơn", "tính tiền",
            "khuyến mãi", "combo", "xứng đáng",
        ],
        "Giao hàng": [
            "giao hàng", "ship", "đặt món", "đóng gói", "hộp", "đổ", "trễ",
        ],
    },
}


def load_topics_config(config_path: str = TOPICS_CONFIG_PATH) -> dict:
    """Đọc cấu hình chủ đề từ JSON; nếu chưa có thì khởi tạo mặc định và lưu ra file."""
    if os.path.exists(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and "presets" in data and "active_industry" in data:
                return data
        except Exception:
            pass

    default_cfg = {
        "active_industry": "Thương mại điện tử / Bán lẻ",
        "presets": copy.deepcopy(DEFAULT_INDUSTRY_PRESETS),
    }
    save_topics_config(default_cfg, config_path)
    return default_cfg


def save_topics_config(config_data: dict, config_path: str = TOPICS_CONFIG_PATH) -> None:
    os.makedirs(os.path.dirname(config_path), exist_ok=True)
    with open(config_path, "w", encoding="utf-8") as f:
        json.dump(config_data, f, ensure_ascii=False, indent=2)


class TopicClassifier:
    """Phân loại đa nhãn chủ đề (aspect) dựa trên từ khóa có thể cấu hình (hỗ trợ đa shop)."""

    def __init__(
        self,
        industry: str = None,
        config_path: str = TOPICS_CONFIG_PATH,
        presets: dict = None,
        persist_file: bool = True,
    ):
        self.config_path = config_path
        self.persist_file = persist_file and (presets is None)
        if presets is not None:
            self.config = {
                "active_industry": industry or next(iter(presets.keys())),
                "presets": copy.deepcopy(presets),
            }
        else:
            self.config = load_topics_config(config_path)
        self.industry = industry or self.config.get("active_industry", "Thương mại điện tử / Bán lẻ")
        if self.industry not in self.config["presets"]:
            self.industry = next(iter(self.config["presets"].keys()))
        self._compiled = {}
        self._compile_patterns()

    def _compile_patterns(self):
        self._compiled = {}
        topic_map = self.config["presets"].get(self.industry, {})
        for topic_name, keywords in topic_map.items():
            patterns = []
            for kw in keywords:
                kw_clean = kw.strip().lower()
                if not kw_clean:
                    continue
                # Khớp theo ranh giới từ cho từ ngắn/đơn để tránh khớp nhầm substring
                patterns.append(re.compile(rf"(?<!\w){re.escape(kw_clean)}(?!\w)", re.IGNORECASE | re.UNICODE))
            self._compiled[topic_name] = patterns

    def get_industries(self) -> list:
        return list(self.config["presets"].keys())

    def get_topics_dict(self, industry: str = None) -> dict:
        ind = industry or self.industry
        return copy.deepcopy(self.config["presets"].get(ind, {}))

    def set_industry(self, industry: str):
        if industry in self.config["presets"]:
            self.industry = industry
            self.config["active_industry"] = industry
            if self.persist_file:
                save_topics_config(self.config, self.config_path)
            self._compile_patterns()

    def update_topics(self, industry: str, topics_dict: dict):
        self.config["presets"][industry] = copy.deepcopy(topics_dict)
        self.industry = industry
        self.config["active_industry"] = industry
        if self.persist_file:
            save_topics_config(self.config, self.config_path)
        self._compile_patterns()

    def classify(self, text: str, normalized_text: str = None) -> list:
        """
        Trả về danh sách các chủ đề khớp (ví dụ: ['Chất lượng', 'Giao hàng']).
        Nếu không khớp từ khóa nào, trả về ['Chung'].
        """
        candidates = []
        if text:
            candidates.append(text.lower())
        if normalized_text and normalized_text.lower() != (text or "").lower():
            candidates.append(normalized_text.lower())

        matched = []
        for topic_name, patterns in self._compiled.items():
            if any(pat.search(cand) for pat in patterns for cand in candidates):
                matched.append(topic_name)

        return matched if matched else ["Chung"]
