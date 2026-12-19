# Kế hoạch nâng cấp PhoBERT Analytics — Phương án B (Đa doanh nghiệp & 2 Vai trò thật) — Bản hoàn chỉnh

> **Mục tiêu:** Chuyển đổi [PhoBERT Analytics](./Code/web_app.py) từ công cụ chạy đơn người dùng (lưu tạm trong RAM) sang hệ thống **Web đa doanh nghiệp (Multi-Tenant)** có **CSDL lưu lịch sử lâu dài**, **tài khoản & phân quyền thực tế (Chủ shop / Nhân viên CSKH)** và **hàng đợi suy luận an toàn** cho nhiều cửa hàng dùng chung, **dùng được cả với người không chuyên về ngành hàng lẫn công nghệ AI**.

---

## 1. Lựa chọn công nghệ & Tối ưu vận hành

Phần lớn dùng thư viện chuẩn của Python; **chỉ thêm đúng 1 thư viện** (`cryptography`) để mã hóa API key đúng chuẩn.

### 1.1. CSDL SQLite tối ưu đa luồng
Dùng `sqlite3` (có sẵn trong Python), tệp `SA/Data/phobert_analytics.db`. **Mỗi request/thread dùng một connection riêng**, mọi connection thiết lập bắt buộc:
- `PRAGMA journal_mode = WAL;` (đọc/ghi song song ổn định).
- `PRAGMA busy_timeout = 5000;` (tránh lỗi `database is locked` khi worker AI đang ghi lô lớn).
- `PRAGMA foreign_keys = ON;` kết hợp `ON DELETE CASCADE` cho khóa ngoại `session_id` để tự dọn dữ liệu con khi xóa phiên.
- Ghi hàng loạt kết quả (`REVIEWS`) bằng `cursor.executemany(...)` trong transaction, **theo từng lô `batch_size`** (xem mục 4 – Hàng đợi).
- Bảng `schema_version` (1 dòng) + hàm `migrate()` chạy khi khởi động để nâng cấp schema về sau mà không mất dữ liệu.

*(Có thể nâng cấp sang PostgreSQL sau này mà không đổi cấu trúc bảng.)*

### 1.2. Mật khẩu & Vòng đời phiên đăng nhập
- Mật khẩu băm bằng `hashlib.scrypt` (`n=2**14, r=8, p=1`) + salt ngẫu nhiên 16 byte, lưu dạng `scrypt$n$r$p$salt$hash`, so sánh bằng `hmac.compare_digest`.
- Token phiên `secrets.token_urlsafe(32)`, **chỉ lưu SHA-256 hash** trong `AUTH_SESSIONS`, hạn sống **7 ngày** (`expires_at`), tự dọn bản ghi hết hạn mỗi lần đăng nhập.
- Cookie: `HttpOnly`, `SameSite=Lax`. **Cờ `Secure` không ép buộc** khi chạy HTTP nội bộ/LAN (để trình duyệt không chặn cookie); bật tự động khi chạy sau HTTPS (`X-Forwarded-Proto: https`) hoặc qua biến môi trường `PHOBERT_COOKIE_SECURE=1`.
- **Chống CSRF:** khi đăng nhập, server cấp `csrf_token` (lưu trong `AUTH_SESSIONS`, trả qua `GET /api/auth/me`); mọi `POST/PATCH/DELETE` (trừ `login`, `register_*`) phải gửi header `X-CSRF-Token` khớp. Đồng thời kiểm tra `Origin`/`Referer` cùng host nếu có.
- **Giới hạn thử sai (`LOGIN_ATTEMPTS`):**
  - Đăng nhập sai 5 lần trong 15 phút (theo `username + IP`) → khóa tạm 15 phút.
  - Đăng ký nhân viên qua `invite_code` sai/hết hạn 5 lần trong 15 phút **theo `IP` độc lập** (ghi `username = '__invite_probe__'`) → chặn hành vi đổi `username` ngẫu nhiên để dò mã mời trên cùng một máy. Thông báo lỗi chung, không lộ tài khoản/mã có tồn tại hay không.
- **Chính sách:** mật khẩu tối thiểu 8 ký tự; `username` 3–32 ký tự (chữ thường, số, `_`), chuẩn hóa chữ thường, **duy nhất toàn hệ thống**.

### 1.3. Bảo vệ Gemini API Key của từng shop
- Mã hóa đối xứng xác thực bằng **`cryptography.fernet.Fernet`** (AES-128-CBC + HMAC), khóa lấy từ `SA/Data/.server_secret` (tự sinh lần chạy đầu, quyền `600`, đưa vào `.gitignore`).
- **Cần cài:** `pip install cryptography`.
- API chỉ trả key dạng che (`AIza…xxxx`); không bao giờ trả key đầy đủ, không ghi vào log.

### 1.4. Bảo mật request & giao diện
- Header an toàn: `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: same-origin`.
- Giao diện hiển thị nội dung đánh giá bằng `textContent`/escape, **không dùng `innerHTML`** với dữ liệu khách hàng (chống XSS).
- Giới hạn tệp tải lên (tối đa 10 MB) và số dòng theo `max_rows` của shop; tệp lưu ở `SA/Data/uploads/<shop_id>/` với tên ngẫu nhiên.

---

## 2. Thiết kế Cơ sở dữ liệu: 7 bảng lõi + 2 bảng phụ trợ (`SA/DOTA/database.py`)

```mermaid
erDiagram
    SHOPS ||--o{ USERS : "có"
    SHOPS ||--|| SHOP_CONFIGS : "sở hữu"
    SHOPS ||--o{ ANALYSIS_SESSIONS : "lưu"
    SHOPS ||--o{ GEMINI_USAGE_LOG : "ghi log"
    USERS ||--o{ AUTH_SESSIONS : "đăng nhập"
    USERS ||--o{ ANALYSIS_SESSIONS : "tạo"
    USERS ||--o{ GEMINI_USAGE_LOG : "gọi"
    ANALYSIS_SESSIONS ||--o{ REVIEWS : "chứa"
    ANALYSIS_SESSIONS ||--o{ GEMINI_REPORTS : "tổng hợp"

    SHOPS {
        int id PK
        text name
        text industry
        text invite_code UK
        text invite_expires_at
        text created_at
    }
    SHOP_CONFIGS {
        int shop_id PK,FK
        text display_shop_name
        text industry_template
        text shop_policy_text
        float low_conf_threshold
        text emoji_mode
        int max_rows
        int batch_size
        text topics_json
        text gemini_api_key_enc
        text gemini_model
        int staff_daily_gemini_limit
        int staff_can_export
    }
    USERS {
        int id PK
        int shop_id FK
        text username UK
        text full_name
        text password_hash
        text role "owner | staff"
        int is_active
        int onboarded
        text created_at
        text last_login_at
    }
    AUTH_SESSIONS {
        int id PK
        int user_id FK
        text token_hash UK
        text csrf_token
        text expires_at
        text created_at
        text last_seen_at
    }
    ANALYSIS_SESSIONS {
        int id PK
        int shop_id FK
        int created_by FK
        text title
        text source_type "direct | file | demo"
        text source_name
        int total_rows
        text status "running | completed | stopped | failed | interrupted"
        text created_at
    }
    REVIEWS {
        int id PK
        int session_id FK
        int shop_id FK
        int stt
        text text
        text cleaned_text
        int star
        text review_date
        text product_name
        text row_type "normal | ood | star_only | empty_content"
        text sentiment
        float sent_conf
        text emotion
        float emo_conf
        int low_confidence
        text topics_json
        text star_mismatch
        int urgency_score
        text urgency_level "critical | high | medium | low"
        text sentiment_corrected
        text emotion_corrected
        text topics_corrected_json
        int corrected_by FK
        text corrected_at
        text reply
        text reply_status "draft | approved"
        int reply_approved_by FK
        text reply_approved_at
        text gemini_advice_json
        int processed
        int assigned_to FK
        int handled_by FK
        text handled_at
        text internal_note
    }
    GEMINI_REPORTS {
        int id PK
        int session_id FK
        int shop_id FK
        int created_by FK
        text model_used
        text status "ok | error"
        text error_message
        text report_json
        text created_at
    }
    LOGIN_ATTEMPTS {
        int id PK
        text username
        text ip
        int success
        text created_at
    }
    GEMINI_USAGE_LOG {
        int id PK
        int shop_id FK
        int user_id FK
        text kind "single | shop"
        text model_used
        text status "ok | error"
        text created_at
    }
```

> **7 bảng lõi:** `SHOPS`, `SHOP_CONFIGS`, `USERS`, `AUTH_SESSIONS`, `ANALYSIS_SESSIONS`, `REVIEWS`, `GEMINI_REPORTS`.
> **2 bảng phụ trợ:** `LOGIN_ATTEMPTS` (giới hạn thử sai theo username/IP), `GEMINI_USAGE_LOG` (theo dõi lượt gọi Gemini thành công theo ngày). Trạng thái job nằm trong RAM của hàng đợi, không cần bảng riêng.

> **Ghi chú thiết kế bảng `REVIEWS`:** Lưu đầy đủ siêu dữ liệu (`review_date`, `product_name`), phân loại dòng (`row_type`), độ tin cậy Softmax (`sent_conf`, `emo_conf`, `low_confidence`), chủ đề (`topics_json`), trạng thái lệch sao (`star_mismatch`) và 4 mức khẩn cấp (`critical | high | medium | low`) để mở lại phiên cũ vẫn dựng lại nguyên vẹn biểu đồ xu hướng, top sản phẩm tiêu cực và bộ lọc đa tiêu chí.
> **Tách biệt nhãn gốc của AI và nhãn do người sửa** (`sentiment` / `sentiment_corrected`, `emotion` / `emotion_corrected`, `topics_json` / `topics_corrected_json`): không ghi đè kết quả gốc của PhoBERT, nên vẫn đo được độ chính xác của mô hình. Mọi truy vấn thống kê/biểu đồ/xuất tệp dùng `COALESCE(<nhãn_sửa>, <nhãn_AI>)`.

### 2.1. Ràng buộc & Index

```sql
-- CHECK
-- users.role                IN ('owner','staff')
-- reviews.processed         IN (0,1)
-- reviews.reply_status      IN ('draft','approved')
-- reviews.urgency_level     IN ('critical','high','medium','low')
-- analysis_sessions.status  IN ('running','completed','stopped','failed','interrupted')
-- gemini_usage_log.status   IN ('ok','error')

CREATE INDEX idx_users_shop            ON users(shop_id);
CREATE INDEX idx_auth_user             ON auth_sessions(user_id);
CREATE INDEX idx_auth_expires          ON auth_sessions(expires_at);
CREATE INDEX idx_sessions_shop_created ON analysis_sessions(shop_id, created_at DESC);
CREATE INDEX idx_reviews_session       ON reviews(session_id, stt);
CREATE INDEX idx_reviews_shop_proc     ON reviews(shop_id, processed);
CREATE INDEX idx_reviews_assigned      ON reviews(assigned_to);
CREATE INDEX idx_reports_session       ON gemini_reports(session_id, created_at DESC);
CREATE INDEX idx_usage_user_day        ON gemini_usage_log(user_id, status, created_at);
CREATE INDEX idx_login_attempts        ON login_attempts(username, ip, created_at);
```

### 2.2. Quy tắc toàn vẹn
- `reviews.shop_id` giữ để lọc nhanh, nhưng **luôn gán từ `analysis_sessions.shop_id` khi chèn**, không nhận từ client.
- Xóa `analysis_sessions` → `ON DELETE CASCADE` cho `reviews`, `gemini_reports`.
- Xóa/khóa `users` → `assigned_to`, `handled_by`, `corrected_by`, `reply_approved_by` dùng `ON DELETE SET NULL` (giữ lịch sử).
- `invite_code`: sinh 10 ký tự ngẫu nhiên từ bảng chữ không gây nhầm lẫn (bỏ `0/O/1/I`), `UNIQUE`, có hạn `invite_expires_at` (mặc định 7 ngày).
- Khi **sửa lại câu trả lời** sau khi đã duyệt → `reply_status` tự về `draft` (phải duyệt lại).

---

## 3. Phân quyền 2 vai trò & Cô lập dữ liệu (`SA/DOTA/auth.py`)

### 3.1. Ma trận quyền hạn (`RBAC`)

| Chức năng | Chủ shop (`owner`) | Nhân viên CSKH (`staff`) |
| :--- | :---: | :---: |
| Đăng ký tạo cửa hàng mới (chọn ngành → nạp mẫu chủ đề & chính sách mẫu) | ✅ (tự động là `owner`) | — |
| Tham gia cửa hàng bằng `invite_code` còn hạn | — | ✅ (tạo vai trò `staff`) |
| Đăng nhập / Đăng xuất / Đổi mật khẩu | ✅ | ✅ |
| Tạo / khóa / mở khóa / đặt lại mật khẩu nhân viên, đổi `invite_code` | ✅ | ❌ (`403`) |
| Cấu hình **Cơ bản** (tên hiển thị, ngành, chính sách shop, Gemini API Key) | ✅ | ❌ (chỉ xem tên shop/ngành/chính sách) |
| Cấu hình **Nâng cao** (ngưỡng PhoBERT, chủ đề/từ khóa, `batch_size`, `emoji_mode`, hạn mức Gemini & quyền xuất của nhân viên) | ✅ | ❌ |
| Áp dụng lại **mẫu theo ngành** (ghi đè chủ đề, có xác nhận) | ✅ | ❌ |
| Kiểm tra Gemini API Key hợp lệ | ✅ | ❌ |
| Nhập liệu / Tải tệp / Phân tích thử bằng **dữ liệu mẫu** | ✅ | ✅ |
| Dừng job đang chạy / đang chờ | ✅ (mọi job của shop) | ✅ (chỉ job do mình tạo) |
| Xem lại & mở lịch sử các phiên cũ của shop mình | ✅ | ✅ |
| Lọc, tìm kiếm, sửa/tạo lại/sao chép câu trả lời, ghi chú nội bộ | ✅ | ✅ |
| **Duyệt** câu trả lời nháp (`draft` → `approved`) | ✅ | ✅ |
| **Sửa nhãn AI** (cảm xúc, chủ đề) — lưu tách khỏi nhãn gốc | ✅ | ✅ |
| Phân công ca đánh giá | ✅ (gán cho bất kỳ ai trong shop) | Chỉ **nhận ca chưa có người phụ trách cho bản thân** hoặc trả lại ca của mình |
| Đánh dấu `Đã xử lý / Chưa xử lý` (tự lưu `handled_by`, `handled_at`) | ✅ | ✅ |
| Gọi Gemini AI tư vấn **từng đánh giá** | ✅ (không giới hạn) | ✅ (giới hạn `staff_daily_gemini_limit` lượt thành công/ngày theo giờ `UTC+7`, mặc định 30) |
| Gọi Gemini AI lập **kế hoạch giải pháp toàn shop** | ✅ | ❌ (`403`) |
| Xem lịch sử báo cáo Gemini | ✅ | ✅ (chỉ xem) |
| Xuất báo cáo CSV / Excel | ✅ | ✅ nếu `staff_can_export = 1` (mặc định **bật**; owner có thể tắt) |
| Xóa phiên phân tích cũ | ✅ | ❌ (`403`) |

### 3.2. Quy tắc tài khoản
1. **Owner cuối cùng:** không cho khóa, xóa hoặc hạ vai trò `owner` cuối cùng của shop; owner không tự khóa chính mình.
2. **Quên mật khẩu owner:** script CLI `SA/Code/tools/reset_password.py <username>` chạy trên máy chủ (không làm quên mật khẩu qua email trong phạm vi đồ án). Owner đặt lại mật khẩu cho `staff` qua `PATCH /api/staff/{id}`.
3. **Khóa nhân viên = thu hồi ngay:** khi `is_active = 0`, **xóa toàn bộ `auth_sessions` của user đó** trong cùng transaction; `get_current_user` cũng kiểm tra lại `is_active` ở mỗi request.
4. **Đổi mật khẩu:** thu hồi mọi phiên khác của user, giữ phiên hiện tại.
5. **`invite_code`:** có hạn dùng, owner đổi bất kỳ lúc nào (mã cũ vô hiệu ngay); mã sai/hết hạn trả cùng một thông báo chung và tính vào giới hạn thử sai theo IP.

### 3.3. Cô lập dữ liệu (`Multi-Tenant`)
- Mọi endpoint (`/api/sessions/*`, `/api/file/*`, `/api/job/*`, `/api/records/*`, `/api/analytics/*`, `/api/export/*`, `/api/gemini/*`, `/api/config/*`) bắt buộc lọc theo `current_user.shop_id` **ngay trong câu truy vấn SQL** (`WHERE ... AND shop_id = ?`), không tải về rồi mới lọc.
- **Quy ước mã lỗi thống nhất:** truy cập tài nguyên của shop khác hoặc không tồn tại → **`404`** (không lộ sự tồn tại của dữ liệu). **`403`** chỉ dùng khi đúng shop nhưng **sai vai trò**. Job của shop khác cũng trả `404`.

---

## 4. Thay đổi chi tiết từng file

### Bước 1 — Tầng dữ liệu & xác thực (`SA/DOTA/`)
1. **[NEW] `SA/DOTA/database.py`:**
   - Khởi tạo schema (7 bảng lõi + 2 bảng phụ trợ), index, ràng buộc, `schema_version`/`migrate()`; `get_conn()` theo thread với `WAL`, `busy_timeout = 5000`, `foreign_keys = ON`.
   - Helper CRUD **bắt buộc nhận `shop_id`** cho: `shops`, `shop_configs`, `users`, `auth_sessions`, `analysis_sessions`, `reviews` (ghi lô bằng `executemany`), `gemini_reports`, `gemini_usage_log`, `login_attempts`.
   - `encrypt_secret()` / `decrypt_secret()` (Fernet) cho `gemini_api_key_enc`; sinh `invite_code` theo mục 2.2.
   - Các truy vấn thống kê và tổng hợp biểu đồ phía server dùng `COALESCE` giữa nhãn sửa và nhãn AI.
2. **[NEW] `SA/DOTA/auth.py`:**
   - Hash/verify mật khẩu `scrypt` + `compare_digest`.
   - Vòng đời token phiên 7 ngày (`create_session`, `validate_session`, `revoke_user_sessions`, `cleanup_expired_sessions`), cấp/kiểm tra CSRF token, giới hạn đăng nhập sai và dò mã mời theo IP.
   - FastAPI dependencies: `get_current_user`, `require_owner`, `require_csrf`.
3. **[NEW] `SA/DOTA/privacy.py`:** `mask_pii(text)` che số điện thoại, email, số tài khoản trước khi gửi sang Gemini.
4. **[NEW] `SA/DOTA/industry_templates.json` + `SA/DOTA/templates.py`:** bộ mẫu theo ngành (thời trang, mỹ phẩm & chăm sóc cá nhân, ẩm thực & đồ uống, điện tử & phụ kiện, đồ gia dụng, mẹ & bé, ngành khác). Mỗi mẫu gồm: bộ chủ đề + từ khóa mặc định, **văn bản chính sách mẫu** (đổi trả, bảo hành, giờ làm việc, hotline với chỗ trống để shop điền), gợi ý ngưỡng. Hàm `load_template(industry)` dùng khi đăng ký shop và khi owner chọn "Áp dụng lại mẫu".
5. **[NEW] `SA/DOTA/file_validation.py`:** kiểm tra tệp tải lên và trả **thông báo lỗi cụ thể bằng tiếng Việt** (xem mục 5.8); tự thử các bảng mã `utf-8-sig`, `utf-8`, `cp1258`.
6. **[MODIFY] `SA/DOTA/topics.py` & `SA/DOTA/gemini_advisor.py`:**
   - Tách `TopicClassifier` nhận `topics_dict` theo từng `shop_id` (cache theo `shop_id`, làm mới khi owner lưu cấu hình), đồng thời **giữ tham số mặc định / fallback về tệp JSON cũ** để không làm gián đoạn ứng dụng Desktop (`GUI.py`) khi chạy độc lập.
   - Giữ logic REST + fallback `AQ.` + `503` của `gemini_advisor.py`; ưu tiên nhận `api_key`, `model` và **`shop_policy_text`** truyền vào từ `shop_configs` của shop hiện tại (fallback về `gemini_config.json` cho `GUI.py`).
   - **Prompt Gemini bắt buộc:** chỉ cam kết những gì có trong chính sách shop; nếu thông tin không có trong chính sách thì trả lời theo hướng "nhân viên sẽ liên hệ xác nhận", **không tự bịa** thời hạn, chi phí, chính sách bảo hành/đổi trả.

### Bước 2 — Nâng cấp Backend FastAPI (`SA/Code/web_app.py`)
1. **Auth & Quản lý cửa hàng / nhân sự:**
   - `POST /api/auth/register_shop` (tạo shop + `owner` + `shop_configs` mặc định **đã nạp mẫu theo ngành đã chọn**, set cookie `HttpOnly`).
   - `POST /api/auth/register_staff` (tham gia bằng `invite_code`, tạo `staff`, set cookie `HttpOnly`).
   - `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me` (kèm `csrf_token`, `onboarded`), `POST /api/auth/change_password`, `POST /api/auth/onboarded` (đánh dấu đã xem hướng dẫn).
   - `GET /api/staff`, `POST /api/staff` (owner tạo trực tiếp), `PATCH /api/staff/{user_id}` (khóa/mở khóa + thu hồi phiên, đặt lại mật khẩu), `POST /api/shop/rotate_invite` (owner).
2. **Cấu hình & Mẫu ngành:**
   - `GET /api/config`, `POST /api/config` (owner; tách nhóm Cơ bản / Nâng cao).
   - `GET /api/templates` (danh sách mẫu ngành), `POST /api/config/apply_template` (owner; yêu cầu xác nhận vì ghi đè chủ đề).
   - `POST /api/gemini/test_key` (owner; gọi thử nhẹ để xác nhận key/model hoạt động, trả thông báo thân thiện).
3. **Quản lý phiên phân tích, Thống kê & Lưu trữ lịch sử:**
   - `GET /api/sessions` (danh sách kèm số dòng, trạng thái & tỷ lệ đã xử lý; phân trang).
   - `GET /api/sessions/{session_id}` (tải danh sách `reviews` **có phân trang và lọc phía server** để chịu tải tốt với phiên lớn 10.000–50.000 dòng, kèm `gemini_reports` và tỷ lệ `ood` để giao diện cảnh báo).
   - `GET /api/sessions/{session_id}/stats` & `POST /api/analytics/compute`: tổng hợp trực tiếp các chỉ số KPI, phân bố sắc thái/cảm xúc/chủ đề, biểu đồ xu hướng theo ngày, top sản phẩm tiêu cực và ma trận lệch sao **bằng truy vấn SQL phía server**, tránh tải hàng chục nghìn dòng sang trình duyệt để cộng tổng.
   - `PATCH /api/sessions/{session_id}` (đổi tên), `DELETE /api/sessions/{session_id}` (chỉ `owner`, tự xóa `reviews` và `gemini_reports` qua `ON DELETE CASCADE`).
   - `GET /api/sample_file` (tải tệp CSV mẫu đúng định dạng); `POST /api/sessions/demo` (đưa dữ liệu mẫu ~20–30 dòng qua đúng luồng hàng đợi, phiên đặt `source_type = demo`).
4. **Hàng đợi suy luận AI (`Inference Queue`):**
   - `queue.Queue` + **1 worker tuần tự** dùng chung mô hình PhoBERT, tránh OOM VRAM khi nhiều shop phân tích cùng lúc. **Chỉ chạy 1 process uvicorn** (`--workers 1`).
   - Trạng thái job: `status: "queued" | "running" | "done" | "cancelled" | "error"` và `queue_position` trong `GET /api/job/{id}`; worker kiểm tra `stop_event` ngay trước khi nạp dữ liệu vào PhoBERT để hủy gọn job bị bấm dừng khi còn trong hàng đợi (job `cancelled` **không tạo phiên**).
   - **Công bằng:** mỗi shop chỉ có tối đa 1 job `queued/running` cùng lúc; giới hạn số dòng theo `max_rows`.
   - **Lưu bền theo lô:** khi job chuyển sang `running`, tạo `analysis_sessions` (`status = running`); sau mỗi `batch_size` dòng, ghi lô đó bằng một transaction `executemany`. Hoàn tất → `completed`; bấm **Dừng** sau khi đã xử lý một phần → `stopped` (giữ kết quả một phần); lỗi → `failed`. Trả về `session_id`.
   - **Khởi động lại server:** mọi phiên còn `running` được đánh dấu `interrupted` (giữ phần đã ghi); hàng đợi trong RAM không khôi phục (ghi rõ là giới hạn đã biết).
5. **API nghiệp vụ CSKH & Gemini:**
   - `/api/records/reply` lưu `reply` đã sửa hoặc tạo lại vào DB (đặt `reply_status = draft`).
   - `/api/records/approve_reply`: nhận đồng thời nội dung `reply` hiện tại trên ô soạn thảo để cập nhật cả `reply` và `reply_status = 'approved'` + `reply_approved_by/at` trong cùng một câu lệnh SQL, loại bỏ xung đột (race condition) với bộ đếm lưu nháp tự động.
   - `/api/records/correct_label` (sửa cảm xúc/chủ đề): ghi vào cột `*_corrected`, `corrected_by`, `corrected_at`, **không đụng nhãn gốc**; cho phép "Hoàn tác" (xóa nhãn sửa).
   - `/api/records/note` (lưu `internal_note` & `assigned_to`, kiểm tra quyền theo mục 3.1).
   - `/api/records/mark_processed` ghi thêm `handled_by = current_user.id` và `handled_at` vào DB.
   - `/api/gemini/advise_single` cập nhật `reviews.gemini_advice_json` & `reviews.reply` (`reply_status = draft`); nội dung gửi đi qua `mask_pii`; kiểm tra hạn mức ngày (tính theo mốc `00:00` giờ Việt Nam `UTC+7` và chỉ đếm các bản ghi `status = 'ok'`) với `staff`; ghi `gemini_usage_log`.
   - `/api/gemini/advise_shop` (**chỉ owner**) lưu kết quả vào `gemini_reports` (kể cả khi lỗi: `status = 'error'`); `GET /api/gemini/reports?session_id=` liệt kê báo cáo cũ.
   - `/api/export/*` kiểm tra `staff_can_export` với `staff`; tệp xuất có cả cột nhãn AI gốc và nhãn đã sửa.

### Bước 3 — Nâng cấp Giao diện Web (`SA/Code/web_ui/`)
1. **Màn hình Đăng nhập / Đăng ký (`#authView`):**
   - Tab **Đăng nhập**, Tab **Tạo cửa hàng mới (Chủ shop)** (có ô **chọn ngành hàng** dạng danh sách), Tab **Tham gia bằng Mã mời (Nhân viên CSKH)**; hiển thị thông báo khi bị khóa tạm do đăng nhập sai nhiều lần.
2. **Thanh Header & Điều hướng:**
   - Hiển thị **Tên cửa hàng**, **Tên người dùng + badge vai trò** (`Chủ shop` / `CSKH`), nút **Lịch sử phiên**, nút **Nhân sự** (chỉ `owner`), nút **Hướng dẫn** (mở lại trình hướng dẫn), nút **Đăng xuất**; ẩn hoặc khóa sửa **Cấu hình** đối với `staff`.
   - Phụ đề: *"Hệ thống Phân tích Phản hồi Khách hàng đa cửa hàng • Lưu trữ theo từng shop"*.
   - Tự gắn `X-CSRF-Token` vào mọi request ghi; nhận `401` thì quay về `#authView`.
3. **Trình hướng dẫn ban đầu (`#onboardingModal`):** hiện ở lần đăng nhập đầu (`onboarded = 0`), 3 bước: *Chọn ngành & kiểm tra chính sách shop → Nhập đánh giá hoặc tải tệp (có nút tải tệp mẫu / "Phân tích thử với dữ liệu mẫu") → Đọc kết quả*. Có thể bỏ qua và mở lại bất kỳ lúc nào.
4. **Modal Cấu hình (`#configModal`):** chia hai nhóm **Cơ bản** (tên hiển thị, ngành & nút "Áp dụng mẫu", **Chính sách shop**, Gemini API Key kèm hướng dẫn lấy key và nút "Kiểm tra key") và **Nâng cao** (thu gọn mặc định; ngưỡng, chủ đề, `batch_size`, `emoji_mode`, hạn mức nhân viên), mỗi mục có mô tả bằng lời thường.
5. **Modal Lịch sử phiên (`#sessionsModal`):**
   - Tên phiên, ngày tạo, người tạo, số dòng, tiến độ đã xử lý, trạng thái (hoàn tất / đã dừng / bị gián đoạn / demo); mở lại ngay, đổi tên, xóa (`owner`).
6. **Modal Quản lý nhân sự (`#staffModal` — chỉ `owner`):**
   - Hiển thị & copy `invite_code` (kèm hạn dùng), đổi mã mời, tạo nhanh tài khoản nhân viên, bật/tắt hoạt động, đặt lại mật khẩu, cấu hình hạn mức Gemini và quyền xuất báo cáo.
7. **Bảng kết quả, Chi tiết CSKH & Tab Giải pháp:**
   - **Nhãn tiếng Việt dễ hiểu + tooltip** (mục 5.4), **mặc định sắp xếp theo mức khẩn cấp**, phân trang phía server cho bảng lớn.
   - Hiển thị trạng thái xếp hàng (`Đang chờ xử lý — Vị trí #...`) trên thanh tiến độ khi có nhiều job đồng thời.
   - **Banner cảnh báo** khi tỷ lệ `ood` > 30% của phiên (mục 5.7).
   - Thêm **Người xử lý / Phụ trách**, nút **Nhận ca** cho `staff`, ô **Ghi chú nội bộ CSKH** tự lưu (debounce).
   - Khung câu trả lời luôn mang nhãn **"Bản nháp AI — cần kiểm tra trước khi gửi"**; nút **"Duyệt & sao chép"** (hủy timer debounce đang chờ và gửi kèm nội dung hiện tại); tự lưu nháp khi chỉnh sửa (`txtReplyEdit`).
   - Nút **"Sửa nhãn"** cho cảm xúc/chủ đề, hiển thị dấu "đã chỉnh bởi …" và nút Hoàn tác.
   - Tab **Giải pháp (Gemini AI):** danh sách lịch sử báo cáo của phiên; nút tạo báo cáo mới chỉ hiện với `owner`; `staff` thấy số lượt Gemini còn lại trong ngày; khi chưa có key hiển thị thông báo rõ thay vì lỗi.
8. **Tệp hằng số nhãn `labels.js`:** ánh xạ tập trung mọi giá trị kỹ thuật → nhãn tiếng Việt + mô tả tooltip, tránh rải chuỗi trong code.

### Bước 4 — Đồng bộ sơ đồ đồ án
- Cập nhật BĐPCCN và sơ đồ Use Case với 2 actor thực (`Chủ shop`, `Nhân viên CSKH`), nhánh **Quản lý tài khoản & Nhân sự**, nhánh **Quản lý lịch sử phiên**, **Phân công / Ghi chú CSKH**, **Duyệt câu trả lời & Sửa nhãn AI**, **Thiết lập cửa hàng theo mẫu ngành**, và ERD mới (9 bảng).

---

## 5. Khả năng sử dụng cho người không chuyên về ngành hàng / công nghệ AI

Mục tiêu: một chủ shop mới hoặc nhân viên CSKH chưa có kinh nghiệm vẫn dùng đúng, không gửi nhầm thông tin cho khách và hiểu được kết quả.

### 5.1. Mẫu theo ngành (giảm gánh nặng cấu hình)
- Khi đăng ký shop, người dùng chọn ngành → hệ thống nạp sẵn bộ chủ đề/từ khóa, chính sách mẫu và ngưỡng gợi ý.
- Owner có thể chỉnh sửa dần; nút **"Áp dụng lại mẫu"** có cảnh báo ghi đè.
- Ngành không có trong danh sách → dùng mẫu "Ngành khác" (bộ chủ đề chung: chất lượng, giao hàng, giá, dịch vụ, đóng gói).

### 5.2. Mục "Chính sách shop" và nguyên tắc không bịa của AI
- Owner nhập văn bản chính sách (đổi trả, bảo hành, thời gian giao, giờ làm việc, hotline), có mẫu gợi ý theo ngành.
- Gemini chỉ được dùng nội dung này làm căn cứ cam kết; thiếu thông tin thì chuyển hướng sang "nhân viên liên hệ xác nhận".
- Nếu chính sách còn trống, giao diện nhắc owner điền trước khi dùng tính năng tạo câu trả lời.

### 5.3. Câu trả lời luôn là bản nháp cần duyệt
- Mọi câu trả lời (PhoBERT mẫu hoặc Gemini) mặc định `reply_status = draft`, có nhãn cảnh báo.
- Chỉ sau khi người dùng bấm **"Duyệt & sao chép"** mới chuyển `approved` và lưu ai duyệt, lúc nào. Sửa lại nội dung → quay về `draft`.
- Dòng có độ tin cậy thấp (`low_confidence`) hoặc `star_mismatch` được đánh dấu nổi bật để người duyệt chú ý.

### 5.4. Nhãn tiếng Việt dễ hiểu và tooltip

| Giá trị kỹ thuật | Hiển thị cho người dùng | Tooltip giải thích |
| :--- | :--- | :--- |
| `urgency_level = critical` | **Khẩn cấp** | Khách đang rất bức xúc hoặc có rủi ro mất khách nghiêm trọng, cần xử lý ngay lập tức. |
| `urgency_level = high` | **Ưu tiên cao** | Vấn đề rõ ràng cần ưu tiên phản hồi sớm trong ca làm việc. |
| `urgency_level = medium` | **Cần chú ý** | Có phản ánh nhỏ cần phản hồi trong ngày. |
| `urgency_level = low` | **Bình thường** | Đánh giá tích cực hoặc thông tin chung, không cần xử lý gấp. |
| `low_confidence = 1` | **Cần xem lại** | Mô hình chưa chắc chắn, hãy đọc nội dung và kiểm tra nhãn. |
| `star_mismatch` | **Sao và nội dung không khớp** | Số sao cao nhưng lời chê (hoặc ngược lại), có thể khách chấm nhầm hoặc mỉa mai. |
| `row_type = ood` | **Ngoài phạm vi phân tích** | Nội dung không giống đánh giá sản phẩm/dịch vụ nên kết quả không đáng tin. |
| `row_type = star_only` | **Chỉ có số sao** | Khách không viết nhận xét. |
| `row_type = empty_content` | **Nội dung trống** | Dòng không có chữ để phân tích. |

Các giá trị `sentiment`, `emotion` cũng được ánh xạ tiếng Việt trong `labels.js`. Có test đảm bảo **mọi giá trị enum đều có nhãn**.

### 5.5. Cho phép sửa nhãn AI
- Nhân viên và owner sửa cảm xúc/chủ đề của từng dòng; thống kê và xuất tệp dùng nhãn đã sửa (`COALESCE`).
- Nhãn gốc của mô hình được giữ nguyên để sau này tính tỷ lệ AI bị sửa (chỉ số đánh giá độ chính xác cho báo cáo đồ án).

### 5.6. Cấu hình Cơ bản / Nâng cao và Gemini API Key
- Thông số kỹ thuật (ngưỡng PhoBERT, `batch_size`, `emoji_mode`) có **giá trị mặc định an toàn**, gom trong mục **Nâng cao** thu gọn, mô tả bằng lời thường (ví dụ: *"Mức chắc chắn tối thiểu để hệ thống tự tin kết luận; thấp hơn sẽ gắn nhãn 'Cần xem lại'"*).
- Mục Gemini có **hướng dẫn từng bước lấy API Key** và nút **"Kiểm tra key"**. Khi chưa có key, mọi chức năng PhoBERT vẫn hoạt động và giao diện chỉ thông báo Gemini chưa được bật.

### 5.7. Giới hạn phạm vi và cảnh báo mô hình
- Giao diện và báo cáo nêu rõ công cụ phù hợp nhất với đánh giá sản phẩm/dịch vụ bán lẻ tiếng Việt; có thể kém hơn với ngành đặc thù (y tế, bất động sản, B2B…), văn mỉa mai hoặc tiếng lóng.
- Khi tỷ lệ dòng `ood` của một phiên vượt 30% → hiện banner cảnh báo kết quả có thể không đáng tin.

### 5.8. Hướng dẫn ban đầu, dữ liệu mẫu và thông báo lỗi tệp
- **Trình hướng dẫn 3 bước** ở lần đăng nhập đầu (`users.onboarded`), mở lại được qua nút **Hướng dẫn**.
- **Tệp CSV mẫu** tải về được và **"Phân tích thử với dữ liệu mẫu"** chạy qua đúng luồng hàng đợi (phiên `source_type = demo`).
- **Thông báo lỗi cụ thể**, ví dụ: *"Thiếu cột 'Nội dung đánh giá'. Các cột tìm thấy: A, B, C. Tải tệp mẫu để xem đúng định dạng."*; *"Tệp có 12.000 dòng, vượt giới hạn 5.000 dòng của cửa hàng."*; *"Không đọc được bảng mã tệp, hãy lưu lại ở dạng CSV UTF-8."*

---

## 6. Quyền riêng tư & Hạn chế đã biết (ghi vào báo cáo đồ án)

- **Gửi dữ liệu sang Gemini (bên thứ ba):** nội dung đánh giá có thể chứa tên, số điện thoại, email. Hệ thống che các mẫu này bằng `mask_pii` trước khi gửi; màn hình cấu hình thông báo cho owner rằng dữ liệu được gửi tới dịch vụ của Google.
- **Hàng đợi trong RAM:** mất khi khởi động lại (phiên đang chạy chuyển `interrupted`, giữ phần đã lưu); chỉ hỗ trợ 1 process.
- **SQLite** phù hợp quy mô đồ án/vài shop; quy mô lớn nên chuyển PostgreSQL.
- **Không có tài khoản quản trị hệ thống trong ứng dụng:** việc vận hành nền tảng (khôi phục tài khoản owner, sao lưu, xóa shop vi phạm) do người quản trị máy chủ thực hiện qua công cụ dòng lệnh; quyền này gắn với quyền truy cập máy chủ chứ không phải tài khoản web.
- **Độ chính xác mô hình:** PhoBERT/Gemini có thể sai; do đó câu trả lời luôn là bản nháp cần người duyệt và nhãn AI có thể được sửa.
- **Chưa có:** quên mật khẩu qua email, xác thực hai yếu tố, nhật ký kiểm toán chi tiết.
- **Tương thích Desktop:** `GUI.py` tiếp tục chạy độc lập nhờ fallback tệp JSON cũ.

---

## 7. Lộ trình triển khai theo giai đoạn (mỗi giai đoạn đều demo được)

| Giai đoạn | Nội dung | Kết quả demo được | Kiểm thử đi kèm |
| :--- | :--- | :--- | :--- |
| **GĐ1** | `database.py` (đủ schema mục 2), `auth.py`, đăng ký/đăng nhập, cookie + CSRF, giới hạn đăng nhập sai & dò mã mời theo IP, cô lập tenant, `#authView`, **mẫu theo ngành khi đăng ký shop** | Hai shop thuộc hai ngành đăng ký riêng, mỗi shop có bộ chủ đề riêng, không thấy dữ liệu của nhau | Auth, Multi-Tenant, bảo mật phiên, mẫu ngành |
| **GĐ2** | Lưu phiên & `reviews` đầy đủ cột vào SQLite, `GET/PATCH/DELETE sessions` (phân trang + thống kê SQL), modal Lịch sử phiên, **kiểm tra tệp + thông báo lỗi cụ thể, tệp mẫu** | Phân tích xong, tắt/mở lại server vẫn mở lại phiên với đủ biểu đồ; tải tệp sai nhận lỗi dễ hiểu | Persistence, kiểm tra tệp |
| **GĐ3** | Hàng đợi + lưu theo lô + `interrupted`; phân công, ghi chú, `handled_by`; **sửa nhãn AI** | Hai shop chạy liên tiếp, thấy vị trí chờ; nhân viên nhận ca, ghi chú, sửa nhãn, đánh dấu xử lý | Queue, RBAC nghiệp vụ, sửa nhãn |
| **GĐ4** | Gemini theo shop, **Chính sách shop + prompt không bịa**, `gemini_reports`, hạn mức theo giờ `UTC+7` (chỉ trừ lượt `ok`), `mask_pii`, mã hóa Fernet, **kiểm tra key**, **bản nháp & duyệt câu trả lời (chống race condition)**, fallback `GUI.py` | Owner lập báo cáo và xem lại; câu trả lời có nhãn nháp, duyệt mới sao chép; staff bị giới hạn lượt | Gemini (mock), key không lộ, chính sách vào prompt |
| **GĐ5** | Modal Nhân sự, owner cuối cùng, thu hồi phiên khi khóa, **trình hướng dẫn + phiên demo, nhãn tiếng Việt/tooltip, cấu hình Cơ bản/Nâng cao, banner OOD**, cập nhật sơ đồ đồ án | Bản hoàn chỉnh để báo cáo; người lạ ngành đăng ký xong dùng được ngay | Toàn bộ + `node --check` + kiểm tra nhãn |

> Nếu thiếu thời gian, dừng sau GĐ3 vẫn có hệ thống đa shop có tài khoản, lưu lịch sử, hàng đợi và sửa nhãn hoạt động đầy đủ. Ưu tiên giữ lại phần "bản nháp cần duyệt + Chính sách shop" ở GĐ4 vì đây là biện pháp chặn rủi ro gửi sai cho khách.

---

## 8. Kế hoạch kiểm thử (`verify_web.py`)

Bộ kiểm thử tự động trong sandbox (PhoBERT offline + Gemini mocked, DB tạm):

1. **Auth & Cửa hàng:** đăng ký Shop A (`owner`) & nhân viên (`staff` qua `invite_code`), đăng ký Shop B; đổi mật khẩu (phiên khác bị thu hồi); mật khẩu yếu / `username` trùng bị từ chối.
2. **Bảo mật phiên:** thiếu/sai `X-CSRF-Token` → `403`; token hết hạn → `401`; cookie có `HttpOnly` + `SameSite=Lax`; đăng nhập sai 5 lần → khóa tạm; `invite_code` sai/hết hạn 5 lần trên cùng IP (kể cả đổi `username`) → bị khóa tạm.
3. **Khóa tài khoản:** owner khóa `staff` → **phiên đang mở bị vô hiệu ngay** (request kế tiếp `401`), không đăng nhập lại được; không khóa/hạ được `owner` cuối cùng.
4. **Cô lập Multi-Tenant:** Shop B gọi endpoint đọc/sửa/xóa session, job, file upload, export, báo cáo Gemini, `correct_label`, `approve_reply` của Shop A, **kể cả đoán `session_id` tuần tự** → luôn `404`; `reviews.shop_id` luôn khớp `analysis_sessions.shop_id`.
5. **RBAC:** `staff` gọi `POST /api/config`, `apply_template`, `test_key`, `/api/staff/*`, `DELETE /api/sessions/*`, `advise_shop`, `rotate_invite` → `403`; `staff` chỉnh câu trả lời, ghi chú, sửa nhãn, duyệt câu trả lời, nhận ca cho mình, đánh dấu `Đã xử lý` → lưu đúng người thực hiện; `staff` không gán ca cho người khác; `staff_can_export = 0` → export bị chặn.
6. **Gemini:** key trong DB là bản mã hóa; API không trả key đầy đủ; `staff` vượt `staff_daily_gemini_limit` (theo mốc `00:00` `UTC+7`) → từ chối; lỗi Gemini (mock `503`) ghi báo cáo `status = 'error'` và **không trừ lượt** của `staff`; nội dung gửi đi đã qua `mask_pii`; **prompt chứa `shop_policy_text` và chỉ dẫn "không tự bịa"**; `test_key` trả thông báo đúng cho key hợp lệ/không hợp lệ/thiếu key.
7. **Persistence & Thống kê SQL:** tạo phiên đầy đủ cột (ngày, sản phẩm, sao, OOD) + gọi Gemini (mock), reset state trong RAM rồi đọc lại từ SQLite → giữ nguyên kết quả, số liệu thống kê/biểu đồ tổng hợp từ SQL, trạng thái xử lý, ghi chú, nhãn đã sửa và báo cáo.
8. **Hàng đợi AI:** đẩy 2 job từ 2 shop liên tiếp (chạy tuần tự, có `queue_position`); shop đẩy job thứ 2 khi đang có job → bị từ chối; hủy job còn `queued` → `cancelled`, không tạo phiên; bấm **Dừng** khi đang chạy → giữ kết quả một phần (`stopped`); giả lập khởi động lại → phiên `running` chuyển `interrupted`.
9. **Đầu vào & XSS:** tệp quá lớn, sai định dạng, thiếu cột, sai bảng mã, vượt `max_rows` → **thông báo lỗi cụ thể bằng tiếng Việt** (kiểm tra nội dung thông báo); nội dung đánh giá chứa `<script>` không bị thực thi trên giao diện.
10. **Mẫu theo ngành & hướng dẫn:** đăng ký shop với từng ngành → `topics_json` và `shop_policy_text` đúng mẫu; `apply_template` ghi đè đúng và chỉ owner gọi được; ngành lạ → mẫu "Ngành khác"; `GET /api/sample_file` tải được và **chính tệp mẫu qua kiểm tra không lỗi**; `POST /api/sessions/demo` tạo phiên `demo` hoàn chỉnh; `onboarded` đổi sau khi hoàn tất hướng dẫn.
11. **Bản nháp & sửa nhãn:** câu trả lời mới tạo có `reply_status = draft`; duyệt (kèm nội dung chỉnh sửa) → `approved` kèm `reply_approved_by/at`; sửa lại → về `draft`; `correct_label` không thay đổi `sentiment`/`emotion` gốc, thống kê và xuất tệp dùng nhãn sửa, hoàn tác khôi phục nhãn AI.
12. **Nhãn & cảnh báo giao diện:** mọi giá trị enum (`urgency_level` 4 mức `critical/high/medium/low`, `row_type`, `sentiment`, `emotion`, `star_mismatch`) đều có nhãn trong `labels.js`; phiên có > 30% dòng `ood` trả cờ cảnh báo.
13. **Migration & tương thích:** khởi động lại với DB đã có dữ liệu, chạy `migrate()` hai lần vẫn an toàn; `TopicClassifier`/`gemini_advisor` vẫn chạy với tệp JSON cũ khi không truyền `shop_id` (mô phỏng `GUI.py`).
14. **Giao diện:** `node --check app.js` (và `labels.js`) và kiểm tra các id `#authView`, `#sessionsModal`, `#staffModal`, `#configModal`, `#onboardingModal` tồn tại.