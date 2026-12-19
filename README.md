# PhoBERT Analytics — Hệ thống Phân tích Sắc thái & Cảm xúc Phản hồi Khách hàng Đa Cửa Hàng

![Python](https://img.shields.io/badge/Python-3.13%2B-blue?logo=python)
![PyTorch](https://img.shields.io/badge/PyTorch-2.6%20(CUDA%2012.4)-ee4c2c?logo=pytorch)
![Transformers](https://img.shields.io/badge/HuggingFace-Transformers%205.8-yellow?logo=huggingface)
![FastAPI](https://img.shields.io/badge/Backend-FastAPI-009688?logo=fastapi)
![SQLite](https://img.shields.io/badge/Database-SQLite%20WAL-003b57?logo=sqlite)
![Model](https://img.shields.io/badge/Backbone-PhoBERT--base%20(MTL)-green)

Ứng dụng Web đa cửa hàng (**Multi-Tenant**) hỗ trợ **Chủ shop** và **Nhân viên CSKH** phân tích hàng loạt bình luận/đánh giá tiếng Việt bằng mô hình **PhoBERT Multi-Task Learning** (`vinai/phobert-base`), tự động phát hiện mâu thuẫn số sao (**"Lệch sao"**), xếp hạng mức ưu tiên xử lý, lưu trữ lịch sử phiên vào **SQLite** theo từng cửa hàng và tích hợp **Google Gemini API** để phân tích nguyên nhân gốc rễ và đề xuất giải pháp vận hành.

---

## ✨ Tính năng nổi bật

- **Phân tích đa nhiệm PhoBERT MTL (135M tham số):** Dự đoán đồng thời 2 đầu ra song song cho mỗi đánh giá kèm độ tin cậy softmax:
  - **5 mức Sắc thái:** `Rất tiêu cực`, `Tiêu cực`, `Trung tính`, `Tích cực`, `Rất tích cực`.
  - **5 nhóm Cảm xúc:** `Hạnh phúc`, `Buồn bã`, `Sợ hãi`, `Tức giận`, `Ngạc nhiên`.
- **Tiền xử lý tiếng Việt & Kiểm tra biên dữ liệu:**
  - Tách từ tiếng Việt bằng `PyVi (ViTokenizer)`, chuẩn hóa teencode/viết tắt và 3 chế độ xử lý emoji (`đổi nhãn chữ`, `giữ nguyên`, `xóa`).
  - Tự động nhận diện và tách riêng dòng không đủ nội dung, dòng chỉ có số sao và câu **ngoài phạm vi đánh giá (OOD)**, kèm cảnh báo độ tin cậy thấp theo ngưỡng cấu hình.
- **Nghiệp vụ CSKH thông minh:**
  - Phân loại đa nhãn chủ đề theo từ khóa ngành hàng (*Chất lượng, Giao hàng, Đóng gói, Giá cả, CSKH, Đúng mô tả...*).
  - Phát hiện **Lệch sao** (ví dụ chấm 5 sao nhưng chê/mỉa mai) và tính điểm ưu tiên (`Khẩn cấp`, `Cao`, `Trung bình`, `Thấp`).
  - Sinh gợi ý câu trả lời theo giọng điệu (*Thân thiện / Trang trọng*), chỉnh sửa trực tiếp, sao chép nhanh (chủ động không tự gửi), phân công người phụ trách và ghi chú nội bộ CSKH.
- **Kiến trúc Đa cửa hàng (Multi-Tenant) & Lưu trữ bền vững (SQLite):**
  - Đăng ký cửa hàng (`owner`), tham gia cửa hàng bằng mã mời (`staff`), đăng nhập/đăng xuất/đổi mật khẩu (`scrypt` + cookie `HttpOnly`).
  - Phân quyền **Chủ shop** (quản lý nhân viên, cấu hình, API key, giải pháp toàn shop, xóa phiên) và **Nhân viên CSKH** (phân tích, lọc, nhận ca, trả lời, ghi chú, đánh dấu đã xử lý kèm lưu vết).
  - Cô lập hoàn toàn dữ liệu theo `shop_id`; lưu lịch sử các phiên phân tích cũ và điều phối hàng đợi suy luận AI tuần tự (`Inference Queue`) tránh tràn VRAM.
- **Thống kê, Kiểm chứng & Xuất báo cáo:**
  - 4 chỉ số KPI và biểu đồ SVG (*Tổng quan Sắc thái/Cảm xúc/Chủ đề/Từ khóa* và *Xu hướng Thời gian/Sản phẩm*).
  - Ma trận đối chiếu tự động `Số sao ↔ Sắc thái` và kiểm chứng trên tệp gán nhãn tay (`Accuracy`, `Classification Report`, `Confusion Matrix`).
  - Hỗ trợ đọc `.csv`, `.txt`, `.xlsx`/`.xlsm` (tự gợi ý ánh xạ cột) và xuất báo cáo `.csv` (UTF-8 BOM) / `.xlsx` nhiều sheet.
- **Tích hợp Google Gemini AI:** Tư vấn nguyên nhân gốc rễ + hành động nội bộ cho từng ca hoặc lập kế hoạch giải pháp + checklist cho toàn cửa hàng (lưu lịch sử báo cáo, mã hóa API key riêng từng shop, tự động thử lại và chuyển model dự phòng khi quá tải `503`).

---

## 📊 Kết quả thực nghiệm

Mô hình `MultiTaskBertModel` được huấn luyện trên **20.000 mẫu câu tiếng Việt** gán nhãn kép (`SA/Data/intent/dataset_vi_20000.json`), chia phân tầng theo tỷ lệ **80% Train (16.000) / 10% Validation (2.000) / 10% Test (2.000)** (`random_state=42`, `MAX_LENGTH=128`, `BATCH_SIZE=16`, AdamW `lr=2e-5`).

Đánh giá trên **2.000 mẫu Test độc lập** bằng GPU **NVIDIA GeForce RTX 3050 Laptop (4 GB VRAM, CUDA 12.4)**:

| Tác vụ | Số lớp | Accuracy (Test) | Macro F1 (Test) | Ghi chú |
| :--- | :---: | :---: | :---: | :--- |
| **Phân loại Sắc thái (Sentiment)** | 5 | **99,50%** | **99,49%** | Không có lỗi nhầm ngược cực |
| **Phân loại Cảm xúc (Emotion)** | 5 | **99,60%** | **99,64%** | Best checkpoint tại Epoch 8 (`val_loss = 0.0231`) |
| **Đúng đồng thời cả 2 nhãn** | 5 × 5 | **99,35%** | — | 1.987 / 2.000 mẫu Test |

- **Hiệu năng pipeline toàn trình** (*chuẩn hóa → tách từ PyVi → PhoBERT → hậu xử lý*): đạt khoảng **180 – 230 câu/giây** (~4,37s cho 1.000 câu; ~22,15s cho 5.000 câu), sử dụng đỉnh ~551 MB VRAM.
- *Lưu ý khách quan:* Độ chính xác ~99,5% phản ánh hiệu năng trên dữ liệu cùng phân phối từ `data_builder.py`; với bình luận thực tế đa dạng trên sàn TMĐT, hệ thống bổ sung thêm bộ nhận diện OOD, cảnh báo tin cậy thấp và tính năng kiểm chứng nhãn tay để đánh giá sát thực tế.

![Biểu đồ quá trình huấn luyện](SA/img_graph/training_history.png)

### Thiết kế Cơ sở dữ liệu (SQLite — 7 bảng lõi)

![Sơ đồ CSDL PhoBERT Analytics](SA/img_graph/erd_tong_quan_7_bang.png)

---

## 📂 Cấu trúc thư mục

```text
├── .gitattributes                         # Theo dõi tệp trọng số lớn bằng Git LFS
├── .gitignore                             # Bỏ qua key, CSDL, cache (xem mục "Tệp không có trong repo")
├── README.md
└── SA/
    ├── Code/
    │   ├── web_app.py                     # Backend FastAPI (Multi-Tenant, Auth, Queue, API)
    │   ├── GUI.py                         # Giao diện Desktop Tkinter (tùy chọn cục bộ)
    │   ├── Model/                         # Mô hình Keras đời đầu (.h5, history.pkl), không dùng cho bản web
    │   └── web_ui/
    │       ├── index.html                 # Giao diện Web (Auth, Bảng CSKH, Biểu đồ, Kiểm chứng, Gemini)
    │       ├── style.css
    │       └── app.js                     # Tương tác SPA & vẽ biểu đồ SVG
    ├── Data/
    │   ├── intent/
    │   │   ├── dataset_vi_20000_raw.json  # Dữ liệu thô 20.000 mẫu
    │   │   └── dataset_vi_20000.json      # Dữ liệu đã tách từ chuẩn hóa
    │   └── topics_config.json             # Từ khóa chủ đề mặc định theo ngành
    ├── DOTA/
    │   ├── config.py                      # Đường dẫn, siêu tham số, bảng nhãn
    │   ├── database.py                    # SQLite (7 bảng) & mã hóa API key
    │   ├── auth.py                        # Băm mật khẩu scrypt, phiên đăng nhập, phân quyền RBAC
    │   ├── normalize.py                   # Chuẩn hóa tiếng Việt, teencode, emoji, phát hiện OOD
    │   ├── topics.py                      # Phân loại chủ đề theo từng shop
    │   ├── analytics.py                   # Lệch sao, điểm ưu tiên, gợi ý trả lời, thống kê, xuất file
    │   ├── gemini_advisor.py              # Kết nối Google Gemini REST API & fallback model
    │   ├── data_builder.py                # Tạo & làm sạch dữ liệu 20.000 mẫu
    │   ├── train_bert.py                  # Kiến trúc MultiTaskBertModel & huấn luyện
    │   ├── evaluate.py                    # Đánh giá mô hình trên tập Test độc lập
    │   ├── predict_bert.py                # Lõi suy luận BertPredictor (đơn câu & theo lô)
    │   ├── interactive_test.py            # Kiểm thử nhanh qua Terminal
    │   └── Model/
    │       ├── BertSentiment/             # Trọng số mô hình (model.safetensors, Git LFS) & Tokenizer
    │       ├── training_history.json
    │       └── test_indices.json
    ├── Graph_minitab/                     # Tệp Minitab dùng cho báo cáo
    ├── images/                            # Ảnh/biểu tượng giao diện Desktop
    ├── img_graph/                         # Biểu đồ huấn luyện & sơ đồ CSDL
    ├── Bao_cao_Du_an_BERT.md              # Báo cáo dự án
    ├── Train_PhoBERT_Colab.ipynb          # Notebook huấn luyện trên Google Colab
    ├── check_intents.py                   # Script kiểm tra dữ liệu nhãn
    └── requiments.txt                     # Danh sách thư viện cơ bản
```

---

## 🔒 Tệp không có trong repo

Vì lý do bảo mật và dung lượng, các tệp sau được liệt kê trong `.gitignore` nên **không** có trên GitHub:

| Tệp | Lý do | Cách có được |
| :--- | :--- | :--- |
| `SA/Data/gemini_config.json` | Chứa Gemini API Key | Không cần tạo thủ công: nhập key trong mục **Cấu hình** của giao diện Web (Chủ shop), hoặc đặt biến môi trường `GEMINI_API_KEY` |
| `SA/Data/.server_secret` | Khóa bí mật cục bộ của máy chủ | Tạo riêng trên từng máy, không chia sẻ |
| `SA/Data/phobert_analytics.db`, `*.db.sql` | CSDL chứa dữ liệu thật của người dùng | Được tạo cục bộ khi chạy ứng dụng và đăng ký cửa hàng |
| `__pycache__/`, `*.pyc`, `.idea/` | Tệp sinh tự động | Tự sinh khi chạy |

> **Không bao giờ commit API Key hoặc tệp CSDL lên GitHub.** Nếu lỡ lộ key, hãy thu hồi và tạo key mới trong Google AI Studio.

---

## ⚙️ Cài đặt môi trường

### 1. Clone repository (kèm Git LFS để tải trọng số mô hình)
Tệp trọng số mô hình (`model.safetensors`, ~515 MB) được lưu qua [Git LFS](https://git-lfs.com/), hãy cài Git LFS trước khi clone:

```bash
git lfs install
git clone https://github.com/lvhung045-coder/NLP_SA.git
cd NLP_SA/SA
```

> **Lưu ý:** Không tải bằng nút *Download ZIP* của GitHub, vì ZIP chỉ chứa tệp con trỏ LFS nhỏ chứ không phải mô hình thật. Gói miễn phí của GitHub LFS giới hạn 1 GB băng thông mỗi tháng, nên nếu clone quá nhiều lần có thể tạm thời không tải được mô hình.

### 2. Tạo môi trường ảo & cài đặt thư viện
```powershell
python -m venv .venv
# Kích hoạt môi trường ảo (Windows PowerShell):
.\.venv\Scripts\Activate.ps1

# Cài đặt thư viện AI cơ bản và các gói phục vụ Web / Xử lý dữ liệu:
pip install -r requiments.txt
pip install fastapi uvicorn[standard] python-multipart pandas openpyxl scikit-learn matplotlib httpx pyvi
```

---

## 🚀 Hướng dẫn sử dụng

*(Đảm bảo đang đứng tại thư mục `SA/`)*

### 1. Khởi chạy ứng dụng Web (khuyến nghị)
```powershell
python Code/web_app.py
```
- Mở trình duyệt tại `http://127.0.0.1:8000`.
- Lần đầu sử dụng, chọn tab **Tạo cửa hàng mới** để tạo shop và tài khoản **Chủ shop** (nhận mã mời để nhân viên CSKH tham gia).
- Để dùng tính năng **Giải pháp Gemini AI**, Chủ shop vào mục **Cấu hình** trên giao diện để nhập `Gemini API Key` riêng của cửa hàng (hoặc đặt biến môi trường `GEMINI_API_KEY`).

### 2. Chạy giao diện Desktop (Tkinter — tùy chọn)
```powershell
python Code/GUI.py
```

### 3. Kiểm thử nhanh qua Terminal
```powershell
python DOTA/interactive_test.py
```

### 4. Huấn luyện & đánh giá lại mô hình (tùy chọn)
```powershell
# Bước 1: Chuẩn hóa dữ liệu
python DOTA/data_builder.py

# Bước 2: Huấn luyện mô hình PhoBERT Multi-Task
python DOTA/train_bert.py

# Bước 3: Đánh giá trên 2.000 mẫu Test độc lập
python DOTA/evaluate.py
```

---

## 👤 Tác giả

- **Lý Việt Hùng** — [@lvhung045-coder](https://github.com/lvhung045-coder)
