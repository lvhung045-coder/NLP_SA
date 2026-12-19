# -*- coding: utf-8 -*-
"""
BERT Evaluator (Multi-task): Tính toán các chỉ số Accuracy, Precision, Recall, F1-score cho Sắc thái và Cảm xúc.
"""

import json
import os
import torch
import numpy as np
from sklearn.metrics import classification_report, accuracy_score, confusion_matrix
from transformers import AutoTokenizer
from torch.utils.data import DataLoader, TensorDataset, SequentialSampler
from sklearn.model_selection import train_test_split

import os
import sys
# Thêm đường dẫn để import config
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import (
    BERT_DATA_JSON, BERT_MODEL_DIR, BERT_MODEL_NAME, MAX_LENGTH, BATCH_SIZE, 
    TRAIN_SPLIT, VAL_SPLIT, TEST_SPLIT,
    SENTIMENT_MAP, REVERSE_SENTIMENT_MAP, NUM_SENTIMENT,
    EMOTION_MAP, REVERSE_EMOTION_MAP, NUM_EMOTION
)
from train_bert import MultiTaskBertModel

def evaluate():
    print("=" * 60)
    print("BERT MODEL EVALUATION (MULTI-TASK)")
    print("=" * 60)

    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    print(f"Device: {device}")

    # 1. Load Data
    print("\n[1/4] Loading data và test indices đã lưu khi train...")
    with open(BERT_DATA_JSON, 'r', encoding='utf-8') as f:
        raw = json.load(f)

    sentences  = [item['sentence']  for item in raw['data']]
    sentiments = [SENTIMENT_MAP[item['sentiment']] for item in raw['data']]
    emotions   = [EMOTION_MAP[item['emotion']]     for item in raw['data']]

    # Đọc test_indices được lưu bởi train_bert.py
    split_path = os.path.join(os.path.dirname(BERT_MODEL_DIR), 'test_indices.json')
    if os.path.exists(split_path):
        with open(split_path, 'r') as f:
            test_idx = json.load(f)
        print(f"  Dùng test_indices.json: {len(test_idx)} mẫu Test độc lập.")
    else:
        # Fallback: tái tạo split giống train (nếu chưa có file)
        indices = list(range(len(sentences)))
        _, temp_idx = train_test_split(
            indices, train_size=TRAIN_SPLIT, random_state=42,
            stratify=sentiments
        )
        _, test_idx = train_test_split(
            temp_idx, test_size=0.5, random_state=42,
            stratify=[sentiments[i] for i in temp_idx]
        )
        print(f"  [Fallback] Tái tạo test split: {len(test_idx)} mẫu.")

    test_sentences  = [sentences[i]  for i in test_idx]
    test_sentiments = [sentiments[i] for i in test_idx]
    test_emotions   = [emotions[i]   for i in test_idx]

    print(f"  Test set size: {len(test_sentences)} mẫu (10% độc lập, không dùng trong train)")

    # 2. Tokenize
    print("\n[2/4] Tokenizing test data...")
    tokenizer = AutoTokenizer.from_pretrained(BERT_MODEL_DIR)
    encodings = tokenizer(
        test_sentences,
        return_tensors='pt',
        padding=True,
        truncation=True,
        max_length=MAX_LENGTH
    )
    
    test_dataset = TensorDataset(
        encodings['input_ids'],
        encodings['attention_mask'],
        torch.tensor(test_sentiments),
        torch.tensor(test_emotions)
    )
    test_loader = DataLoader(test_dataset, sampler=SequentialSampler(test_dataset), batch_size=BATCH_SIZE)

    # 3. Load Model
    print("\n[3/4] Loading trained multi-task model...")
    model = MultiTaskBertModel(BERT_MODEL_NAME, NUM_SENTIMENT, NUM_EMOTION)
    model.load_state_dict(torch.load(os.path.join(BERT_MODEL_DIR, 'pytorch_model.bin'), map_location=device, weights_only=True))
    model.to(device)
    model.eval()

    # 4. Predict
    print("\n[4/4] Running predictions...")
    all_preds_sent, all_preds_emo = [], []
    all_true_sent, all_true_emo = [], []

    with torch.no_grad():
        for batch in test_loader:
            input_ids, attention_mask, labels_sent, labels_emo = [b.to(device) for b in batch]
            logits_sent, logits_emo = model(input_ids, attention_mask=attention_mask)
            
            preds_sent = torch.argmax(logits_sent, dim=1)
            preds_emo = torch.argmax(logits_emo, dim=1)
            
            all_preds_sent.extend(preds_sent.cpu().numpy())
            all_preds_emo.extend(preds_emo.cpu().numpy())
            all_true_sent.extend(labels_sent.cpu().numpy())
            all_true_emo.extend(labels_emo.cpu().numpy())

    # Calculate Metrics for Sentiment
    print("\n" + "=" * 60)
    print("SENTIMENT EVALUATION")
    print("=" * 60)
    acc_sent = accuracy_score(all_true_sent, all_preds_sent)
    target_names_sent = [REVERSE_SENTIMENT_MAP[i] for i in range(NUM_SENTIMENT)]
    print(f"Overall Sentiment Accuracy: {acc_sent*100:.2f}%")
    print("\nDetailed Report:")
    print(classification_report(all_true_sent, all_preds_sent, target_names=target_names_sent, labels=list(range(NUM_SENTIMENT)), zero_division=0))

    # Calculate Metrics for Emotion
    print("\n" + "=" * 60)
    print("EMOTION EVALUATION")
    print("=" * 60)
    acc_emo = accuracy_score(all_true_emo, all_preds_emo)
    target_names_emo = [REVERSE_EMOTION_MAP[i] for i in range(NUM_EMOTION)]
    print(f"Overall Emotion Accuracy: {acc_emo*100:.2f}%")
    print("\nDetailed Report:")
    print(classification_report(all_true_emo, all_preds_emo, target_names=target_names_emo, labels=list(range(NUM_EMOTION)), zero_division=0))
    print("=" * 60)

if __name__ == "__main__":
    evaluate()
