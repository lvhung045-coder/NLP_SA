# -*- coding: utf-8 -*-
"""
predict_bert.py — Lõi suy luận PhoBERT Multi-Task (đơn câu & theo lô).

Hỗ trợ:
- Dự đoán 1 câu (predict) giữ tương thích ngược.
- Dự đoán theo lô (predict_batch) có batch_size, progress_callback, stop_event,
  chuẩn hóa văn bản (normalize.py), kiểm tra biên dữ liệu (trống/cắt bớt/trùng/ngưỡng tin cậy).
"""

import os
import torch
from transformers import AutoConfig, AutoTokenizer

from config import (
    BERT_MODEL_DIR,
    BERT_MODEL_NAME,
    BATCH_SIZE,
    MAX_LENGTH,
    SENTIMENT_MAP,
    EMOTION_MAP,
    REVERSE_SENTIMENT_MAP,
    REVERSE_EMOTION_MAP,
    RESPONSE_MAP,
    NUM_SENTIMENT,
    NUM_EMOTION,
)
from normalize import prepare_for_model
from train_bert import MultiTaskBertModel

try:
    from pyvi import ViTokenizer
    _USE_PYVI = True
except ImportError:
    _USE_PYVI = False


def _vi_tokenize(text: str) -> str:
    """Tách từ tiếng Việt bằng pyvi trước khi đưa vào PhoBERT Tokenizer."""
    if _USE_PYVI:
        return ViTokenizer.tokenize(text)
    return text


def _verify_label_maps():
    """Kiểm tra nhất quán giữa SENTIMENT_MAP / EMOTION_MAP và REVERSE maps."""
    if len(SENTIMENT_MAP) != NUM_SENTIMENT or set(SENTIMENT_MAP.values()) != set(range(NUM_SENTIMENT)):
        raise ValueError("SENTIMENT_MAP trong config.py không nhất quán với NUM_SENTIMENT.")
    if len(EMOTION_MAP) != NUM_EMOTION or set(EMOTION_MAP.values()) != set(range(NUM_EMOTION)):
        raise ValueError("EMOTION_MAP trong config.py không nhất quán với NUM_EMOTION.")
    for k, v in SENTIMENT_MAP.items():
        if REVERSE_SENTIMENT_MAP.get(v) != k:
            raise ValueError("REVERSE_SENTIMENT_MAP không khớp SENTIMENT_MAP.")
    for k, v in EMOTION_MAP.items():
        if REVERSE_EMOTION_MAP.get(v) != k:
            raise ValueError("REVERSE_EMOTION_MAP không khớp EMOTION_MAP.")


class BertPredictor:
    """Dự đoán sắc thái và cảm xúc đa nhiệm bằng PhoBERT."""

    def __init__(self, model_dir=BERT_MODEL_DIR):
        _verify_label_maps()

        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        print(f"[BERT] Loading model from {model_dir}...")
        print(f"[BERT] Device: {self.device}")

        has_local = os.path.isdir(model_dir)
        self.tokenizer = AutoTokenizer.from_pretrained(
            model_dir if has_local else BERT_MODEL_NAME,
            local_files_only=has_local,
        )

        # Nạp cấu hình thuần local để không phụ thuộc mạng HuggingFace Hub khi suy luận
        bert_cfg = None
        if has_local and os.path.exists(os.path.join(model_dir, "config.json")):
            try:
                cand_cfg = AutoConfig.from_pretrained(model_dir, local_files_only=True)
                if getattr(cand_cfg, "model_type", "") == "roberta" and getattr(cand_cfg, "vocab_size", 0) >= 60000:
                    bert_cfg = cand_cfg
            except Exception:
                bert_cfg = None

        self.model = MultiTaskBertModel(BERT_MODEL_NAME, NUM_SENTIMENT, NUM_EMOTION, bert_config=bert_cfg)
        if self.model.sentiment_head.out_features != NUM_SENTIMENT or self.model.emotion_head.out_features != NUM_EMOTION:
            raise ValueError("Kích thước đầu ra của model không khớp config.py.")

        model_path = os.path.join(model_dir, "pytorch_model.bin")
        if os.path.exists(model_path):
            self.model.load_state_dict(torch.load(model_path, map_location=self.device, weights_only=True))
        else:
            raise FileNotFoundError(f"Không tìm thấy trọng số mô hình tại: {model_path}")

        self.model.to(self.device)
        self.model.eval()
        print("[BERT] Model loaded successfully!")

    def _is_truncated(self, vi_text: str) -> bool:
        """Kiểm tra câu đã tách từ có vượt quá MAX_LENGTH token hay không."""
        try:
            ids = self.tokenizer.encode(vi_text, add_special_tokens=True, truncation=False)
            return len(ids) > MAX_LENGTH
        except Exception:
            return len(vi_text.split()) > MAX_LENGTH - 2

    def predict(self, sentence, normalize=True, emoji_mode="label", low_conf_threshold=0.0):
        """
        Dự đoán nhãn sắc thái và cảm xúc cho 1 câu.
        Returns: (sentiment, emotion, conf_sent, conf_emo)
        """
        if normalize:
            norm_text, is_valid, _ = prepare_for_model(sentence, emoji_mode=emoji_mode)
            if not is_valid:
                return "không đủ nội dung", "không đủ nội dung", 0.0, 0.0
        else:
            norm_text = str(sentence).strip()

        vi_text = _vi_tokenize(norm_text)
        inputs = self.tokenizer(
            vi_text,
            return_tensors="pt",
            padding=True,
            truncation=True,
            max_length=MAX_LENGTH,
        )
        inputs = {k: v.to(self.device) for k, v in inputs.items()}

        with torch.no_grad():
            logits_sent, logits_emo = self.model(inputs["input_ids"], attention_mask=inputs["attention_mask"])
            probs_sent = torch.softmax(logits_sent, dim=1)
            probs_emo = torch.softmax(logits_emo, dim=1)

            conf_sent, pred_sent = torch.max(probs_sent, dim=1)
            conf_emo, pred_emo = torch.max(probs_emo, dim=1)

        c_sent = float(conf_sent.item())
        c_emo = float(conf_emo.item())
        tag_sent = REVERSE_SENTIMENT_MAP[int(pred_sent.item())]
        tag_emo = REVERSE_EMOTION_MAP[int(pred_emo.item())]

        if low_conf_threshold > 0 and c_sent < low_conf_threshold:
            tag_sent = "trung tính / không rõ"
        if low_conf_threshold > 0 and c_emo < low_conf_threshold:
            tag_emo = "không rõ"

        return tag_sent, tag_emo, c_sent, c_emo

    def predict_batch(
        self,
        texts,
        batch_size=BATCH_SIZE,
        progress_callback=None,
        stop_event=None,
        low_conf_threshold=0.45,
        emoji_mode="label",
        normalize=True,
        deduplicate_inference=True,
    ):
        """
        Dự đoán theo từng batch cho danh sách văn bản.

        Parameters
        ----------
        texts : list[str]
            Danh sách câu gốc.
        batch_size : int
            Kích thước mỗi batch suy luận.
        progress_callback : callable(done, total) | None
            Hàm callback sau mỗi batch.
        stop_event : threading.Event | None
            Cờ dừng giữa chừng khi người dùng bấm Hủy.
        low_conf_threshold : float
            Ngưỡng tin cậy tối thiểu; dưới ngưỡng sẽ gắn nhãn "trung tính / không rõ".

        Returns
        -------
        list[dict]
            Danh sách kết quả đã xử lý (nếu bị Hủy giữa chừng, trả về các mục đã xử lý).
        """
        total = len(texts)
        if total == 0:
            return []

        bs = max(1, int(batch_size or BATCH_SIZE))
        results = []
        seen_norm = set()
        pred_cache = {}  # vi_text -> (raw_sent, raw_emo, c_sent, c_emo, is_truncated)

        for start in range(0, total, bs):
            if stop_event is not None and stop_event.is_set():
                break

            chunk_texts = texts[start : start + bs]
            chunk_records = []
            infer_indices = []
            infer_vi_texts = []

            # Bước 1: Chuẩn hóa, kiểm tra biên (rỗng/trùng/cắt bớt) cho chunk hiện tại
            for local_i, raw in enumerate(chunk_texts):
                raw_str = "" if raw is None else str(raw)
                if normalize:
                    norm_text, is_valid, reason = prepare_for_model(raw_str, emoji_mode=emoji_mode)
                else:
                    norm_text = raw_str.strip()
                    is_valid = len(norm_text) > 0
                    reason = "" if is_valid else "Không đủ nội dung"

                if not is_valid:
                    chunk_records.append(
                        {
                            "text": raw_str,
                            "normalized_text": "",
                            "sentiment": "không đủ nội dung",
                            "sentiment_conf": 0.0,
                            "raw_sentiment": "không đủ nội dung",
                            "emotion": "không đủ nội dung",
                            "emotion_conf": 0.0,
                            "raw_emotion": "không đủ nội dung",
                            "status": reason or "Không đủ nội dung",
                            "truncated": False,
                            "is_duplicate": False,
                            "low_conf": False,
                        }
                    )
                    continue

                norm_key = norm_text.lower()
                is_dup = norm_key in seen_norm
                seen_norm.add(norm_key)

                vi_text = _vi_tokenize(norm_text)
                if deduplicate_inference and vi_text in pred_cache:
                    raw_sent, raw_emo, c_sent, c_emo, is_trunc = pred_cache[vi_text]
                    chunk_records.append(
                        self._build_record(
                            raw_str, norm_text, raw_sent, raw_emo, c_sent, c_emo,
                            is_trunc, is_dup, low_conf_threshold,
                        )
                    )
                else:
                    chunk_records.append(None)  # placeholder chờ batch inference
                    infer_indices.append((local_i, raw_str, norm_text, vi_text, is_dup))
                    infer_vi_texts.append(vi_text)

            # Bước 2: Chạy model trên các câu chưa có trong cache
            if infer_vi_texts:
                trunc_flags = [self._is_truncated(vt) for vt in infer_vi_texts]
                inputs = self.tokenizer(
                    infer_vi_texts,
                    return_tensors="pt",
                    padding=True,
                    truncation=True,
                    max_length=MAX_LENGTH,
                )
                inputs = {k: v.to(self.device) for k, v in inputs.items()}

                with torch.no_grad():
                    logits_sent, logits_emo = self.model(
                        inputs["input_ids"], attention_mask=inputs["attention_mask"]
                    )
                    probs_sent = torch.softmax(logits_sent, dim=1)
                    probs_emo = torch.softmax(logits_emo, dim=1)

                    conf_sents, pred_sents = torch.max(probs_sent, dim=1)
                    conf_emos, pred_emos = torch.max(probs_emo, dim=1)

                for j, (local_i, raw_str, norm_text, vi_text, is_dup) in enumerate(infer_indices):
                    raw_sent = REVERSE_SENTIMENT_MAP[int(pred_sents[j].item())]
                    raw_emo = REVERSE_EMOTION_MAP[int(pred_emos[j].item())]
                    c_sent = float(conf_sents[j].item())
                    c_emo = float(conf_emos[j].item())
                    is_trunc = trunc_flags[j]

                    pred_cache[vi_text] = (raw_sent, raw_emo, c_sent, c_emo, is_trunc)
                    chunk_records[local_i] = self._build_record(
                        raw_str, norm_text, raw_sent, raw_emo, c_sent, c_emo,
                        is_trunc, is_dup, low_conf_threshold,
                    )

            results.extend(chunk_records)

            if progress_callback is not None:
                progress_callback(len(results), total)

        return results

    @staticmethod
    def _build_record(
        raw_str,
        norm_text,
        raw_sent,
        raw_emo,
        c_sent,
        c_emo,
        is_trunc,
        is_dup,
        low_conf_threshold,
    ):
        low_sent = low_conf_threshold > 0 and c_sent < low_conf_threshold
        low_emo = low_conf_threshold > 0 and c_emo < low_conf_threshold
        sent_out = "trung tính / không rõ" if low_sent else raw_sent
        emo_out = "không rõ" if low_emo else raw_emo
        return {
            "text": raw_str,
            "normalized_text": norm_text,
            "sentiment": sent_out,
            "sentiment_conf": c_sent,
            "raw_sentiment": raw_sent,
            "emotion": emo_out,
            "emotion_conf": c_emo,
            "raw_emotion": raw_emo,
            "status": "OK",
            "truncated": is_trunc,
            "is_duplicate": is_dup,
            "low_conf": low_sent or low_emo,
        }

    def get_response(self, sentence):
        """Dự đoán và trả lời cho 1 câu (tương thích cũ)."""
        tag_sent, tag_emo, conf_sent, conf_emo = self.predict(sentence)
        response = RESPONSE_MAP.get(tag_sent, "Không xác định")
        return f"\n  ▶ Sắc thái: {tag_sent.capitalize()}\n  ▶ Cảm xúc: {tag_emo.capitalize()}\n\n{response}"


if __name__ == "__main__":
    predictor = BertPredictor()
    test_sentences = [
        "Sản phẩm này dùng rất tuyệt vời, tôi hoàn toàn hài lòng!",
        "sp ko dc tốt lắm, đẹppppp nhưng giao hơi chậm 😡",
        "   ",
        "Chất lượng tạm ổn, không có gì đặc biệt.",
    ]
    batch_out = predictor.predict_batch(test_sentences, batch_size=2)
    for item in batch_out:
        print(
            f"[{item['sentiment']} ({item['sentiment_conf']:.0%}) | "
            f"{item['emotion']} ({item['emotion_conf']:.0%}) | {item['status']}] {item['text']!r}"
        )
