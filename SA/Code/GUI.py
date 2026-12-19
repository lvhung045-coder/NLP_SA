# -*- coding: utf-8 -*-
"""
GUI.py — Công cụ Phân tích Sắc thái & Cảm xúc từ Dữ liệu Văn bản
Đối tượng: Chủ shop online và nhân viên CSKH.
Phạm vi: Chỉ phân tích đánh giá có sẵn (dán trực tiếp hoặc tải file .csv/.txt/.xlsx).
"""

import math
import os
import queue
import sys
import threading
import time
import tkinter as tk
from collections import Counter
from tkinter import filedialog, messagebox, ttk

import matplotlib
matplotlib.use("TkAgg")
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure

# Thiết lập đường dẫn import module DOTA
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(BASE_DIR)
sys.path.append(os.path.join(BASE_DIR, "DOTA"))

from DOTA.config import BATCH_SIZE, EMOTION_MAP, SENTIMENT_MAP
from DOTA.predict_bert import BertPredictor
from DOTA.topics import TopicClassifier
from DOTA.analytics import (
    EMOTION_DISPLAY,
    SENTIMENT_DISPLAY,
    column_has_text,
    compute_manual_eval,
    compute_star_agreement,
    compute_urgency,
    detect_star_mismatch,
    export_csv_bom,
    export_xlsx_multisheet,
    extract_top_keywords,
    generate_reply,
    get_excel_sheets,
    is_star_only_row,
    parse_star,
    read_tabular_file,
    suggest_columns,
)

# === BẢNG MÀU & FONT ===
BG_APP = "#F1F5F9"
CARD_BG = "#FFFFFF"
PRIMARY = "#4F46E5"
PRIMARY_HOVER = "#4338CA"
TEXT_DARK = "#0F172A"
TEXT_MUTED = "#64748B"
BORDER_COLOR = "#CBD5E1"
DANGER = "#DC2626"
WARN = "#D97706"
SUCCESS = "#16A34A"
FONT_FAMILY = "Segoe UI"

PAGE_SIZE = 200

SAMPLE_REVIEWS = [
    "Sản phẩm dùng cực kỳ tuyệt vời, giao hàng nhanh, đóng gói cẩn thận 👍",
    "sp ko dc tốt lắm, đẹppppp nhưng giao hơi chậm 😡",
    "Dùng sạc dự phòng thấy nóng ran bất thường, bốc mùi khét, sợ cháy nổ quá!",
    "Đặt 5 sao nhưng thực sự thất vọng vì hàng móp méo, sai màu so với mô tả.",
    "Chất lượng tạm ổn, đúng tầm giá, không có gì đặc biệt.",
    "Không thất vọng chút nào khi mua chiếc tai nghe này, quá đáng tiền!",
    "...",
    "   ",
    "Sản phẩm dùng cực kỳ tuyệt vời, giao hàng nhanh, đóng gói cẩn thận 👍",
    "Đoạn đánh giá rất dài để kiểm tra cắt bớt token: " + ("chất lượng ổn định giao hàng đúng hẹn đóng gói kỹ càng " * 25),
]


# ─────────────────────────────────────────────────────────────────────────────
# HỘP THOẠI ÁNH XẠ CỘT KHI TẢI FILE
# ─────────────────────────────────────────────────────────────────────────────
class ColumnMappingDialog(tk.Toplevel):
    """Hộp thoại chọn sheet (nếu .xlsx) và ánh xạ cột nội dung, số sao, ngày, sản phẩm."""

    def __init__(self, parent, filepath, max_rows=5000):
        super().__init__(parent)
        self.title("Ánh xạ cột dữ liệu")
        self.geometry("760x500")
        self.minsize(640, 440)
        self.configure(bg=BG_APP)
        self.transient(parent)
        self.grab_set()

        self.filepath = filepath
        self.max_rows = max_rows
        self.result = None  # (df, mapping_dict)
        self.df = None

        self.ext = os.path.splitext(filepath)[1].lower()
        self.sheets = get_excel_sheets(filepath) if self.ext in (".xlsx", ".xlsm") else []

        self._build_ui()
        self._load_preview()

    def _build_ui(self):
        top = tk.Frame(self, bg=CARD_BG, padx=14, pady=10, highlightthickness=1, highlightbackground=BORDER_COLOR)
        top.pack(fill="x", padx=12, pady=(12, 6))

        tk.Label(
            top, text=f"Tệp: {os.path.basename(self.filepath)}",
            font=(FONT_FAMILY, 10, "bold"), bg=CARD_BG, fg=TEXT_DARK,
        ).pack(anchor="w")

        if self.sheets:
            sh_row = tk.Frame(top, bg=CARD_BG)
            sh_row.pack(fill="x", pady=(6, 0))
            tk.Label(sh_row, text="Chọn Sheet:", font=(FONT_FAMILY, 9), bg=CARD_BG, fg=TEXT_DARK).pack(side="left")
            self.sheet_var = tk.StringVar(value=self.sheets[0])
            cb_sheet = ttk.Combobox(sh_row, textvariable=self.sheet_var, values=self.sheets, state="readonly", width=35)
            cb_sheet.pack(side="left", padx=8)
            cb_sheet.bind("<<ComboboxSelected>>", lambda _e: self._load_preview())
        else:
            self.sheet_var = tk.StringVar(value="")

        # Khu vực ánh xạ cột
        map_frame = tk.LabelFrame(
            self, text=" Ánh xạ cột ", font=(FONT_FAMILY, 9, "bold"), bg=CARD_BG, fg=TEXT_DARK, padx=12, pady=10
        )
        map_frame.pack(fill="x", padx=12, pady=6)

        self.text_col_var = tk.StringVar()
        self.star_col_var = tk.StringVar()
        self.date_col_var = tk.StringVar()
        self.prod_col_var = tk.StringVar()
        self.skip_empty_var = tk.BooleanVar(value=True)

        fields = [
            ("Cột nội dung (bắt buộc):", self.text_col_var, 0, 0),
            ("Cột số sao (tùy chọn):", self.star_col_var, 0, 2),
            ("Cột ngày (tùy chọn):", self.date_col_var, 1, 0),
            ("Cột sản phẩm / mã đơn:", self.prod_col_var, 1, 2),
        ]
        self.combos = {}
        for label, var, r, c in fields:
            tk.Label(map_frame, text=label, font=(FONT_FAMILY, 9), bg=CARD_BG, fg=TEXT_DARK).grid(
                row=r, column=c, sticky="w", padx=(0, 6), pady=4
            )
            cb = ttk.Combobox(map_frame, textvariable=var, state="readonly", width=24)
            cb.grid(row=r, column=c + 1, sticky="ew", padx=(0, 16), pady=4)
            self.combos[label] = cb
        map_frame.grid_columnconfigure(1, weight=1)
        map_frame.grid_columnconfigure(3, weight=1)

        tk.Checkbutton(
            map_frame,
            text="Bỏ dòng trống hoàn toàn (dòng chỉ có số sao vẫn được giữ vào nhóm 'Chỉ có số sao')",
            variable=self.skip_empty_var,
            bg=CARD_BG,
            fg=TEXT_DARK,
            font=(FONT_FAMILY, 9),
        ).grid(row=2, column=0, columnspan=4, sticky="w", pady=(6, 0))

        # Xem trước 5 dòng đầu
        prev_frame = tk.LabelFrame(
            self, text=" Xem trước dữ liệu (5 dòng đầu) ", font=(FONT_FAMILY, 9, "bold"), bg=CARD_BG, fg=TEXT_DARK, padx=8, pady=8
        )
        prev_frame.pack(fill="both", expand=True, padx=12, pady=6)

        self.prev_tree = ttk.Treeview(prev_frame, show="headings", height=6)
        sc_y = ttk.Scrollbar(prev_frame, orient="vertical", command=self.prev_tree.yview)
        sc_x = ttk.Scrollbar(prev_frame, orient="horizontal", command=self.prev_tree.xview)
        self.prev_tree.configure(yscrollcommand=sc_y.set, xscrollcommand=sc_x.set)
        self.prev_tree.grid(row=0, column=0, sticky="nsew")
        sc_y.grid(row=0, column=1, sticky="ns")
        sc_x.grid(row=1, column=0, sticky="ew")
        prev_frame.grid_rowconfigure(0, weight=1)
        prev_frame.grid_columnconfigure(0, weight=1)

        # Nút xác nhận
        btn_row = tk.Frame(self, bg=BG_APP, pady=10, padx=12)
        btn_row.pack(fill="x")
        self.info_lbl = tk.Label(btn_row, text="", font=(FONT_FAMILY, 9), bg=BG_APP, fg=TEXT_MUTED)
        self.info_lbl.pack(side="left")

        tk.Button(
            btn_row, text="Hủy", font=(FONT_FAMILY, 9), bg="#E2E8F0", fg=TEXT_DARK,
            relief="flat", padx=16, pady=6, command=self.destroy
        ).pack(side="right", padx=(8, 0))
        tk.Button(
            btn_row, text="Bắt đầu phân tích", font=(FONT_FAMILY, 9, "bold"), bg=PRIMARY, fg="#FFFFFF",
            relief="flat", padx=18, pady=6, command=self._confirm
        ).pack(side="right")

    def _load_preview(self):
        try:
            sheet = self.sheet_var.get() if self.sheets else None
            self.df = read_tabular_file(self.filepath, sheet_name=sheet, max_rows=self.max_rows)
        except Exception as exc:
            messagebox.showerror("Lỗi đọc tệp", str(exc), parent=self)
            self.destroy()
            return

        cols = list(self.df.columns)
        opt_cols = ["(Không có)"] + cols
        sug = suggest_columns(self.df)

        cb_list = list(self.combos.values())
        cb_list[0]["values"] = cols
        cb_list[1]["values"] = opt_cols
        cb_list[2]["values"] = opt_cols
        cb_list[3]["values"] = opt_cols

        self.text_col_var.set(sug["text_col"] or "")
        self.star_col_var.set(sug["star_col"])
        self.date_col_var.set(sug["date_col"])
        self.prod_col_var.set(sug["product_col"])

        self.info_lbl.configure(text=f"Đã đọc {len(self.df):,} dòng (giới hạn tối đa {self.max_rows:,} dòng).")

        # Đổ dữ liệu xem trước
        self.prev_tree.delete(*self.prev_tree.get_children())
        self.prev_tree["columns"] = cols
        for col in cols:
            self.prev_tree.heading(col, text=col)
            self.prev_tree.column(col, width=130, anchor="w")
        for _, row in self.df.head(5).iterrows():
            vals = [str(row[c])[:80] for c in cols]
            self.prev_tree.insert("", "end", values=vals)

    def _confirm(self):
        if self.df is None or self.df.empty:
            messagebox.showwarning("Cảnh báo", "Không có dữ liệu hợp lệ.", parent=self)
            return

        text_col = self.text_col_var.get()
        if not text_col or text_col not in self.df.columns:
            messagebox.showwarning("Thiếu cột", "Vui lòng chọn Cột nội dung.", parent=self)
            return

        has_star = self.star_col_var.get() != "(Không có)"
        if not column_has_text(self.df[text_col]) and not has_star:
            messagebox.showerror(
                "Cột không hợp lệ",
                f"Cột '{text_col}' không chứa dữ liệu chữ hợp lệ. Vui lòng chọn lại đúng cột nội dung đánh giá.",
                parent=self,
            )
            return

        self.result = (
            self.df,
            {
                "text_col": text_col,
                "star_col": None if self.star_col_var.get() == "(Không có)" else self.star_col_var.get(),
                "date_col": None if self.date_col_var.get() == "(Không có)" else self.date_col_var.get(),
                "product_col": None if self.prod_col_var.get() == "(Không có)" else self.prod_col_var.get(),
                "skip_empty": self.skip_empty_var.get(),
            },
        )
        self.destroy()


# ─────────────────────────────────────────────────────────────────────────────
# HỘP THOẠI CẤU HÌNH THAM SỐ & TỪ KHÓA CHỦ ĐỀ
# ─────────────────────────────────────────────────────────────────────────────
class SettingsDialog(tk.Toplevel):
    """Cấu hình shop, ngưỡng tin cậy, chế độ emoji, giới hạn dòng và bộ từ khóa chủ đề."""

    def __init__(self, parent, app):
        super().__init__(parent)
        self.title("Cấu hình hệ thống & Bộ từ khóa chủ đề")
        self.geometry("700x540")
        self.configure(bg=BG_APP)
        self.transient(parent)
        self.grab_set()
        self.app = app
        self._build_ui()

    def _build_ui(self):
        cfg_box = tk.LabelFrame(
            self, text=" Tham số phân tích & Gợi ý trả lời ", font=(FONT_FAMILY, 9, "bold"),
            bg=CARD_BG, fg=TEXT_DARK, padx=12, pady=10
        )
        cfg_box.pack(fill="x", padx=12, pady=(12, 6))

        self.shop_var = tk.StringVar(value=self.app.shop_name)
        self.thresh_var = tk.DoubleVar(value=self.app.low_conf_threshold)
        self.emoji_var = tk.StringVar(value=self.app.emoji_mode)
        self.max_rows_var = tk.IntVar(value=self.app.max_rows)
        self.batch_var = tk.IntVar(value=self.app.batch_size)

        tk.Label(cfg_box, text="Tên shop ({ten_shop}):", bg=CARD_BG, font=(FONT_FAMILY, 9)).grid(row=0, column=0, sticky="w", pady=4)
        ttk.Entry(cfg_box, textvariable=self.shop_var, width=24).grid(row=0, column=1, sticky="w", padx=8)

        tk.Label(cfg_box, text="Ngưỡng tin cậy thấp (0–0.8):", bg=CARD_BG, font=(FONT_FAMILY, 9)).grid(row=0, column=2, sticky="w", pady=4)
        ttk.Entry(cfg_box, textvariable=self.thresh_var, width=10).grid(row=0, column=3, sticky="w", padx=8)

        tk.Label(cfg_box, text="Xử lý Emoji:", bg=CARD_BG, font=(FONT_FAMILY, 9)).grid(row=1, column=0, sticky="w", pady=4)
        ttk.Combobox(
            cfg_box, textvariable=self.emoji_var, values=["label", "keep", "strip"], state="readonly", width=21
        ).grid(row=1, column=1, sticky="w", padx=8)

        tk.Label(cfg_box, text="Số dòng tối đa/file:", bg=CARD_BG, font=(FONT_FAMILY, 9)).grid(row=1, column=2, sticky="w", pady=4)
        ttk.Entry(cfg_box, textvariable=self.max_rows_var, width=10).grid(row=1, column=3, sticky="w", padx=8)

        tk.Label(cfg_box, text="Batch size suy luận:", bg=CARD_BG, font=(FONT_FAMILY, 9)).grid(row=2, column=0, sticky="w", pady=4)
        ttk.Entry(cfg_box, textvariable=self.batch_var, width=10).grid(row=2, column=1, sticky="w", padx=8)

        # Bộ từ khóa chủ đề
        kw_box = tk.LabelFrame(
            self,
            text=f" Bộ từ khóa chủ đề — Ngành: {self.app.topic_classifier.industry} (mỗi chủ đề 1 dòng: Chủ đề: từ1, từ2...) ",
            font=(FONT_FAMILY, 9, "bold"),
            bg=CARD_BG,
            fg=TEXT_DARK,
            padx=10,
            pady=8,
        )
        kw_box.pack(fill="both", expand=True, padx=12, pady=6)

        self.kw_text = tk.Text(kw_box, font=("Consolas", 9), wrap="word")
        sc = ttk.Scrollbar(kw_box, orient="vertical", command=self.kw_text.yview)
        self.kw_text.configure(yscrollcommand=sc.set)
        self.kw_text.pack(side="left", fill="both", expand=True)
        sc.pack(side="right", fill="y")

        topics_dict = self.app.topic_classifier.get_topics_dict()
        lines = [f"{k}: {', '.join(v)}" for k, v in topics_dict.items()]
        self.kw_text.insert("1.0", "\n".join(lines))

        btn_row = tk.Frame(self, bg=BG_APP, padx=12, pady=10)
        btn_row.pack(fill="x")
        tk.Button(
            btn_row, text="Đóng", bg="#E2E8F0", fg=TEXT_DARK, relief="flat", padx=16, pady=6, command=self.destroy
        ).pack(side="right", padx=(8, 0))
        tk.Button(
            btn_row, text="Lưu cấu hình", bg=PRIMARY, fg="#FFFFFF", font=(FONT_FAMILY, 9, "bold"),
            relief="flat", padx=16, pady=6, command=self._save
        ).pack(side="right")

    def _save(self):
        try:
            thresh = float(self.thresh_var.get())
            if not (0.0 <= thresh <= 0.85):
                raise ValueError("Ngưỡng tin cậy nên nằm trong [0.0, 0.85].")
            max_r = max(10, int(self.max_rows_var.get()))
            bs = max(1, min(128, int(self.batch_var.get())))
        except Exception as exc:
            messagebox.showerror("Giá trị không hợp lệ", str(exc), parent=self)
            return

        new_topics = {}
        raw_lines = self.kw_text.get("1.0", "end").splitlines()
        for line in raw_lines:
            if not line.strip() or ":" not in line:
                continue
            name, kws = line.split(":", 1)
            name = name.strip()
            kw_list = [k.strip() for k in kws.split(",") if k.strip()]
            if name:
                new_topics[name] = kw_list

        if not new_topics:
            messagebox.showwarning("Chủ đề trống", "Cần ít nhất 1 chủ đề hợp lệ.", parent=self)
            return

        self.app.shop_name = self.shop_var.get().strip() or "Shop"
        self.app.low_conf_threshold = thresh
        self.app.emoji_mode = self.emoji_var.get()
        self.app.max_rows = max_r
        self.app.batch_size = bs
        self.app.topic_classifier.update_topics(self.app.topic_classifier.industry, new_topics)
        self.app.reclassify_topics_and_refresh()
        self.destroy()


# ─────────────────────────────────────────────────────────────────────────────
# HỘP THOẠI HƯỚNG DẪN KIỂM CHỨNG ĐỘ CHÍNH XÁC (KHI NẠP FILE CÓ NHÃN THẬT)
# ─────────────────────────────────────────────────────────────────────────────
class EvalMappingDialog(tk.Toplevel):
    """Chọn cột nhãn thật (Sắc thái / Cảm xúc) từ tệp kiểm chứng để đo Accuracy & Confusion Matrix."""

    def __init__(self, parent, df):
        super().__init__(parent)
        self.title("Chọn cột nhãn thật để kiểm chứng")
        self.geometry("460x260")
        self.configure(bg=BG_APP)
        self.transient(parent)
        self.grab_set()
        self.df = df
        self.result = None

        cols = list(df.columns)
        opt = ["(Không có)"] + cols

        frm = tk.Frame(self, bg=CARD_BG, padx=14, pady=14, highlightthickness=1, highlightbackground=BORDER_COLOR)
        frm.pack(fill="both", expand=True, padx=12, pady=12)

        self.text_var = tk.StringVar(value=suggest_columns(df)["text_col"] or cols[0])
        self.sent_var = tk.StringVar(value=self._guess(cols, ("sentiment", "sắc thái", "sac thai"), "(Không có)"))
        self.emo_var = tk.StringVar(value=self._guess(cols, ("emotion", "cảm xúc", "cam xuc"), "(Không có)"))

        for r, (lbl, var, vals) in enumerate([
            ("Cột nội dung:", self.text_var, cols),
            ("Cột nhãn Sắc thái thật:", self.sent_var, opt),
            ("Cột nhãn Cảm xúc thật:", self.emo_var, opt),
        ]):
            tk.Label(frm, text=lbl, bg=CARD_BG, font=(FONT_FAMILY, 9)).grid(row=r, column=0, sticky="w", pady=6)
            ttk.Combobox(frm, textvariable=var, values=vals, state="readonly", width=26).grid(row=r, column=1, padx=8, pady=6)

        btn_row = tk.Frame(frm, bg=CARD_BG)
        btn_row.grid(row=3, column=0, columnspan=2, sticky="e", pady=(14, 0))
        tk.Button(btn_row, text="Hủy", bg="#E2E8F0", relief="flat", padx=14, pady=5, command=self.destroy).pack(side="right", padx=(8, 0))
        tk.Button(
            btn_row, text="Chạy kiểm chứng", bg=PRIMARY, fg="#FFFFFF", font=(FONT_FAMILY, 9, "bold"),
            relief="flat", padx=14, pady=5, command=self._ok
        ).pack(side="right")

    @staticmethod
    def _guess(cols, kws, default):
        for c in cols:
            if any(k in c.lower() for k in kws):
                return c
        return default

    def _ok(self):
        if self.sent_var.get() == "(Không có)" and self.emo_var.get() == "(Không có)":
            messagebox.showwarning("Thiếu nhãn", "Vui lòng chọn ít nhất 1 cột nhãn thật (Sắc thái hoặc Cảm xúc).", parent=self)
            return
        self.result = {
            "text_col": self.text_var.get(),
            "sent_col": None if self.sent_var.get() == "(Không có)" else self.sent_var.get(),
            "emo_col": None if self.emo_var.get() == "(Không có)" else self.emo_var.get(),
        }
        self.destroy()


# ─────────────────────────────────────────────────────────────────────────────
# ỨNG DỤNG CHÍNH
# ─────────────────────────────────────────────────────────────────────────────
class ReviewAnalyzerApp:
    """Công cụ Phân tích Sắc thái & Cảm xúc Văn bản hỗ trợ Chủ shop & CSKH."""

    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Phân tích Sắc thái & Cảm xúc Phản hồi Khách hàng — PhoBERT Multi-Task")
        self.root.geometry("1280x820")
        self.root.minsize(1060, 700)
        self.root.configure(bg=BG_APP)

        icon_path = os.path.join(BASE_DIR, "images", "Chatbot_icon.ico")
        if os.path.exists(icon_path):
            try:
                self.root.iconbitmap(icon_path)
            except Exception:
                pass

        # Trạng thái cấu hình & mô hình
        self.predictor = None
        self.model_ready = False
        self.is_running = False
        self.stop_event = threading.Event()
        self.msg_queue = queue.Queue()

        self.topic_classifier = TopicClassifier()
        self.shop_name = "Shop"
        self.low_conf_threshold = 0.45
        self.emoji_mode = "label"
        self.max_rows = 5000
        self.batch_size = BATCH_SIZE

        # Dữ liệu kết quả
        self.all_records = []
        self.filtered_records = []
        self.current_page = 1
        self.selected_record_stt = None
        self.urgent_only = False
        self.chart_mode = "overview"  # 'overview' | 'trends'

        self._setup_styles()
        self._build_ui()
        self._load_model_async()
        self.root.after(100, self._poll_queue)

    def _setup_styles(self):
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("Treeview", font=(FONT_FAMILY, 9), rowheight=26, background="#FFFFFF", fieldbackground="#FFFFFF")
        style.configure("Treeview.Heading", font=(FONT_FAMILY, 9, "bold"), background="#E2E8F0", foreground=TEXT_DARK)
        style.map("Treeview", background=[("selected", "#E0E7FF")], foreground=[("selected", TEXT_DARK)])
        style.configure("TNotebook.Tab", font=(FONT_FAMILY, 9, "bold"), padding=(12, 6))

    # ── XÂY DỰNG GIAO DIỆN ─────────────────────────────────────────────────
    def _build_ui(self):
        self._build_header()
        self._build_input_section()
        self._build_progress_bar()
        self._build_workspace_tabs()

    def _build_header(self):
        hdr = tk.Frame(self.root, bg="#1E1B4B", padx=16, pady=10)
        hdr.pack(fill="x")

        left = tk.Frame(hdr, bg="#1E1B4B")
        left.pack(side="left")
        tk.Label(
            left,
            text="Công cụ Phân tích Sắc thái & Cảm xúc Văn bản (PhoBERT Multi-Task)",
            font=(FONT_FAMILY, 13, "bold"),
            bg="#1E1B4B",
            fg="#FFFFFF",
        ).pack(anchor="w")
        tk.Label(
            left,
            text="Hỗ trợ chủ shop & CSKH phân tích đánh giá có sẵn  •  Xử lý cục bộ trên máy, bảo mật dữ liệu",
            font=(FONT_FAMILY, 8),
            bg="#1E1B4B",
            fg="#CBD5E1",
        ).pack(anchor="w")

        right = tk.Frame(hdr, bg="#1E1B4B")
        right.pack(side="right")

        tk.Label(right, text="Ngành hàng:", font=(FONT_FAMILY, 9), bg="#1E1B4B", fg="#E2E8F0").pack(side="left", padx=(0, 6))
        self.industry_var = tk.StringVar(value=self.topic_classifier.industry)
        cb_ind = ttk.Combobox(
            right, textvariable=self.industry_var, values=self.topic_classifier.get_industries(),
            state="readonly", width=26
        )
        cb_ind.pack(side="left", padx=(0, 10))
        cb_ind.bind("<<ComboboxSelected>>", self._on_industry_change)

        self.btn_settings = tk.Button(
            right, text="⚙ Cấu hình", font=(FONT_FAMILY, 9), bg="#312E81", fg="#FFFFFF",
            relief="flat", padx=10, pady=4, cursor="hand2", command=self._open_settings
        )
        self.btn_settings.pack(side="left", padx=(0, 12))

        self.model_status_lbl = tk.Label(
            right, text="● Đang tải PhoBERT...", font=(FONT_FAMILY, 9, "bold"), bg="#1E1B4B", fg="#FDE047"
        )
        self.model_status_lbl.pack(side="left")

    def _build_input_section(self):
        wrap = tk.Frame(self.root, bg=BG_APP)
        wrap.pack(fill="x", padx=12, pady=(8, 4))

        self.input_notebook = ttk.Notebook(wrap)
        self.input_notebook.pack(fill="x")

        # Tab 1: Nhập văn bản trực tiếp
        tab_text = tk.Frame(self.input_notebook, bg=CARD_BG, padx=10, pady=8)
        self.input_notebook.add(tab_text, text="✍ Nhập / Dán văn bản trực tiếp")

        left_txt = tk.Frame(tab_text, bg=CARD_BG)
        left_txt.pack(side="left", fill="both", expand=True)

        tk.Label(
            left_txt,
            text="Dán 1 nhận xét hoặc nhiều dòng (mỗi dòng 1 đánh giá):",
            font=(FONT_FAMILY, 9, "bold"),
            bg=CARD_BG,
            fg=TEXT_DARK,
        ).pack(anchor="w", pady=(0, 4))

        txt_box_frame = tk.Frame(left_txt, bg=CARD_BG)
        txt_box_frame.pack(fill="both", expand=True)
        self.txt_direct = tk.Text(txt_box_frame, height=4, font=(FONT_FAMILY, 9), wrap="word", relief="solid", bd=1)
        sc_d = ttk.Scrollbar(txt_box_frame, orient="vertical", command=self.txt_direct.yview)
        self.txt_direct.configure(yscrollcommand=sc_d.set)
        self.txt_direct.pack(side="left", fill="both", expand=True)
        sc_d.pack(side="right", fill="y")

        right_btns = tk.Frame(tab_text, bg=CARD_BG, padx=10)
        right_btns.pack(side="right", fill="y")

        self.btn_analyze_text = tk.Button(
            right_btns, text="▶ Phân tích ngay", font=(FONT_FAMILY, 9, "bold"),
            bg=PRIMARY, fg="#FFFFFF", relief="flat", width=18, pady=6, cursor="hand2",
            command=self._run_direct_text,
        )
        self.btn_analyze_text.pack(pady=(16, 4))

        self.btn_sample = tk.Button(
            right_btns, text="📋 Nạp mẫu kiểm thử", font=(FONT_FAMILY, 9),
            bg="#E2E8F0", fg=TEXT_DARK, relief="flat", width=18, pady=4, cursor="hand2",
            command=self._fill_sample_reviews,
        )
        self.btn_sample.pack(pady=2)

        self.btn_clear_input = tk.Button(
            right_btns, text="Xóa ô nhập", font=(FONT_FAMILY, 9),
            bg="#F1F5F9", fg=TEXT_MUTED, relief="flat", width=18, pady=4, cursor="hand2",
            command=lambda: self.txt_direct.delete("1.0", "end"),
        )
        self.btn_clear_input.pack(pady=2)

        # Tab 2: Tải tệp
        tab_file = tk.Frame(self.input_notebook, bg=CARD_BG, padx=12, pady=14)
        self.input_notebook.add(tab_file, text="📂 Tải tệp đánh giá (.csv, .txt, .xlsx)")

        tk.Label(
            tab_file,
            text="Chọn tệp xuất đánh giá từ sàn TMĐT hoặc CSKH (.csv, .txt, .xlsx). Chương trình sẽ mở hộp thoại xem trước & ánh xạ cột.",
            font=(FONT_FAMILY, 9),
            bg=CARD_BG,
            fg=TEXT_DARK,
        ).pack(side="left")

        self.btn_open_file = tk.Button(
            tab_file, text="📂 Chọn tệp để phân tích...", font=(FONT_FAMILY, 9, "bold"),
            bg=PRIMARY, fg="#FFFFFF", relief="flat", padx=16, pady=8, cursor="hand2",
            command=self._open_file_dialog,
        )
        self.btn_open_file.pack(side="right")

    def _build_progress_bar(self):
        bar_frm = tk.Frame(self.root, bg=BG_APP, padx=12, pady=2)
        bar_frm.pack(fill="x")

        self.progress_var = tk.DoubleVar(value=0.0)
        self.progressbar = ttk.Progressbar(bar_frm, variable=self.progress_var, maximum=100.0, mode="determinate")
        self.progressbar.pack(side="left", fill="x", expand=True, padx=(0, 10))

        self.progress_lbl = tk.Label(
            bar_frm, text="Chưa chạy phân tích", font=(FONT_FAMILY, 9), bg=BG_APP, fg=TEXT_MUTED, width=36, anchor="e"
        )
        self.progress_lbl.pack(side="left", padx=(0, 8))

        self.btn_cancel = tk.Button(
            bar_frm, text="⏹ Hủy", font=(FONT_FAMILY, 9, "bold"), bg="#FEE2E2", fg=DANGER,
            relief="flat", padx=12, pady=2, state="disabled", command=self._cancel_run
        )
        self.btn_cancel.pack(side="right")

    def _build_workspace_tabs(self):
        self.main_notebook = ttk.Notebook(self.root)
        self.main_notebook.pack(fill="both", expand=True, padx=12, pady=(4, 10))

        # TAB A: Bảng kết quả & xử lý khiếu nại
        self.tab_table = tk.Frame(self.main_notebook, bg=BG_APP)
        self.main_notebook.add(self.tab_table, text="📋 Bảng kết quả & Xử lý khiếu nại")
        self._build_table_tab()

        # TAB B: Thống kê & Biểu đồ
        self.tab_charts = tk.Frame(self.main_notebook, bg=BG_APP)
        self.main_notebook.add(self.tab_charts, text="📈 Thống kê & Biểu đồ")
        self._build_charts_tab()

        # TAB C: Kiểm chứng độ chính xác
        self.tab_verify = tk.Frame(self.main_notebook, bg=BG_APP)
        self.main_notebook.add(self.tab_verify, text="🧪 Kiểm chứng & Đối chiếu")
        self._build_verify_tab()

    # ── TAB A: BẢNG KẾT QUẢ & CHI TIẾT TRẢ LỜI ────────────────────────────
    def _build_table_tab(self):
        # Thanh lọc & hành động
        flt = tk.Frame(self.tab_table, bg=CARD_BG, padx=10, pady=8, highlightthickness=1, highlightbackground=BORDER_COLOR)
        flt.pack(fill="x", pady=(6, 4))

        self.flt_sent_var = tk.StringVar(value="Tất cả")
        self.flt_emo_var = tk.StringVar(value="Tất cả")
        self.flt_topic_var = tk.StringVar(value="Tất cả")
        self.flt_mismatch_var = tk.StringVar(value="Tất cả")
        self.flt_status_var = tk.StringVar(value="Tất cả")
        self.sort_var = tk.StringVar(value="Ưu tiên giảm dần")
        self.search_var = tk.StringVar()

        row1 = tk.Frame(flt, bg=CARD_BG)
        row1.pack(fill="x")

        def _add_combo(parent, label, var, values, w=15):
            tk.Label(parent, text=label, bg=CARD_BG, font=(FONT_FAMILY, 8, "bold"), fg=TEXT_MUTED).pack(side="left", padx=(0, 3))
            cb = ttk.Combobox(parent, textvariable=var, values=values, state="readonly", width=w)
            cb.pack(side="left", padx=(0, 8))
            cb.bind("<<ComboboxSelected>>", lambda _e: self._apply_filters(reset_page=True))
            return cb

        sent_vals = ["Tất cả"] + [SENTIMENT_DISPLAY[k] for k in SENTIMENT_MAP.keys()] + [
            "Trung tính / Không rõ", "Chỉ có số sao", "Không đủ nội dung"
        ]
        emo_vals = ["Tất cả"] + [EMOTION_DISPLAY[k] for k in EMOTION_MAP.keys()] + [
            "Không rõ", "Chỉ có số sao", "Không đủ nội dung"
        ]
        self.cb_flt_sent = _add_combo(row1, "Sắc thái:", self.flt_sent_var, sent_vals, 17)
        self.cb_flt_emo = _add_combo(row1, "Cảm xúc:", self.flt_emo_var, emo_vals, 14)
        self.cb_flt_topic = _add_combo(row1, "Chủ đề:", self.flt_topic_var, ["Tất cả"], 14)
        _add_combo(row1, "Lệch sao:", self.flt_mismatch_var, ["Tất cả", "Có lệch sao", "Lệch cao", "Khớp"], 13)
        _add_combo(row1, "Xử lý:", self.flt_status_var, ["Tất cả", "Chưa xử lý", "Đã xử lý"], 11)
        _add_combo(
            row1, "Sắp xếp:", self.sort_var,
            ["Ưu tiên giảm dần", "STT tăng dần", "Độ tin cậy tăng dần", "Số sao tăng dần"], 16
        )

        row2 = tk.Frame(flt, bg=CARD_BG, pady=4)
        row2.pack(fill="x", pady=(4, 0))

        tk.Label(row2, text="Tìm từ khóa:", bg=CARD_BG, font=(FONT_FAMILY, 8, "bold"), fg=TEXT_MUTED).pack(side="left", padx=(0, 4))
        ent_search = ttk.Entry(row2, textvariable=self.search_var, width=24)
        ent_search.pack(side="left", padx=(0, 6))
        ent_search.bind("<KeyRelease>", lambda _e: self._apply_filters(reset_page=True))

        self.btn_urgent = tk.Button(
            row2, text="🔥 Chỉ xem cần xử lý gấp", font=(FONT_FAMILY, 8, "bold"),
            bg="#FEE2E2", fg=DANGER, relief="flat", padx=10, pady=3, cursor="hand2",
            command=self._toggle_urgent_only,
        )
        self.btn_urgent.pack(side="left", padx=(0, 6))

        tk.Button(
            row2, text="Xóa lọc", font=(FONT_FAMILY, 8), bg="#F1F5F9", fg=TEXT_DARK,
            relief="flat", padx=8, pady=3, command=self._reset_filters
        ).pack(side="left", padx=(0, 12))

        # Hành động bên phải row2
        tk.Button(
            row2, text="📊 Xuất Excel", font=(FONT_FAMILY, 8, "bold"), bg="#DCFCE7", fg=SUCCESS,
            relief="flat", padx=10, pady=3, cursor="hand2", command=lambda: self._export_data("xlsx")
        ).pack(side="right", padx=(4, 0))
        tk.Button(
            row2, text="💾 Xuất CSV (BOM)", font=(FONT_FAMILY, 8, "bold"), bg="#E0E7FF", fg=PRIMARY,
            relief="flat", padx=10, pady=3, cursor="hand2", command=lambda: self._export_data("csv")
        ).pack(side="right", padx=(4, 0))
        tk.Button(
            row2, text="✓✓ Đã xử lý (đang lọc)", font=(FONT_FAMILY, 8), bg="#F1F5F9", fg=TEXT_DARK,
            relief="flat", padx=8, pady=3, command=self._mark_filtered_processed
        ).pack(side="right", padx=(4, 0))
        tk.Button(
            row2, text="✓ Đã xử lý (đang chọn)", font=(FONT_FAMILY, 8), bg="#F1F5F9", fg=TEXT_DARK,
            relief="flat", padx=8, pady=3, command=self._mark_selected_processed
        ).pack(side="right", padx=(4, 0))

        # PanedWindow: Treeview ở trên, Chi tiết & Trả lời ở dưới
        paned = ttk.PanedWindow(self.tab_table, orient="vertical")
        paned.pack(fill="both", expand=True)

        # Khung Treeview
        tbl_wrap = tk.Frame(paned, bg=CARD_BG)
        paned.add(tbl_wrap, weight=3)

        cols = ("stt", "text", "star", "sentiment", "conf", "emotion", "topics", "mismatch", "priority", "reply", "status")
        self.tree = ttk.Treeview(tbl_wrap, columns=cols, show="headings", selectmode="extended")

        headers = [
            ("stt", "STT", 48, "center"),
            ("text", "Văn bản", 290, "w"),
            ("star", "Sao", 48, "center"),
            ("sentiment", "Sắc thái", 115, "center"),
            ("conf", "Tin cậy", 68, "center"),
            ("emotion", "Cảm xúc", 95, "center"),
            ("topics", "Chủ đề", 130, "w"),
            ("mismatch", "Lệch sao", 125, "center"),
            ("priority", "Mức ưu tiên", 95, "center"),
            ("reply", "Gợi ý trả lời", 210, "w"),
            ("status", "Đã xử lý", 82, "center"),
        ]
        for cid, htext, w, anch in headers:
            self.tree.heading(cid, text=htext)
            self.tree.column(cid, width=w, anchor=anch, minwidth=40)

        self.tree.tag_configure("urgent", background="#FEF2F2")
        self.tree.tag_configure("high", background="#FFF7ED")
        self.tree.tag_configure("done", background="#F0FDF4", foreground="#475569")
        self.tree.tag_configure("invalid", background="#F8FAFC", foreground="#64748B")

        sc_y = ttk.Scrollbar(tbl_wrap, orient="vertical", command=self.tree.yview)
        sc_x = ttk.Scrollbar(tbl_wrap, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=sc_y.set, xscrollcommand=sc_x.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        sc_y.grid(row=0, column=1, sticky="ns")
        sc_x.grid(row=1, column=0, sticky="ew")
        tbl_wrap.grid_rowconfigure(0, weight=1)
        tbl_wrap.grid_columnconfigure(0, weight=1)
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)

        # Thanh phân trang
        pag = tk.Frame(tbl_wrap, bg="#F8FAFC", pady=3, padx=8)
        pag.grid(row=2, column=0, columnspan=2, sticky="ew")
        self.page_info_lbl = tk.Label(pag, text="0 kết quả", font=(FONT_FAMILY, 8), bg="#F8FAFC", fg=TEXT_MUTED)
        self.page_info_lbl.pack(side="left")
        tk.Button(pag, text="Sau ▶", font=(FONT_FAMILY, 8), relief="flat", bg="#E2E8F0", command=self._next_page).pack(side="right", padx=2)
        self.page_num_lbl = tk.Label(pag, text="Trang 1/1", font=(FONT_FAMILY, 8, "bold"), bg="#F8FAFC", fg=TEXT_DARK)
        self.page_num_lbl.pack(side="right", padx=8)
        tk.Button(pag, text="◀ Trước", font=(FONT_FAMILY, 8), relief="flat", bg="#E2E8F0", command=self._prev_page).pack(side="right", padx=2)

        # Khung chi tiết & soạn trả lời
        detail = tk.Frame(paned, bg=CARD_BG, padx=10, pady=8, highlightthickness=1, highlightbackground=BORDER_COLOR)
        paned.add(detail, weight=2)
        detail.grid_columnconfigure(0, weight=1)
        detail.grid_columnconfigure(1, weight=1)
        detail.grid_rowconfigure(1, weight=1)

        # Bên trái: Văn bản đầy đủ + thông số
        tk.Label(detail, text="Chi tiết đánh giá đã chọn:", font=(FONT_FAMILY, 9, "bold"), bg=CARD_BG, fg=TEXT_DARK).grid(
            row=0, column=0, sticky="w"
        )
        self.detail_meta_lbl = tk.Label(
            detail, text="Nhấp vào một dòng trong bảng để xem toàn văn và chỉnh sửa gợi ý trả lời.",
            font=(FONT_FAMILY, 8), bg=CARD_BG, fg=TEXT_MUTED, anchor="w"
        )
        self.detail_meta_lbl.grid(row=2, column=0, sticky="ew", pady=(4, 0))

        self.txt_detail = tk.Text(detail, height=5, font=(FONT_FAMILY, 9), wrap="word", bg="#F8FAFC", relief="solid", bd=1)
        self.txt_detail.grid(row=1, column=0, sticky="nsew", padx=(0, 10), pady=(4, 0))
        self.txt_detail.configure(state="disabled")

        # Bên phải: Soạn & sao chép câu trả lời
        rep_hdr = tk.Frame(detail, bg=CARD_BG)
        rep_hdr.grid(row=0, column=1, sticky="ew")
        tk.Label(rep_hdr, text="Gợi ý trả lời (không tự gửi):", font=(FONT_FAMILY, 9, "bold"), bg=CARD_BG, fg=TEXT_DARK).pack(side="left")

        self.tone_var = tk.StringVar(value="Thân thiện")
        cb_tone = ttk.Combobox(rep_hdr, textvariable=self.tone_var, values=["Thân thiện", "Trang trọng"], state="readonly", width=12)
        cb_tone.pack(side="right", padx=(4, 0))
        cb_tone.bind("<<ComboboxSelected>>", lambda _e: self._regenerate_selected_reply())

        self.cust_name_var = tk.StringVar(value="bạn")
        ttk.Entry(rep_hdr, textvariable=self.cust_name_var, width=10).pack(side="right", padx=(4, 4))
        tk.Label(rep_hdr, text="Tên khách:", font=(FONT_FAMILY, 8), bg=CARD_BG, fg=TEXT_MUTED).pack(side="right")

        self.txt_reply = tk.Text(detail, height=5, font=(FONT_FAMILY, 9), wrap="word", relief="solid", bd=1)
        self.txt_reply.grid(row=1, column=1, sticky="nsew", pady=(4, 0))

        rep_btns = tk.Frame(detail, bg=CARD_BG)
        rep_btns.grid(row=2, column=1, sticky="ew", pady=(4, 0))
        self.copy_feedback_lbl = tk.Label(rep_btns, text="", font=(FONT_FAMILY, 8, "bold"), bg=CARD_BG, fg=SUCCESS)
        self.copy_feedback_lbl.pack(side="left")

        tk.Button(
            rep_btns, text="✓ Đánh dấu Đã xử lý", font=(FONT_FAMILY, 8, "bold"), bg="#DCFCE7", fg=SUCCESS,
            relief="flat", padx=10, pady=3, command=self._toggle_current_processed
        ).pack(side="right", padx=(6, 0))
        tk.Button(
            rep_btns, text="📋 Sao chép câu trả lời", font=(FONT_FAMILY, 8, "bold"), bg=PRIMARY, fg="#FFFFFF",
            relief="flat", padx=12, pady=3, command=self._copy_reply
        ).pack(side="right", padx=(6, 0))
        tk.Button(
            rep_btns, text="↻ Tạo lại gợi ý", font=(FONT_FAMILY, 8), bg="#E2E8F0", fg=TEXT_DARK,
            relief="flat", padx=8, pady=3, command=self._regenerate_selected_reply
        ).pack(side="right")

    # ── TAB B: THỐNG KÊ & BIỂU ĐỒ ─────────────────────────────────────────
    def _build_charts_tab(self):
        # 4 thẻ KPI
        kpi_row = tk.Frame(self.tab_charts, bg=BG_APP, pady=6)
        kpi_row.pack(fill="x")
        for i in range(4):
            kpi_row.grid_columnconfigure(i, weight=1)

        self.kpi_labels = []
        kpi_defs = [
            ("TỔNG ĐÁNH GIÁ", PRIMARY),
            ("CẦN XỬ LÝ GẤP (KHẨN CẤP / CAO)", DANGER),
            ("ĐÃ XỬ LÝ", SUCCESS),
            ("ĐIỂM SAO TRUNG BÌNH", WARN),
        ]
        for idx, (title, color) in enumerate(kpi_defs):
            card = tk.Frame(kpi_row, bg=CARD_BG, padx=14, pady=10, highlightthickness=1, highlightbackground=BORDER_COLOR)
            card.grid(row=0, column=idx, sticky="ew", padx=(0 if idx == 0 else 6, 0))
            tk.Label(card, text=title, font=(FONT_FAMILY, 8, "bold"), bg=CARD_BG, fg=TEXT_MUTED).pack(anchor="w")
            val_lbl = tk.Label(card, text="0", font=(FONT_FAMILY, 16, "bold"), bg=CARD_BG, fg=color)
            val_lbl.pack(anchor="w", pady=(2, 0))
            sub_lbl = tk.Label(card, text="", font=(FONT_FAMILY, 8), bg=CARD_BG, fg=TEXT_MUTED)
            sub_lbl.pack(anchor="w")
            self.kpi_labels.append((val_lbl, sub_lbl))

        # Thanh chuyển chế độ biểu đồ
        mode_bar = tk.Frame(self.tab_charts, bg=BG_APP, pady=2)
        mode_bar.pack(fill="x")
        tk.Button(
            mode_bar, text="Biểu đồ Tổng quan (Sắc thái / Cảm xúc / Chủ đề / Từ khóa)",
            font=(FONT_FAMILY, 8, "bold"), bg="#E0E7FF", fg=PRIMARY, relief="flat", padx=12, pady=4,
            command=lambda: self._switch_chart_mode("overview")
        ).pack(side="left", padx=(0, 6))
        tk.Button(
            mode_bar, text="Xu hướng theo Thời gian & Theo Sản phẩm",
            font=(FONT_FAMILY, 8, "bold"), bg="#E2E8F0", fg=TEXT_DARK, relief="flat", padx=12, pady=4,
            command=lambda: self._switch_chart_mode("trends")
        ).pack(side="left")
        tk.Label(
            mode_bar, text="* Thống kê tự cập nhật theo bộ lọc đang chọn ở Tab Bảng kết quả",
            font=(FONT_FAMILY, 8, "italic"), bg=BG_APP, fg=TEXT_MUTED
        ).pack(side="right")

        # Khung Matplotlib
        self.fig = Figure(figsize=(10, 5.2), dpi=100, facecolor="#FFFFFF")
        self.chart_canvas = FigureCanvasTkAgg(self.fig, master=self.tab_charts)
        self.chart_canvas.get_tk_widget().pack(fill="both", expand=True, pady=(4, 0))

    # ── TAB C: KIỂM CHỨNG ĐỘ CHÍNH XÁC ────────────────────────────────────
    def _build_verify_tab(self):
        note = tk.Frame(self.tab_verify, bg="#FEF3C7", padx=12, pady=8, highlightthickness=1, highlightbackground="#F59E0B")
        note.pack(fill="x", pady=(6, 6))
        tk.Label(
            note,
            text="Lưu ý quan trọng: 'Độ tin cậy (%)' hiển thị trong bảng là xác suất đầu ra (softmax) của mô hình PhoBERT, "
                 "KHÔNG phải xác suất dự đoán đúng thực tế. Hãy đối chiếu với số sao hoặc nạp tập gán nhãn tay để kiểm chứng.",
            font=(FONT_FAMILY, 9, "bold"),
            bg="#FEF3C7",
            fg="#92400E",
            wraplength=1150,
            justify="left",
        ).pack(anchor="w")

        top_btns = tk.Frame(self.tab_verify, bg=BG_APP, pady=4)
        top_btns.pack(fill="x")
        tk.Button(
            top_btns, text="🔄 Cập nhật đối chiếu Số sao ↔ Sắc thái (dữ liệu hiện tại)",
            font=(FONT_FAMILY, 9, "bold"), bg="#E0E7FF", fg=PRIMARY, relief="flat", padx=12, pady=5,
            command=self._refresh_verify_tab
        ).pack(side="left", padx=(0, 8))

        self.btn_load_eval = tk.Button(
            top_btns, text="📂 Nạp tệp đã gán nhãn tay (100–200 mẫu) để đo Accuracy & Confusion Matrix",
            font=(FONT_FAMILY, 9, "bold"), bg=PRIMARY, fg="#FFFFFF", relief="flat", padx=14, pady=5,
            command=self._run_manual_eval_file
        )
        self.btn_load_eval.pack(side="left")

        self.txt_verify = tk.Text(self.tab_verify, font=("Consolas", 9), wrap="word", bg=CARD_BG, relief="solid", bd=1)
        sc_v = ttk.Scrollbar(self.tab_verify, orient="vertical", command=self.txt_verify.yview)
        self.txt_verify.configure(yscrollcommand=sc_v.set)
        self.txt_verify.pack(side="left", fill="both", expand=True, pady=(4, 0))
        sc_v.pack(side="right", fill="y", pady=(4, 0))

    # ── TẢI MÔ HÌNH & POLLING HÀNG ĐỢI ─────────────────────────────────────
    def _load_model_async(self):
        def worker():
            try:
                pred = BertPredictor()
                self.msg_queue.put(("model_ok", pred))
            except Exception as exc:
                self.msg_queue.put(("model_err", str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def _poll_queue(self):
        try:
            while True:
                msg = self.msg_queue.get_nowait()
                kind = msg[0]
                if kind == "model_ok":
                    self.predictor = msg[1]
                    self.model_ready = True
                    dev = "GPU (CUDA)" if str(self.predictor.device).startswith("cuda") else "CPU"
                    self.model_status_lbl.configure(text=f"● Sẵn sàng [{dev}]", fg="#4ADE80")
                elif kind == "model_err":
                    self.model_status_lbl.configure(text="● Lỗi tải model", fg="#F87171")
                    messagebox.showerror("Lỗi tải mô hình PhoBERT", msg[1])
                elif kind == "progress":
                    done, total, elapsed = msg[1], msg[2], msg[3]
                    pct = (done / total * 100.0) if total else 0.0
                    self.progress_var.set(pct)
                    eta = ((elapsed / done) * (total - done)) if done > 0 else 0.0
                    self.progress_lbl.configure(text=f"Đã xử lý {done:,}/{total:,}, còn khoảng {eta:.1f} giây")
                elif kind == "done":
                    records, cancelled, elapsed = msg[1], msg[2], msg[3]
                    self._on_analysis_finished(records, cancelled, elapsed)
                elif kind == "error":
                    self._on_analysis_error(msg[1])
                elif kind == "eval_done":
                    self._display_manual_eval_result(msg[1])
                elif kind == "eval_err":
                    self._set_running_state(False)
                    messagebox.showerror("Lỗi kiểm chứng", msg[1])
        except queue.Empty:
            pass
        self.root.after(80, self._poll_queue)

    def _set_running_state(self, running: bool):
        self.is_running = running
        st = "disabled" if running else "normal"
        for btn in (self.btn_analyze_text, self.btn_sample, self.btn_clear_input, self.btn_open_file, self.btn_load_eval):
            btn.configure(state=st)
        self.btn_cancel.configure(state="normal" if running else "disabled")

    def _cancel_run(self):
        if self.is_running:
            self.stop_event.set()
            self.progress_lbl.configure(text="Đang dừng sau batch hiện tại...")
            self.btn_cancel.configure(state="disabled")

    # ── CHẠY PHÂN TÍCH TỪ Ô NHẬP HOẶC FILE ────────────────────────────────
    def _fill_sample_reviews(self):
        self.txt_direct.delete("1.0", "end")
        self.txt_direct.insert("1.0", "\n".join(SAMPLE_REVIEWS))

    def _run_direct_text(self):
        raw = self.txt_direct.get("1.0", "end").splitlines()
        # Giữ cả dòng trống nếu người dùng cố tình nhập để test biên, trừ dòng cuối rỗng do Text widget
        if raw and raw[-1] == "":
            raw = raw[:-1]
        if not raw:
            messagebox.showwarning("Chưa có dữ liệu", "Vui lòng nhập ít nhất 1 đánh giá để phân tích.")
            return
        rows_meta = [{"text": line, "star": None, "date": "", "product": ""} for line in raw]
        self._start_batch_analysis(rows_meta)

    def _open_file_dialog(self):
        if not self.model_ready:
            messagebox.showwarning("Đang tải mô hình", "Vui lòng đợi mô hình PhoBERT tải xong.")
            return
        path = filedialog.askopenfilename(
            title="Chọn tệp dữ liệu đánh giá",
            filetypes=[("Tệp dữ liệu", "*.csv *.xlsx *.xlsm *.txt"), ("CSV", "*.csv"), ("Excel", "*.xlsx *.xlsm"), ("Text", "*.txt")],
        )
        if not path:
            return

        dlg = ColumnMappingDialog(self.root, path, max_rows=self.max_rows)
        self.root.wait_window(dlg)
        if not dlg.result:
            return

        df, mapping = dlg.result
        rows_meta = []
        for _, row in df.iterrows():
            txt = str(row[mapping["text_col"]])
            star = parse_star(row[mapping["star_col"]]) if mapping["star_col"] else None
            date_s = str(row[mapping["date_col"]]).strip() if mapping["date_col"] else ""
            prod_s = str(row[mapping["product_col"]]).strip() if mapping["product_col"] else ""

            if mapping["skip_empty"] and not txt.strip() and star is None:
                continue
            rows_meta.append({"text": txt, "star": star, "date": date_s, "product": prod_s})

        if not rows_meta:
            messagebox.showwarning("Không có dòng hợp lệ", "Không có dòng đánh giá nào sau khi lọc dòng trống.")
            return

        self._start_batch_analysis(rows_meta)

    def _start_batch_analysis(self, rows_meta: list):
        if self.is_running:
            return
        if not self.model_ready or self.predictor is None:
            messagebox.showwarning("Đang tải mô hình", "Mô hình PhoBERT chưa sẵn sàng, vui lòng đợi vài giây.")
            return

        self.stop_event.clear()
        self.progress_var.set(0.0)
        self.progress_lbl.configure(text=f"Đang chuẩn bị phân tích {len(rows_meta):,} dòng...")
        self._set_running_state(True)

        threshold = self.low_conf_threshold
        emoji_mode = self.emoji_mode
        bs = self.batch_size
        shop_name = self.shop_name
        tone = self.tone_var.get()
        cust = self.cust_name_var.get()

        def worker():
            t0 = time.time()
            try:
                # Tách nhóm "Chỉ có số sao" trước để không đưa vào model
                star_only_map = {}
                model_indices = []
                model_texts = []

                for idx, meta in enumerate(rows_meta):
                    if is_star_only_row(meta["text"], meta["star"], emoji_mode=emoji_mode):
                        star_only_map[idx] = True
                    else:
                        model_indices.append(idx)
                        model_texts.append(meta["text"])

                total_all = len(rows_meta)
                model_results = []
                if model_texts:
                    def _cb(done_m, _tot_m):
                        # Ước tính số dòng hoàn thành tổng thể
                        done_est = done_m + len(star_only_map)
                        self.msg_queue.put(("progress", min(done_est, total_all), total_all, time.time() - t0))

                    model_results = self.predictor.predict_batch(
                        model_texts,
                        batch_size=bs,
                        progress_callback=_cb,
                        stop_event=self.stop_event,
                        low_conf_threshold=threshold,
                        emoji_mode=emoji_mode,
                    )

                # Ghép kết quả theo đúng thứ tự những mục đã xử lý
                model_res_by_orig = {
                    model_indices[j]: model_results[j] for j in range(len(model_results))
                }
                max_orig_idx = (
                    model_indices[len(model_results) - 1]
                    if (self.stop_event.is_set() and model_results)
                    else (len(rows_meta) - 1 if not self.stop_event.is_set() else -1)
                )

                final_records = []
                for idx, meta in enumerate(rows_meta):
                    if self.stop_event.is_set() and idx > max_orig_idx and idx not in star_only_map:
                        break
                    if idx in star_only_map:
                        rec = {
                            "stt": idx + 1,
                            "text": meta["text"] or f"[{meta['star']} sao]",
                            "normalized_text": "",
                            "star": meta["star"],
                            "date": meta["date"],
                            "product": meta["product"],
                            "sentiment": "chỉ có số sao",
                            "raw_sentiment": "chỉ có số sao",
                            "sentiment_conf": 1.0,
                            "emotion": "chỉ có số sao",
                            "raw_emotion": "chỉ có số sao",
                            "emotion_conf": 1.0,
                            "topics": ["Chung"],
                            "star_mismatch": "",
                            "edge_notes": "Chỉ có số sao",
                            "processed": False,
                        }
                    else:
                        mr = model_res_by_orig.get(idx)
                        if mr is None:
                            continue
                        topics = (
                            self.topic_classifier.classify(mr["text"], mr["normalized_text"])
                            if mr["status"] == "OK"
                            else ["Chung"]
                        )
                        mismatch = detect_star_mismatch(meta["star"], mr["raw_sentiment"])
                        notes = []
                        if mr["status"] != "OK":
                            notes.append(mr["status"])
                        if mr["truncated"]:
                            notes.append("Đã cắt bớt (>128 token)")
                        if mr["is_duplicate"]:
                            notes.append("Trùng lặp")
                        if mr["low_conf"]:
                            notes.append("Tin cậy thấp")

                        rec = {
                            "stt": idx + 1,
                            "text": mr["text"],
                            "normalized_text": mr["normalized_text"],
                            "star": meta["star"],
                            "date": meta["date"],
                            "product": meta["product"],
                            "sentiment": mr["sentiment"],
                            "raw_sentiment": mr["raw_sentiment"],
                            "sentiment_conf": mr["sentiment_conf"],
                            "emotion": mr["emotion"],
                            "raw_emotion": mr["raw_emotion"],
                            "emotion_conf": mr["emotion_conf"],
                            "topics": topics,
                            "star_mismatch": mismatch,
                            "edge_notes": "; ".join(notes),
                            "processed": False,
                        }

                    u_score, u_level = compute_urgency(
                        rec["sentiment"], rec["raw_sentiment"], rec["emotion"],
                        rec["sentiment_conf"], rec["star_mismatch"], rec["star"]
                    )
                    rec["urgency_score"] = u_score
                    rec["priority_level"] = u_level
                    rec["reply"] = generate_reply(
                        rec["sentiment"], rec["emotion"], rec["topics"],
                        tone=tone, shop_name=shop_name, customer_name=cust,
                    )
                    final_records.append(rec)

                self.msg_queue.put(("done", final_records, self.stop_event.is_set(), time.time() - t0))
            except Exception as exc:
                self.msg_queue.put(("error", str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def _on_analysis_finished(self, records, cancelled, elapsed):
        self._set_running_state(False)
        self.all_records = records
        self.selected_record_stt = None

        topic_names = sorted({t for r in records for t in r.get("topics", [])})
        self.cb_flt_topic["values"] = ["Tất cả"] + topic_names
        self.flt_topic_var.set("Tất cả")

        self.progress_var.set(100.0 if not cancelled else self.progress_var.get())
        prefix = "Đã hủy — giữ" if cancelled else "Hoàn tất"
        self.progress_lbl.configure(text=f"{prefix} {len(records):,} dòng ({elapsed:.1f}s)")

        self._apply_filters(reset_page=True)
        self._refresh_verify_tab()

    def _on_analysis_error(self, err_msg):
        self._set_running_state(False)
        self.progress_lbl.configure(text="Lỗi khi phân tích")
        messagebox.showerror("Lỗi phân tích", f"Đã xảy ra lỗi trong quá trình suy luận:\n{err_msg}")

    # ── LỌC, SẮP XẾP, PHÂN TRANG & HIỂN THỊ BẢNG ───────────────────────────
    def _on_industry_change(self, _event=None):
        self.topic_classifier.set_industry(self.industry_var.get())
        self.reclassify_topics_and_refresh()

    def _open_settings(self):
        SettingsDialog(self.root, self)

    def reclassify_topics_and_refresh(self):
        if not self.all_records:
            return
        for r in self.all_records:
            if r["sentiment"] not in ("không đủ nội dung", "chỉ có số sao"):
                r["topics"] = self.topic_classifier.classify(r["text"], r["normalized_text"])
                r["reply"] = generate_reply(
                    r["sentiment"], r["emotion"], r["topics"],
                    tone=self.tone_var.get(), shop_name=self.shop_name, customer_name=self.cust_name_var.get(),
                )
        topic_names = sorted({t for r in self.all_records for t in r.get("topics", [])})
        self.cb_flt_topic["values"] = ["Tất cả"] + topic_names
        self._apply_filters(reset_page=False)

    def _toggle_urgent_only(self):
        self.urgent_only = not self.urgent_only
        if self.urgent_only:
            self.btn_urgent.configure(bg=DANGER, fg="#FFFFFF")
        else:
            self.btn_urgent.configure(bg="#FEE2E2", fg=DANGER)
        self._apply_filters(reset_page=True)

    def _reset_filters(self):
        self.flt_sent_var.set("Tất cả")
        self.flt_emo_var.set("Tất cả")
        self.flt_topic_var.set("Tất cả")
        self.flt_mismatch_var.set("Tất cả")
        self.flt_status_var.set("Tất cả")
        self.search_var.set("")
        self.urgent_only = False
        self.btn_urgent.configure(bg="#FEE2E2", fg=DANGER)
        self._apply_filters(reset_page=True)

    def _apply_filters(self, reset_page=False):
        s_flt = self.flt_sent_var.get()
        e_flt = self.flt_emo_var.get()
        t_flt = self.flt_topic_var.get()
        m_flt = self.flt_mismatch_var.get()
        st_flt = self.flt_status_var.get()
        kw = self.search_var.get().strip().lower()

        out = []
        for r in self.all_records:
            s_disp = SENTIMENT_DISPLAY.get(r["sentiment"], r["sentiment"])
            e_disp = EMOTION_DISPLAY.get(r["emotion"], r["emotion"])

            if s_flt != "Tất cả" and s_disp != s_flt:
                continue
            if e_flt != "Tất cả" and e_disp != e_flt:
                continue
            if t_flt != "Tất cả" and t_flt not in r["topics"]:
                continue
            if m_flt == "Có lệch sao" and not r["star_mismatch"].startswith("Lệch"):
                continue
            if m_flt == "Lệch cao" and not r["star_mismatch"].startswith("Lệch cao"):
                continue
            if m_flt == "Khớp" and r["star_mismatch"] != "Khớp":
                continue
            if st_flt == "Đã xử lý" and not r["processed"]:
                continue
            if st_flt == "Chưa xử lý" and r["processed"]:
                continue
            if self.urgent_only:
                is_urg = (
                    r["sentiment"] in ("rất tiêu cực", "tiêu cực")
                    or r["emotion"] in ("tức giận", "sợ hãi")
                    or r["star_mismatch"].startswith("Lệch cao")
                )
                if not is_urg:
                    continue
            if kw and kw not in r["text"].lower():
                continue
            out.append(r)

        # Sắp xếp
        sort_mode = self.sort_var.get()
        if sort_mode == "Ưu tiên giảm dần":
            out.sort(key=lambda x: (-x["urgency_score"], x["stt"]))
        elif sort_mode == "STT tăng dần":
            out.sort(key=lambda x: x["stt"])
        elif sort_mode == "Độ tin cậy tăng dần":
            out.sort(key=lambda x: (x["sentiment_conf"], x["stt"]))
        elif sort_mode == "Số sao tăng dần":
            out.sort(key=lambda x: (99 if x["star"] is None else x["star"], x["stt"]))

        self.filtered_records = out
        if reset_page:
            self.current_page = 1

        self._render_table_page()
        self._update_kpis_and_charts()

    def _render_table_page(self):
        self.tree.delete(*self.tree.get_children())
        total = len(self.filtered_records)
        total_pages = max(1, math.ceil(total / PAGE_SIZE))
        self.current_page = max(1, min(self.current_page, total_pages))

        start = (self.current_page - 1) * PAGE_SIZE
        end = min(total, start + PAGE_SIZE)
        page_rows = self.filtered_records[start:end]

        for r in page_rows:
            s_disp = SENTIMENT_DISPLAY.get(r["sentiment"], r["sentiment"])
            e_disp = EMOTION_DISPLAY.get(r["emotion"], r["emotion"])
            conf_str = f"{r['sentiment_conf']*100:.0f}%" if r["sentiment"] not in ("không đủ nội dung", "chỉ có số sao") else "—"
            star_str = f"{r['star']:g}★" if r["star"] is not None else "—"
            prio_str = f"{r['priority_level']} ({r['urgency_score']})"
            status_str = "✓ Đã xử lý" if r["processed"] else "Chưa"

            if r["processed"]:
                tag = "done"
            elif r["sentiment"] in ("không đủ nội dung", "chỉ có số sao"):
                tag = "invalid"
            elif r["priority_level"] == "Khẩn cấp":
                tag = "urgent"
            elif r["priority_level"] == "Cao":
                tag = "high"
            else:
                tag = ""

            txt_short = r["text"].replace("\n", " ")
            if len(txt_short) > 90:
                txt_short = txt_short[:87] + "..."
            rep_short = r["reply"].replace("\n", " ")
            if len(rep_short) > 65:
                rep_short = rep_short[:62] + "..."

            self.tree.insert(
                "",
                "end",
                iid=str(r["stt"]),
                values=(
                    r["stt"],
                    txt_short,
                    star_str,
                    s_disp,
                    conf_str,
                    e_disp,
                    ", ".join(r["topics"]),
                    r["star_mismatch"] or "—",
                    prio_str,
                    rep_short,
                    status_str,
                ),
                tags=(tag,) if tag else (),
            )

        self.page_info_lbl.configure(text=f"Hiển thị {start+1 if total else 0}–{end} / {total:,} kết quả (Tổng gốc: {len(self.all_records):,})")
        self.page_num_lbl.configure(text=f"Trang {self.current_page}/{total_pages}")

    def _prev_page(self):
        if self.current_page > 1:
            self.current_page -= 1
            self._render_table_page()

    def _next_page(self):
        total_pages = max(1, math.ceil(len(self.filtered_records) / PAGE_SIZE))
        if self.current_page < total_pages:
            self.current_page += 1
            self._render_table_page()

    def _get_record_by_stt(self, stt: int):
        for r in self.all_records:
            if r["stt"] == stt:
                return r
        return None

    def _on_tree_select(self, _event=None):
        sel = self.tree.selection()
        if not sel:
            return
        stt = int(sel[0])
        rec = self._get_record_by_stt(stt)
        if not rec:
            return
        self.selected_record_stt = stt

        self.txt_detail.configure(state="normal")
        self.txt_detail.delete("1.0", "end")
        self.txt_detail.insert("1.0", rec["text"])
        self.txt_detail.configure(state="disabled")

        meta_parts = [
            f"STT #{rec['stt']}",
            f"Sắc thái: {SENTIMENT_DISPLAY.get(rec['sentiment'], rec['sentiment'])} ({rec['sentiment_conf']*100:.0f}%)",
            f"Cảm xúc: {EMOTION_DISPLAY.get(rec['emotion'], rec['emotion'])} ({rec['emotion_conf']*100:.0f}%)",
            f"Chủ đề: {', '.join(rec['topics'])}",
        ]
        if rec["star"] is not None:
            meta_parts.append(f"Sao: {rec['star']:g}★ ({rec['star_mismatch']})")
        if rec["date"]:
            meta_parts.append(f"Ngày: {rec['date']}")
        if rec["product"]:
            meta_parts.append(f"SP/Đơn: {rec['product']}")
        if rec["edge_notes"]:
            meta_parts.append(f"Cờ: {rec['edge_notes']}")
        self.detail_meta_lbl.configure(text=" | ".join(meta_parts))

        self.txt_reply.delete("1.0", "end")
        self.txt_reply.insert("1.0", rec["reply"])
        self.copy_feedback_lbl.configure(text="")

    def _regenerate_selected_reply(self):
        if self.selected_record_stt is None:
            return
        rec = self._get_record_by_stt(self.selected_record_stt)
        if not rec:
            return
        rec["reply"] = generate_reply(
            rec["sentiment"],
            rec["emotion"],
            rec["topics"],
            tone=self.tone_var.get(),
            shop_name=self.shop_name,
            customer_name=self.cust_name_var.get(),
        )
        self.txt_reply.delete("1.0", "end")
        self.txt_reply.insert("1.0", rec["reply"])
        self._render_table_page()

    def _copy_reply(self):
        text = self.txt_reply.get("1.0", "end").strip()
        if not text:
            return
        # Lưu phần chỉnh sửa tay vào bản ghi hiện tại trước khi copy
        if self.selected_record_stt is not None:
            rec = self._get_record_by_stt(self.selected_record_stt)
            if rec:
                rec["reply"] = text
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.copy_feedback_lbl.configure(text="✓ Đã sao chép vào clipboard!")

    def _toggle_current_processed(self):
        if self.selected_record_stt is None:
            return
        rec = self._get_record_by_stt(self.selected_record_stt)
        if rec:
            rec["processed"] = not rec["processed"]
            rec["reply"] = self.txt_reply.get("1.0", "end").strip() or rec["reply"]
            self._apply_filters(reset_page=False)

    def _mark_selected_processed(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("Chưa chọn dòng", "Hãy chọn ít nhất 1 dòng trong bảng.")
            return
        for iid in sel:
            rec = self._get_record_by_stt(int(iid))
            if rec:
                rec["processed"] = True
        self._apply_filters(reset_page=False)

    def _mark_filtered_processed(self):
        if not self.filtered_records:
            return
        if messagebox.askyesno(
            "Xác nhận", f"Đánh dấu 'Đã xử lý' cho tất cả {len(self.filtered_records):,} dòng đang lọc?"
        ):
            for r in self.filtered_records:
                r["processed"] = True
            self._apply_filters(reset_page=False)

    # ── XUẤT BÁO CÁO CSV BOM / XLSX ────────────────────────────────────────
    def _export_data(self, fmt: str):
        if not self.all_records:
            messagebox.showinfo("Chưa có dữ liệu", "Vui lòng phân tích dữ liệu trước khi xuất.")
            return

        # Hộp thoại nhỏ chọn phạm vi xuất
        scope_win = tk.Toplevel(self.root)
        scope_win.title("Chọn phạm vi xuất báo cáo")
        scope_win.geometry("360x190")
        scope_win.configure(bg=CARD_BG)
        scope_win.transient(self.root)
        scope_win.grab_set()

        scope_var = tk.StringVar(value="filtered")
        tk.Label(scope_win, text="Chọn dữ liệu muốn xuất:", font=(FONT_FAMILY, 9, "bold"), bg=CARD_BG).pack(
            anchor="w", padx=14, pady=(12, 6)
        )
        for val, lbl in [
            ("filtered", f"Danh sách đang lọc ({len(self.filtered_records):,} dòng)"),
            ("all", f"Toàn bộ kết quả ({len(self.all_records):,} dòng)"),
            ("unprocessed", f"Chỉ các dòng chưa xử lý ({sum(1 for r in self.all_records if not r['processed']):,} dòng)"),
        ]:
            tk.Radiobutton(scope_win, text=lbl, variable=scope_var, value=val, bg=CARD_BG, font=(FONT_FAMILY, 9)).pack(
                anchor="w", padx=18, pady=2
            )

        chosen = {"ok": False}

        def _go():
            chosen["ok"] = True
            scope_win.destroy()

        tk.Button(
            scope_win, text="Tiếp tục chọn nơi lưu", bg=PRIMARY, fg="#FFFFFF",
            font=(FONT_FAMILY, 9, "bold"), relief="flat", padx=14, pady=5, command=_go
        ).pack(pady=12)
        self.root.wait_window(scope_win)
        if not chosen["ok"]:
            return

        sc = scope_var.get()
        if sc == "all":
            target = self.all_records
        elif sc == "unprocessed":
            target = [r for r in self.all_records if not r["processed"]]
        else:
            target = self.filtered_records

        if not target:
            messagebox.showwarning("Danh sách rỗng", "Không có dòng nào phù hợp phạm vi xuất.")
            return

        if fmt == "csv":
            out_path = filedialog.asksaveasfilename(
                defaultextension=".csv", filetypes=[("CSV UTF-8 BOM", "*.csv")], title="Lưu báo cáo CSV"
            )
            if out_path:
                export_csv_bom(target, out_path)
                messagebox.showinfo("Thành công", f"Đã xuất {len(target):,} dòng ra tệp CSV:\n{out_path}")
        else:
            out_path = filedialog.asksaveasfilename(
                defaultextension=".xlsx", filetypes=[("Excel Workbook", "*.xlsx")], title="Lưu báo cáo Excel"
            )
            if out_path:
                export_xlsx_multisheet(target, out_path)
                messagebox.showinfo("Thành công", f"Đã xuất {len(target):,} dòng (nhiều sheet) ra Excel:\n{out_path}")

    # ── THỐNG KÊ & BIỂU ĐỒ MATPLOTLIB ──────────────────────────────────────
    def _switch_chart_mode(self, mode: str):
        self.chart_mode = mode
        self._update_kpis_and_charts()

    def _update_kpis_and_charts(self):
        recs = self.filtered_records
        total = len(recs)
        urgent = sum(1 for r in recs if r["priority_level"] in ("Khẩn cấp", "Cao"))
        done = sum(1 for r in recs if r["processed"])
        stars = [r["star"] for r in recs if r["star"] is not None]
        avg_star = f"{sum(stars)/len(stars):.2f}★" if stars else "—"

        neg_cnt = sum(1 for r in recs if r["sentiment"] in ("tiêu cực", "rất tiêu cực"))
        neg_pct = (neg_cnt / total * 100.0) if total else 0.0

        self.kpi_labels[0][0].configure(text=f"{total:,}")
        self.kpi_labels[0][1].configure(text=f"Tiêu cực: {neg_cnt:,} ({neg_pct:.1f}%)")
        self.kpi_labels[1][0].configure(text=f"{urgent:,}")
        self.kpi_labels[1][1].configure(text="Ưu tiên Khẩn cấp / Cao")
        self.kpi_labels[2][0].configure(text=f"{done:,} / {total:,}")
        self.kpi_labels[2][1].configure(text=f"Còn lại: {total - done:,} chưa xử lý")
        self.kpi_labels[3][0].configure(text=avg_star)
        self.kpi_labels[3][1].configure(text=f"{len(stars):,} đánh giá có số sao" if stars else "Chưa ánh xạ cột sao")

        self.fig.clear()
        if not recs:
            ax = self.fig.add_subplot(111)
            ax.text(0.5, 0.5, "Chưa có dữ liệu để vẽ biểu đồ", ha="center", va="center", fontsize=11, color="#64748B")
            ax.axis("off")
            self.chart_canvas.draw_idle()
            return

        if self.chart_mode == "trends":
            self._draw_trend_charts(recs)
        else:
            self._draw_overview_charts(recs)
        self.fig.tight_layout(pad=2.0)
        self.chart_canvas.draw_idle()

    def _draw_overview_charts(self, recs):
        # 1. Tỷ lệ Sắc thái
        ax1 = self.fig.add_subplot(2, 2, 1)
        sent_order = ["rất tiêu cực", "tiêu cực", "trung tính", "tích cực", "rất tích cực", "trung tính / không rõ"]
        s_cnt = Counter(r["sentiment"] for r in recs)
        s_labels = [SENTIMENT_DISPLAY[k] for k in sent_order if s_cnt[k] > 0]
        s_vals = [s_cnt[k] for k in sent_order if s_cnt[k] > 0]
        s_colors_map = {
            "Rất tiêu cực": "#DC2626", "Tiêu cực": "#F87171", "Trung tính": "#94A3B8",
            "Tích cực": "#4ADE80", "Rất tích cực": "#16A34A", "Trung tính / Không rõ": "#CBD5E1",
        }
        if s_labels:
            bars = ax1.barh(s_labels, s_vals, color=[s_colors_map.get(lb, PRIMARY) for lb in s_labels])
            ax1.bar_label(bars, padding=3, fontsize=8)
        ax1.set_title("Phân bố Sắc thái", fontsize=10, fontweight="bold")
        ax1.tick_params(labelsize=8)

        # 2. Phân bố 5 Cảm xúc
        ax2 = self.fig.add_subplot(2, 2, 2)
        emo_order = ["hạnh phúc", "buồn bã", "sợ hãi", "tức giận", "ngạc nhiên", "không rõ"]
        e_cnt = Counter(r["emotion"] for r in recs)
        e_labels = [EMOTION_DISPLAY[k] for k in emo_order if e_cnt[k] > 0]
        e_vals = [e_cnt[k] for k in emo_order if e_cnt[k] > 0]
        if e_labels:
            bars2 = ax2.bar(e_labels, e_vals, color="#6366F1")
            ax2.bar_label(bars2, padding=2, fontsize=8)
        ax2.set_title("Phân bố Cảm xúc", fontsize=10, fontweight="bold")
        ax2.tick_params(axis="x", labelrotation=15, labelsize=8)
        ax2.tick_params(axis="y", labelsize=8)

        # 3. Chủ đề bị phàn nàn nhiều nhất (Tiêu cực / Rất tiêu cực)
        ax3 = self.fig.add_subplot(2, 2, 3)
        neg_topics = Counter(
            t for r in recs if r["sentiment"] in ("tiêu cực", "rất tiêu cực") for t in r["topics"]
        )
        if neg_topics:
            top_t = neg_topics.most_common(7)
            t_lbls = [k for k, _ in reversed(top_t)]
            t_vals = [v for _, v in reversed(top_t)]
            b3 = ax3.barh(t_lbls, t_vals, color="#F97316")
            ax3.bar_label(b3, padding=3, fontsize=8)
        else:
            ax3.text(0.5, 0.5, "Chưa có phàn nàn tiêu cực", ha="center", va="center", fontsize=9, color="#64748B")
        ax3.set_title("Chủ đề bị phàn nàn nhiều nhất", fontsize=10, fontweight="bold")
        ax3.tick_params(labelsize=8)

        # 4. Từ khóa nổi bật Tiêu cực vs Tích cực
        ax4 = self.fig.add_subplot(2, 2, 4)
        neg_kw = extract_top_keywords(recs, "negative", top_n=6)
        pos_kw = extract_top_keywords(recs, "positive", top_n=6)
        combined_lbls = [f"(-) {w}" for w, _ in reversed(neg_kw)] + [f"(+) {w}" for w, _ in reversed(pos_kw)]
        combined_vals = [c for _, c in reversed(neg_kw)] + [c for _, c in reversed(pos_kw)]
        combined_cols = ["#EF4444"] * len(neg_kw) + ["#22C55E"] * len(pos_kw)
        if combined_lbls:
            b4 = ax4.barh(combined_lbls, combined_vals, color=combined_cols)
            ax4.bar_label(b4, padding=3, fontsize=8)
        else:
            ax4.text(0.5, 0.5, "Chưa đủ từ khóa thống kê", ha="center", va="center", fontsize=9, color="#64748B")
        ax4.set_title("Từ khóa nổi bật: (-) Tiêu cực vs (+) Tích cực", fontsize=10, fontweight="bold")
        ax4.tick_params(labelsize=8)

    def _draw_trend_charts(self, recs):
        # 1. Xu hướng theo ngày
        ax1 = self.fig.add_subplot(1, 2, 1)
        date_recs = [r for r in recs if r["date"]]
        if date_recs:
            by_date = {}
            for r in date_recs:
                d = r["date"][:10]
                st = by_date.setdefault(d, {"pos": 0, "neg": 0})
                if r["sentiment"] in ("tích cực", "rất tích cực"):
                    st["pos"] += 1
                elif r["sentiment"] in ("tiêu cực", "rất tiêu cực"):
                    st["neg"] += 1
            dates_sorted = sorted(by_date.keys())[:25]
            ax1.plot(dates_sorted, [by_date[d]["pos"] for d in dates_sorted], marker="o", color="#16A34A", label="Tích cực")
            ax1.plot(dates_sorted, [by_date[d]["neg"] for d in dates_sorted], marker="o", color="#DC2626", label="Tiêu cực")
            ax1.legend(fontsize=8)
            ax1.tick_params(axis="x", labelrotation=30, labelsize=8)
        else:
            ax1.text(0.5, 0.5, "Chưa có cột Ngày được ánh xạ", ha="center", va="center", fontsize=10, color="#64748B")
        ax1.set_title("Xu hướng đánh giá theo Thời gian", fontsize=10, fontweight="bold")

        # 2. Theo Sản phẩm / Mã đơn
        ax2 = self.fig.add_subplot(1, 2, 2)
        prod_recs = [r for r in recs if r["product"]]
        if prod_recs:
            p_neg = Counter(
                r["product"] for r in prod_recs if r["sentiment"] in ("tiêu cực", "rất tiêu cực")
            )
            top_p = p_neg.most_common(10)
            if top_p:
                lbls = [k[:22] for k, _ in reversed(top_p)]
                vals = [v for _, v in reversed(top_p)]
                b = ax2.barh(lbls, vals, color="#DC2626")
                ax2.bar_label(b, padding=3, fontsize=8)
            else:
                ax2.text(0.5, 0.5, "Không có đánh giá tiêu cực theo sản phẩm", ha="center", va="center", fontsize=9, color="#64748B")
        else:
            ax2.text(0.5, 0.5, "Chưa có cột Sản phẩm / Mã đơn được ánh xạ", ha="center", va="center", fontsize=10, color="#64748B")
        ax2.set_title("Top Sản phẩm có nhiều phản hồi tiêu cực", fontsize=10, fontweight="bold")
        ax2.tick_params(labelsize=8)

    # ── KIỂM CHỨNG ĐỘ CHÍNH XÁC ────────────────────────────────────────────
    def _refresh_verify_tab(self):
        self.txt_verify.delete("1.0", "end")
        if not self.all_records:
            self.txt_verify.insert("1.0", "Chưa có dữ liệu phân tích. Hãy nhập văn bản hoặc tải tệp đánh giá trước.")
            return

        agr = compute_star_agreement(self.all_records)
        lines = [
            "=" * 72,
            "1. ĐỐI CHIẾU SỐ SAO ↔ SẮC THÁI DỰ ĐOÁN (DỮ LIỆU HIỆN TẠI)",
            "=" * 72,
        ]
        if agr["total_with_star"] == 0:
            lines.append("Dữ liệu hiện tại không có cột Số sao để đối chiếu.")
        else:
            lines.extend([
                f"- Tổng mẫu có số sao (và có nội dung chữ): {agr['total_with_star']:,}",
                f"- Số mẫu khớp giữa Sao và Sắc thái:        {agr['matched']:,} ({agr['agreement_pct']:.2f}%)",
                f"- Lệch cao (nghi ngờ mỉa mai / bấm nhầm): {agr['mismatched_high']:,}",
                f"- Lệch nhẹ (3 sao nhưng sắc thái mạnh):   {agr['mismatched_mild']:,}",
                "",
                "Phân bố (Số sao × Sắc thái dự đoán):",
            ])
            sent_cols = ["rất tiêu cực", "tiêu cực", "trung tính", "tích cực", "rất tích cực"]
            header = f"{'Sao':<6} | " + " | ".join(f"{SENTIMENT_DISPLAY[c]:<12}" for c in sent_cols)
            lines.append(header)
            lines.append("-" * len(header))
            for s in range(1, 6):
                row_s = f"{s}★    | " + " | ".join(f"{agr['matrix'].get((s, c), 0):<12}" for c in sent_cols)
                lines.append(row_s)

        self.txt_verify.insert("1.0", "\n".join(lines))

    def _run_manual_eval_file(self):
        if not self.model_ready or self.is_running:
            messagebox.showwarning("Chưa sẵn sàng", "Vui lòng đợi mô hình sẵn sàng và không có tác vụ khác đang chạy.")
            return

        path = filedialog.askopenfilename(
            title="Chọn tệp đã gán nhãn tay để kiểm chứng",
            filetypes=[("CSV / Excel", "*.csv *.xlsx *.xlsm")],
        )
        if not path:
            return
        try:
            sheet = get_excel_sheets(path)[0] if path.lower().endswith((".xlsx", ".xlsm")) else None
            df = read_tabular_file(path, sheet_name=sheet, max_rows=2000)
        except Exception as exc:
            messagebox.showerror("Lỗi đọc tệp", str(exc))
            return

        dlg = EvalMappingDialog(self.root, df)
        self.root.wait_window(dlg)
        if not dlg.result:
            return

        m = dlg.result
        texts = [str(v) for v in df[m["text_col"]].tolist()]
        true_sent = [str(v).strip().lower() for v in df[m["sent_col"]].tolist()] if m["sent_col"] else None
        true_emo = [str(v).strip().lower() for v in df[m["emo_col"]].tolist()] if m["emo_col"] else None

        self.stop_event.clear()
        self._set_running_state(True)
        self.progress_var.set(0.0)
        self.progress_lbl.configure(text=f"Đang kiểm chứng {len(texts):,} mẫu...")

        def worker():
            t0 = time.time()
            try:
                preds = self.predictor.predict_batch(
                    texts,
                    batch_size=self.batch_size,
                    progress_callback=lambda d, tot: self.msg_queue.put(("progress", d, tot, time.time() - t0)),
                    stop_event=self.stop_event,
                    low_conf_threshold=0.0,  # đo accuracy trên nhãn raw 5 lớp
                    emoji_mode=self.emoji_mode,
                )
                out_lines = [
                    "",
                    "=" * 72,
                    f"2. KIỂM CHỨNG ĐỘ CHÍNH XÁC TRÊN TẬP NHÃN TAY ({len(preds):,} mẫu)",
                    "=" * 72,
                ]
                if true_sent:
                    valid_idx = [i for i, r in enumerate(preds) if r["status"] == "OK" and true_sent[i] in SENTIMENT_MAP]
                    if valid_idx:
                        yt = [true_sent[i] for i in valid_idx]
                        yp = [preds[i]["raw_sentiment"] for i in valid_idx]
                        res_s = compute_manual_eval(yt, yp, list(SENTIMENT_MAP.keys()))
                        out_lines.append(f"\n[SẮC THÁI] Accuracy trên {len(valid_idx)} mẫu hợp lệ: {res_s['accuracy']*100:.2f}%")
                        out_lines.append(res_s["report"])
                        out_lines.append(f"Confusion Matrix:\n{res_s['confusion_matrix']}")
                if true_emo:
                    valid_idx = [i for i, r in enumerate(preds) if r["status"] == "OK" and true_emo[i] in EMOTION_MAP]
                    if valid_idx:
                        yt = [true_emo[i] for i in valid_idx]
                        yp = [preds[i]["raw_emotion"] for i in valid_idx]
                        res_e = compute_manual_eval(yt, yp, list(EMOTION_MAP.keys()))
                        out_lines.append(f"\n[CẢM XÚC] Accuracy trên {len(valid_idx)} mẫu hợp lệ: {res_e['accuracy']*100:.2f}%")
                        out_lines.append(res_e["report"])
                        out_lines.append(f"Confusion Matrix:\n{res_e['confusion_matrix']}")

                self.msg_queue.put(("eval_done", "\n".join(out_lines)))
            except Exception as exc:
                self.msg_queue.put(("eval_err", str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def _display_manual_eval_result(self, text_report: str):
        self._set_running_state(False)
        self.progress_var.set(100.0)
        self.progress_lbl.configure(text="Kiểm chứng hoàn tất")
        self._refresh_verify_tab()
        self.txt_verify.insert("end", "\n" + text_report)
        self.main_notebook.select(self.tab_verify)


if __name__ == "__main__":
    root = tk.Tk()
    app = ReviewAnalyzerApp(root)
    root.mainloop()
