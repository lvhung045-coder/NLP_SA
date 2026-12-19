import json
import os
import time
import torch
import torch.nn as nn
from torch.utils.data import DataLoader, TensorDataset, RandomSampler, SequentialSampler
from transformers import AutoConfig, AutoTokenizer, AutoModel, get_linear_schedule_with_warmup
from torch.optim import AdamW
from sklearn.model_selection import train_test_split
from sklearn.metrics import accuracy_score
import matplotlib.pyplot as plt

from config import (
    BASE_DIR, BERT_DATA_JSON, BERT_MODEL_DIR, BERT_MODEL_NAME,
    MAX_LENGTH, BATCH_SIZE, EPOCHS, LEARNING_RATE, TRAIN_SPLIT, VAL_SPLIT, TEST_SPLIT,
    EARLY_STOPPING_PATIENCE, SENTIMENT_MAP, EMOTION_MAP,
    NUM_SENTIMENT, NUM_EMOTION, TRAINING_HISTORY
)

try:
    from tqdm import tqdm
    HAS_TQDM = True
except ImportError:
    HAS_TQDM = False

# === 1. Multi-Task Model Definition ===
class MultiTaskBertModel(nn.Module):
    def __init__(self, model_name, num_sentiment, num_emotion, bert_config=None):
        super(MultiTaskBertModel, self).__init__()
        if bert_config is not None:
            self.bert = AutoModel.from_config(bert_config)
        else:
            try:
                self.bert = AutoModel.from_pretrained(model_name, local_files_only=True)
            except Exception:
                self.bert = AutoModel.from_pretrained(model_name)
        hidden_size = self.bert.config.hidden_size
        
        # Dropout (p = 0.3) khớp với sơ đồ kiến trúc
        self.dropout = nn.Dropout(0.3)
        
        # Two heads
        self.sentiment_head = nn.Linear(hidden_size, num_sentiment)
        self.emotion_head = nn.Linear(hidden_size, num_emotion)
        
    def forward(self, input_ids, attention_mask=None):
        outputs = self.bert(input_ids=input_ids, attention_mask=attention_mask)
        # Use CLS / <s> token representation
        cls_output = outputs.last_hidden_state[:, 0, :]
        
        # Áp dụng Dropout trước hai đầu phân loại
        cls_output = self.dropout(cls_output)
        
        logits_sentiment = self.sentiment_head(cls_output)
        logits_emotion = self.emotion_head(cls_output)
        
        return logits_sentiment, logits_emotion

def load_data():
    print("[1/5] Đọc dữ liệu...")
    with open(BERT_DATA_JSON, 'r', encoding='utf-8') as f:
        raw = json.load(f)

    sentences = [item['sentence'] for item in raw['data']]
    sentiments = [SENTIMENT_MAP[item['sentiment']] for item in raw['data']]
    emotions = [EMOTION_MAP[item['emotion']] for item in raw['data']]

    print(f"  Tổng: {len(sentences)} câu")
    return sentences, sentiments, emotions

def tokenize_data(sentences, tokenizer):
    print("[2/5] Token hóa dữ liệu...")
    encodings = tokenizer(
        sentences,
        return_tensors='pt',
        padding=True,
        truncation=True,
        max_length=MAX_LENGTH
    )
    return encodings

def create_dataloaders(encodings, sentiments, emotions):
    print("[3/5] Chia Train/Validation/Test (80/10/10, stratify)...")

    import numpy as np
    labels_sent = sentiments  # dùng để stratify

    indices = list(range(len(sentiments)))

    # Bước 1: tách 80% train và 20% tạm (val+test)
    train_idx, temp_idx = train_test_split(
        indices, train_size=TRAIN_SPLIT, random_state=42,
        stratify=[sentiments[i] for i in indices]
    )

    # Bước 2: từ 20% tạm, chia đôi → 10% val, 10% test
    val_idx, test_idx = train_test_split(
        temp_idx, test_size=0.5, random_state=42,
        stratify=[sentiments[i] for i in temp_idx]
    )

    print(f"  Train: {len(train_idx)} | Val: {len(val_idx)} | Test: {len(test_idx)} mẫu")

    # Lưu test indices ra file để evaluate.py dùng lại cùng split
    import json, os
    split_path = os.path.join(os.path.dirname(BERT_MODEL_DIR), 'test_indices.json')
    os.makedirs(os.path.dirname(split_path), exist_ok=True)
    with open(split_path, 'w') as f:
        json.dump(test_idx, f)
    print(f"  Đã lưu test indices → {split_path}")

    def make_loader(idx, sampler_cls):
        ds = TensorDataset(
            encodings['input_ids'][idx],
            encodings['attention_mask'][idx],
            torch.tensor(sentiments)[idx],
            torch.tensor(emotions)[idx]
        )
        return DataLoader(ds, sampler=sampler_cls(ds), batch_size=BATCH_SIZE)

    train_loader = make_loader(train_idx, RandomSampler)
    val_loader   = make_loader(val_idx,   SequentialSampler)

    return train_loader, val_loader

def plot_training_history(history):
    print("\n[6/6] Đang tạo biểu đồ đánh giá (Accuracy, Loss)...")
    epochs = range(1, len(history['train_loss']) + 1)
    
    plt.figure(figsize=(15, 5))
    
    # Plot Loss
    plt.subplot(1, 3, 1)
    plt.plot(epochs, history['train_loss'], 'b-', label='Train Loss')
    plt.plot(epochs, history['val_loss'], 'r-', label='Val Loss')
    plt.title('Loss (Train vs Val)')
    plt.xlabel('Epochs')
    plt.ylabel('Loss')
    plt.legend()
    
    # Plot Sentiment Accuracy
    plt.subplot(1, 3, 2)
    plt.plot(epochs, history['train_sent_acc'], 'b-', label='Train Sent Acc')
    plt.plot(epochs, history['val_sent_acc'], 'r-', label='Val Sent Acc')
    plt.title('Sentiment Accuracy')
    plt.xlabel('Epochs')
    plt.ylabel('Accuracy')
    plt.legend()
    
    # Plot Emotion Accuracy
    plt.subplot(1, 3, 3)
    plt.plot(epochs, history['train_emo_acc'], 'b-', label='Train Emo Acc')
    plt.plot(epochs, history['val_emo_acc'], 'r-', label='Val Emo Acc')
    plt.title('Emotion Accuracy')
    plt.xlabel('Epochs')
    plt.ylabel('Accuracy')
    plt.legend()
    
    plt.tight_layout()
    save_dir = os.path.join(BASE_DIR, 'img_graph')
    os.makedirs(save_dir, exist_ok=True)
    plot_path = os.path.join(save_dir, 'training_history.png')
    plt.savefig(plot_path)
    plt.close()
    print(f"Biểu đồ đã được lưu tại: {plot_path}")

def train_model():
    print("=" * 60)
    print("BERT MULTI-TASK TRAINER (SENTIMENT & EMOTION)")
    print("=" * 60)

    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    print(f"\nDevice: {device}")

    sentences, sentiments, emotions = load_data()
    # Load tokenizer từ local (đã lưu sau lần train đầu tiên)
    local_tok = BERT_MODEL_DIR if os.path.isdir(BERT_MODEL_DIR) else BERT_MODEL_NAME
    tokenizer = AutoTokenizer.from_pretrained(local_tok, local_files_only=os.path.isdir(BERT_MODEL_DIR))
    encodings = tokenize_data(sentences, tokenizer)
    train_loader, val_loader = create_dataloaders(encodings, sentiments, emotions)

    print("[4/5] Tạo mô hình BERT Multi-task...")
    model = MultiTaskBertModel(BERT_MODEL_NAME, NUM_SENTIMENT, NUM_EMOTION)
    model.to(device)

    optimizer = AdamW(model.parameters(), lr=LEARNING_RATE, weight_decay=0.01)
    total_steps = len(train_loader) * EPOCHS
    scheduler = get_linear_schedule_with_warmup(
        optimizer, num_warmup_steps=int(0.1 * total_steps), num_training_steps=total_steps
    )
    
    loss_fn = nn.CrossEntropyLoss()

    print(f"\n[5/5] Bắt đầu huấn luyện ({EPOCHS} epochs)...")
    history = {'train_loss': [], 'val_loss': [], 'train_sent_acc': [], 'val_sent_acc': [], 'train_emo_acc': [], 'val_emo_acc': []}
    best_val_loss = float('inf')
    patience_counter = 0
    start_time = time.time()

    for epoch in range(EPOCHS):
        # === TRAIN ===
        model.train()
        total_loss = 0
        train_preds_sent, train_preds_emo = [], []
        train_labels_sent, train_labels_emo = [], []
        iterator = tqdm(train_loader, desc=f"Epoch {epoch+1}/{EPOCHS} [Train]") if HAS_TQDM else train_loader

        for batch in iterator:
            input_ids, attention_mask, labels_sent, labels_emo = [b.to(device) for b in batch]
            
            optimizer.zero_grad()
            logits_sent, logits_emo = model(input_ids, attention_mask=attention_mask)
            
            loss_sent = loss_fn(logits_sent, labels_sent)
            loss_emo = loss_fn(logits_emo, labels_emo)
            loss = loss_sent + loss_emo
            
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            scheduler.step()
            
            total_loss += loss.item()
            
            with torch.no_grad():
                preds_sent = torch.argmax(logits_sent, dim=1)
                preds_emo = torch.argmax(logits_emo, dim=1)
                train_preds_sent.extend(preds_sent.cpu().numpy())
                train_preds_emo.extend(preds_emo.cpu().numpy())
                train_labels_sent.extend(labels_sent.cpu().numpy())
                train_labels_emo.extend(labels_emo.cpu().numpy())

        train_loss = total_loss / len(train_loader)
        train_acc_sent = accuracy_score(train_labels_sent, train_preds_sent)
        train_acc_emo = accuracy_score(train_labels_emo, train_preds_emo)

        # === VALIDATE ===
        model.eval()
        val_loss = 0
        val_preds_sent, val_preds_emo = [], []
        val_labels_sent, val_labels_emo = [], []

        with torch.no_grad():
            for batch in val_loader:
                input_ids, attention_mask, labels_sent, labels_emo = [b.to(device) for b in batch]
                logits_sent, logits_emo = model(input_ids, attention_mask=attention_mask)
                
                loss_sent = loss_fn(logits_sent, labels_sent)
                loss_emo = loss_fn(logits_emo, labels_emo)
                val_loss += (loss_sent + loss_emo).item()
                
                preds_sent = torch.argmax(logits_sent, dim=1)
                preds_emo = torch.argmax(logits_emo, dim=1)
                
                val_preds_sent.extend(preds_sent.cpu().numpy())
                val_preds_emo.extend(preds_emo.cpu().numpy())
                val_labels_sent.extend(labels_sent.cpu().numpy())
                val_labels_emo.extend(labels_emo.cpu().numpy())

        val_loss = val_loss / len(val_loader)
        acc_sent = accuracy_score(val_labels_sent, val_preds_sent)
        acc_emo = accuracy_score(val_labels_emo, val_preds_emo)

        history['train_loss'].append(train_loss)
        history['val_loss'].append(val_loss)
        history['train_sent_acc'].append(train_acc_sent)
        history['val_sent_acc'].append(acc_sent)
        history['train_emo_acc'].append(train_acc_emo)
        history['val_emo_acc'].append(acc_emo)

        status = ""
        if val_loss < best_val_loss:
            best_val_loss = val_loss
            patience_counter = 0
            os.makedirs(BERT_MODEL_DIR, exist_ok=True)
            # Save state dict since it's a custom model
            torch.save(model.state_dict(), os.path.join(BERT_MODEL_DIR, 'pytorch_model.bin'))
            model.bert.config.save_pretrained(BERT_MODEL_DIR)
            tokenizer.save_pretrained(BERT_MODEL_DIR)
            status = " ★ BEST → Saved!"
        else:
            patience_counter += 1
            if patience_counter >= EARLY_STOPPING_PATIENCE:
                print(f"\n  ⛔ Early stopping at epoch {epoch+1}.")
                break

        print(f"  Epoch {epoch+1}: loss={train_loss:.4f} | val_loss={val_loss:.4f} "
              f"val_sent_acc={acc_sent:.4f} val_emo_acc={acc_emo:.4f}{status}")

    elapsed = time.time() - start_time
    os.makedirs(os.path.dirname(TRAINING_HISTORY), exist_ok=True)
    with open(TRAINING_HISTORY, 'w') as f:
        json.dump(history, f, indent=2)

    print("\n" + "=" * 60)
    print("HOÀN TẤT HUẤN LUYỆN")
    print(f"  Best Val Loss: {best_val_loss:.4f}")
    print(f"  Thời gian: {elapsed/60:.1f} phút")
    print("=" * 60)
    
    plot_training_history(history)

if __name__ == '__main__':
    train_model()
