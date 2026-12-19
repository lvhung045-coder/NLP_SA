import os

# Base directory = thư mục nc/
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# === PATHS ===
DATA_DIR = os.path.join(BASE_DIR, 'Data')
INTENT_DIR = os.path.join(DATA_DIR, 'intent')
ORIGINAL_JSON = os.path.join(INTENT_DIR, 'dataset_vi_20000_raw.json')
BERT_DATA_JSON = os.path.join(INTENT_DIR, 'dataset_vi_20000.json')

# Model output
DOTA_DIR = os.path.join(BASE_DIR, 'DOTA')
BERT_MODEL_DIR = os.path.join(DOTA_DIR, 'Model', 'BertSentiment')
TRAINING_HISTORY = os.path.join(DOTA_DIR, 'Model', 'training_history.json')

# === BERT CONFIG ===
# BERT_MODEL_NAME = 'distilbert-base-uncased-finetuned-sst-2-english'
BERT_MODEL_NAME = 'vinai/phobert-base'
MAX_LENGTH = 128
BATCH_SIZE = 16
EPOCHS = 40
LEARNING_RATE = 2e-5
TRAIN_SPLIT = 0.8   # 80% train (4.000 mẫu)
VAL_SPLIT   = 0.1   # 10% validation (500 mẫu)
TEST_SPLIT  = 0.1   # 10% test độc lập (500 mẫu)
EARLY_STOPPING_PATIENCE = 10  # Dung neu val_loss khong giam sau 10 epoch

# === LABELS ===
SENTIMENT_MAP = {
    'rất tiêu cực': 0,
    'tiêu cực': 1,
    'trung tính': 2,
    'tích cực': 3,
    'rất tích cực': 4
}
REVERSE_SENTIMENT_MAP = {v: k for k, v in SENTIMENT_MAP.items()}
NUM_SENTIMENT = len(SENTIMENT_MAP)

EMOTION_MAP = {
    'hạnh phúc': 0,
    'buồn bã': 1,
    'sợ hãi': 2,
    'tức giận': 3,
    'ngạc nhiên': 4
}
REVERSE_EMOTION_MAP = {v: k for k, v in EMOTION_MAP.items()}
NUM_EMOTION = len(EMOTION_MAP)

# === RESPONSES (Tiếng Việt) ===
RESPONSE_MAP = {
    'rất tiêu cực': 'Chúng tôi vô cùng xin lỗi vì trải nghiệm tệ của bạn. Chúng tôi sẽ khắc phục ngay!',
    'tiêu cực': 'Xin lỗi vì bạn cảm thấy như vậy. Chúng tôi sẽ cố gắng cải thiện!',
    'trung tính': 'Cảm ơn bạn đã chia sẻ phản hồi. Chúng tôi trân trọng ý kiến của bạn!',
    'tích cực': 'Thật vui khi biết bạn hài lòng! Chúng tôi sẽ tiếp tục duy trì chất lượng!',
    'rất tích cực': 'Tuyệt vời! Cảm ơn bạn rất nhiều! Chúng tôi rất vui mừng khi bạn hài lòng!'
}
