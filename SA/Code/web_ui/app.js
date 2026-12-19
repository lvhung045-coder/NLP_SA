/* app.js — Logic giao diện Web cho Công cụ Phân tích Sắc thái & Cảm xúc */

const SAMPLE_REVIEWS = [
  "Sản phẩm dùng cực kỳ tuyệt vời, giao hàng nhanh, đóng gói cẩn thận 👍",
  "sp ko dc tốt lắm, đẹppppp nhưng giao hơi chậm 😡",
  "Dùng sạc dự phòng thấy nóng ran bất thường, bốc mùi khét, sợ cháy nổ quá!",
  "Đặt 5 sao nhưng thực sự thất vọng vì hàng móp méo, sai màu so với mô tả.",
  "Chất lượng tạm ổn, đúng tầm giá, không có gì đặc biệt.",
  "Không thất vọng chút nào khi mua chiếc tai nghe này, quá đáng tiền!",
  "hôm nay tôi đi chợ vào buổi sáng",
  "...",
  "Sản phẩm dùng cực kỳ tuyệt vời, giao hàng nhanh, đóng gói cẩn thận 👍",
  "Đoạn đánh giá rất dài để kiểm tra cắt bớt token: " + "chất lượng ổn định giao hàng đúng hẹn đóng gói kỹ càng ".repeat(25)
];

const SENTIMENT_ORDER = [
  ["rất tiêu cực", "Rất tiêu cực", "#dc2626"],
  ["tiêu cực", "Tiêu cực", "#f97316"],
  ["trung tính", "Trung tính", "#64748b"],
  ["ngoài phạm vi", "Trung tính (Ngoài phạm vi)", "#ca8a04"],
  ["tích cực", "Tích cực", "#22c55e"],
  ["rất tích cực", "Rất tích cực", "#15803d"],
  ["trung tính / không rõ", "Trung tính / Không rõ", "#94a3b8"],
  ["chỉ có số sao", "Chỉ có số sao", "#cbd5e1"],
  ["không đủ nội dung", "Không đủ nội dung", "#e2e8f0"]
];

const EMOTION_META = {
  "hạnh phúc": ["Hạnh phúc", "#f59e0b"],
  "buồn bã": ["Buồn bã", "#3b82f6"],
  "sợ hãi": ["Sợ hãi", "#9333ea"],
  "tức giận": ["Tức giận", "#ef4444"],
  "ngạc nhiên": ["Ngạc nhiên", "#6366f1"],
  "ngoài phạm vi": ["Không rõ", "#ca8a04"],
  "không rõ": ["Không rõ", "#94a3b8"],
  "chỉ có số sao": ["Chỉ có số sao", "#cbd5e1"],
  "không đủ nội dung": ["Không đủ nội dung", "#cbd5e1"]
};

const PAGE_SIZE = 200;

const state = {
  modelReady: false,
  config: null,
  records: [],
  filtered: [],
  page: 1,
  selectedStt: null,
  checkedStts: new Set(),
  urgentOnly: false,
  advFilterOpen: false,
  forceExpandFilter: false,
  chartMode: "overview",
  currentJobId: null,
  pollTimer: null,
  fileSession: null,
  exportFmt: "csv",
  evalFilePending: null,
  shopSolutions: null,
  user: null,
  currentSessionId: null,
  currentSessionMeta: null,
  shopStaff: [],
  geminiReports: []
};

const $ = (id) => document.getElementById(id);

function showToast(msg, duration = 2600) {
  const el = $("globalToast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => el.classList.add("hidden"), duration);
}

function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

// ── KHỞI TẠO & XÁC THỰC / HEALTH / CONFIG ──────────────────────────────────
async function init() {
  bindEvents();
  bindAuthAndMultiTenantEvents();
  populateFilterDropdowns();
  updateVisibilityStates();
  await checkAuthAndBoot();
}

async function checkAuthAndBoot() {
  try {
    const res = await fetch("/api/auth/me");
    if (!res.ok) {
      await showAuthView();
      return;
    }
    const data = await res.json();
    onAuthenticated(data.user);
  } catch {
    await showAuthView();
  }
}

async function showAuthView() {
  state.user = null;
  state.currentSessionId = null;
  state.records = [];
  $("appShell").classList.add("hidden");
  $("authView").classList.remove("hidden");
  try {
    const res = await fetch("/api/industries");
    const d = await res.json();
    $("regShopIndustry").innerHTML = (d.industries || [])
      .map((i) => `<option value="${escapeHtml(i)}">${escapeHtml(i)}</option>`)
      .join("");
  } catch {}
}

async function onAuthenticated(user) {
  state.user = user;
  $("authView").classList.add("hidden");
  $("appShell").classList.remove("hidden");

  const isOwner = user.role === "owner";
  const roleLabel = isOwner ? "Chủ shop" : "CSKH";
  $("userBadge").innerHTML = `<span>${escapeHtml(user.shop_name)}</span> • <span>${escapeHtml(user.full_name)}</span> <span class="role-chip ${isOwner ? "" : "staff"}">${roleLabel}</span>`;
  applyRolePermissions(isOwner);

  await loadConfig();
  await loadShopStaff();
  await autoLoadLatestSession();
  pollHealth();
}

function applyRolePermissions(isOwner) {
  $("btnOpenStaff").classList.toggle("hidden", !isOwner);
  $("btnOpenSettings").classList.toggle("hidden", !isOwner);
  $("industrySelect").disabled = !isOwner;
  $("btnGenerateShopSolutions").classList.toggle("hidden", !isOwner);
  $("btnOpenCfgFromSolutions").classList.toggle("hidden", !isOwner);
}

async function autoLoadLatestSession() {
  try {
    const res = await fetch("/api/sessions");
    if (!res.ok) return;
    const data = await res.json();
    const list = data.sessions || [];
    if (list.length > 0) {
      await openSessionById(list[0].id);
    } else {
      updateSessionBanner();
    }
  } catch {}
}

async function pollHealth() {
  try {
    const res = await fetch("/api/health");
    const data = await res.json();
    const pill = $("modelStatusPill");
    const txt = $("modelStatusText");

    if (data.model_error) {
      pill.className = "status-pill error";
      pill.title = data.model_error;
      txt.textContent = "Lỗi tải model";
      pill.onclick = () => alert("Chi tiết lỗi tải model:\n\n" + data.model_error);
      return;
    }
    if (data.model_ready) {
      state.modelReady = true;
      pill.className = "status-pill ready";
      const dev = data.device && data.device.startsWith("cuda") ? "GPU (CUDA)" : "CPU";
      txt.textContent = `Sẵn sàng [${dev}]`;
      return;
    }
    setTimeout(pollHealth, 1200);
  } catch {
    setTimeout(pollHealth, 1500);
  }
}

async function loadConfig() {
  const res = await fetch("/api/config");
  const cfg = await res.json();
  state.config = cfg;

  const sel = $("industrySelect");
  sel.innerHTML = cfg.industries
    .map((ind) => `<option value="${escapeHtml(ind)}">${escapeHtml(ind)}</option>`)
    .join("");
  sel.value = cfg.industry;
  if (typeof refreshSolutionsTabHeader === "function") refreshSolutionsTabHeader();
}

function populateFilterDropdowns() {
  const sentOpts = ["Tất cả", ...SENTIMENT_ORDER.map((x) => x[1])];
  $("fltSent").innerHTML = sentOpts.map((v) => `<option value="${escapeHtml(v)}">${escapeHtml(v)}</option>`).join("");

  const emoUnique = [...new Set(Object.values(EMOTION_META).map((x) => x[0]))];
  $("fltEmo").innerHTML = ["Tất cả", ...emoUnique].map((v) => `<option value="${escapeHtml(v)}">${escapeHtml(v)}</option>`).join("");
}

// ── SỰ KIỆN UI ─────────────────────────────────────────────────────────────
function bindEvents() {
  document.querySelectorAll("[data-input-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-input-tab]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      const target = btn.dataset.inputTab;
      $("panelDirect").classList.toggle("active", target === "direct");
      $("panelFile").classList.toggle("active", target === "file");
    });
  });

  document.querySelectorAll("[data-ws-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-ws-tab]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      const target = btn.dataset.wsTab;
      $("wsTable").classList.toggle("active", target === "table");
      $("wsCharts").classList.toggle("active", target === "charts");
      $("wsVerify").classList.toggle("active", target === "verify");
      $("wsSolutions").classList.toggle("active", target === "solutions");
      if (target === "charts") refreshCharts();
      if (target === "verify") refreshStarAgreement();
      if (target === "solutions") refreshSolutionsTabHeader();
    });
  });

  $("txtDirect").addEventListener("input", updateLineHint);
  $("btnFillSample").addEventListener("click", () => {
    $("txtDirect").value = SAMPLE_REVIEWS.join("\n");
    updateLineHint();
  });
  $("btnQuickRunSample").addEventListener("click", () => {
    $("txtDirect").value = SAMPLE_REVIEWS.join("\n");
    updateLineHint();
    runDirectAnalysis();
  });
  $("btnClearInput").addEventListener("click", () => {
    $("txtDirect").value = "";
    updateLineHint();
  });
  $("btnAnalyzeDirect").addEventListener("click", runDirectAnalysis);
  $("btnCancelJob").addEventListener("click", cancelCurrentJob);

  const dropZone = $("dropZone");
  const fileInput = $("fileInput");
  dropZone.addEventListener("click", () => fileInput.click());
  dropZone.addEventListener("dragover", (e) => { e.preventDefault(); dropZone.classList.add("dragover"); });
  dropZone.addEventListener("dragleave", () => dropZone.classList.remove("dragover"));
  dropZone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropZone.classList.remove("dragover");
    if (e.dataTransfer.files.length) inspectFile(e.dataTransfer.files[0]);
  });
  fileInput.addEventListener("change", () => {
    if (fileInput.files.length) inspectFile(fileInput.files[0]);
    fileInput.value = "";
  });

  $("mapSheetSelect").addEventListener("change", onSheetChange);
  $("btnConfirmFileAnalyze").addEventListener("click", runFileAnalysis);

  $("industrySelect").addEventListener("change", onIndustryChange);
  $("btnOpenSettings").addEventListener("click", openSettingsModal);
  $("btnSaveSettings").addEventListener("click", saveSettings);

  // Bộ lọc chính & nâng cao
  ["fltSent", "fltPriority", "fltStatus", "fltEmo", "fltTopic", "fltMismatch", "sortBy"].forEach((id) => {
    $(id).addEventListener("change", () => applyFilters(true));
  });
  $("searchInput").addEventListener("input", () => applyFilters(true));
  $("btnUrgentToggle").addEventListener("click", () => {
    state.urgentOnly = !state.urgentOnly;
    $("btnUrgentToggle").classList.toggle("active", state.urgentOnly);
    applyFilters(true);
  });
  $("btnAdvFilterToggle").addEventListener("click", () => {
    state.advFilterOpen = !state.advFilterOpen;
    $("advFilterRow").classList.toggle("hidden", !state.advFilterOpen);
    $("btnAdvFilterToggle").textContent = state.advFilterOpen ? "Thu gọn bộ lọc" : "Bộ lọc nâng cao";
  });
  $("btnExpandFilterNotice").addEventListener("click", () => {
    state.forceExpandFilter = true;
    updateVisibilityStates();
  });
  $("btnResetFilters").addEventListener("click", resetFilters);

  $("btnPrevPage").addEventListener("click", () => { if (state.page > 1) { state.page--; renderTable(); } });
  $("btnNextPage").addEventListener("click", () => {
    const tp = Math.max(1, Math.ceil(state.filtered.length / PAGE_SIZE));
    if (state.page < tp) { state.page++; renderTable(); }
  });

  $("chkSelectAll").addEventListener("change", (e) => {
    const start = (state.page - 1) * PAGE_SIZE;
    const pageRows = state.filtered.slice(start, start + PAGE_SIZE);
    pageRows.forEach((r) => e.target.checked ? state.checkedStts.add(r.stt) : state.checkedStts.delete(r.stt));
    updateCheckedCounter();
    renderTable();
  });

  $("btnMarkSelected").addEventListener("click", () => markProcessed([...state.checkedStts], true));
  $("btnMarkFiltered").addEventListener("click", () => {
    if (!state.filtered.length) return;
    if (confirm(`Đánh dấu 'Đã xử lý' cho tất cả ${state.filtered.length} dòng đang lọc?`)) {
      markProcessed(state.filtered.map((r) => r.stt), true);
    }
  });

  $("toneSelect").addEventListener("change", regenerateSelectedReply);
  $("btnRegenReply").addEventListener("click", regenerateSelectedReply);
  $("btnGeminiSingle").addEventListener("click", runGeminiSingleAdvice);
  $("btnCopyReply").addEventListener("click", copySelectedReply);
  $("btnToggleDetailDone").addEventListener("click", toggleDetailProcessed);
  $("btnGenerateShopSolutions").addEventListener("click", runGeminiShopSolutions);
  $("btnCopySolutionsMd").addEventListener("click", copySolutionsMarkdown);
  $("btnOpenCfgFromSolutions").addEventListener("click", openSettingsModal);

  $("btnExportCsv").addEventListener("click", () => openExportModal("csv"));
  $("btnExportXlsx").addEventListener("click", () => openExportModal("xlsx"));
  $("btnExportCsvQuick").addEventListener("click", () => openExportModal("csv"));
  $("btnExportXlsxQuick").addEventListener("click", () => openExportModal("xlsx"));
  $("btnDoExport").addEventListener("click", doExport);

  document.querySelectorAll(".chart-mode-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".chart-mode-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.chartMode = btn.dataset.chartMode;
      $("chartsGridOverview").classList.toggle("hidden", state.chartMode !== "overview");
      $("chartsGridTrends").classList.toggle("hidden", state.chartMode !== "trends");
      refreshCharts();
    });
  });

  $("evalFileInput").addEventListener("change", onEvalFileSelected);
  $("btnRunEvalMapped").addEventListener("click", runManualEvalWithMapping);

  document.querySelectorAll("[data-close-modal]").forEach((btn) => {
    btn.addEventListener("click", () => $(btn.dataset.closeModal).classList.add("hidden"));
  });
}

function updateLineHint() {
  const val = $("txtDirect").value;
  const lines = val ? val.split(/\r?\n/).filter((x, i, arr) => !(i === arr.length - 1 && x === "")) : [];
  $("lineCountHint").textContent = `${lines.length} dòng`;
}

function updateCheckedCounter() {
  const n = state.checkedStts.size;
  $("checkedCountText").textContent = n;
  $("btnMarkSelected").disabled = n === 0;
}

function updateVisibilityStates() {
  const count = state.records.length;
  $("emptyGuideCard").classList.toggle("hidden", count > 0);
  $("tableCard").classList.toggle("hidden", count === 0);

  if (count === 0) {
    $("filterCard").classList.add("hidden");
    $("filterCompactNotice").classList.add("hidden");
  } else if (count < 5 && !state.forceExpandFilter) {
    $("filterCard").classList.add("hidden");
    $("filterCompactNotice").classList.remove("hidden");
  } else {
    $("filterCard").classList.remove("hidden");
    $("filterCompactNotice").classList.add("hidden");
  }
}

// ── CHẠY PHÂN TÍCH VĂN BẢN / FILE ──────────────────────────────────────────
function setBusy(busy) {
  clearTimeout(setBusy._hideTimer);
  $("btnAnalyzeDirect").disabled = busy;
  $("btnOpenSettings").disabled = busy;
  if (busy) {
    $("progressStrip").classList.remove("hidden");
  }
  $("btnCancelJob").disabled = !busy;
  $("btnCancelJob").classList.toggle("hidden", !busy);
}

async function runDirectAnalysis() {
  if (!state.modelReady) return showToast("Mô hình PhoBERT đang tải, vui lòng đợi...");
  let lines = $("txtDirect").value.split(/\r?\n/);
  if (lines.length && lines[lines.length - 1] === "") lines.pop();
  if (!lines.length) return showToast("Vui lòng nhập ít nhất 1 đánh giá.");

  setBusy(true);
  $("progressBarFill").style.width = "0%";
  $("progressText").textContent = `Đang gửi ${lines.length} đánh giá...`;

  const res = await fetch("/api/analyze/text", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      texts: lines,
      tone: $("toneSelect").value,
      customer_name: $("custNameInput").value || "bạn"
    })
  });
  const data = await res.json();
  if (!res.ok) {
    setBusy(false);
    return showToast(data.detail || "Lỗi phân tích.");
  }
  startJobPolling(data.job_id);
}

async function inspectFile(file) {
  const fd = new FormData();
  fd.append("file", file);
  showToast("Đang đọc cấu trúc tệp...");
  const res = await fetch("/api/file/inspect", { method: "POST", body: fd });
  const data = await res.json();
  if (!res.ok) return alert(data.detail || "Lỗi đọc tệp.");

  state.fileSession = data;
  $("mapFilename").textContent = data.filename;
  const sheetRow = $("mapSheetRow");
  if (data.sheets && data.sheets.length) {
    sheetRow.classList.remove("hidden");
    $("mapSheetSelect").innerHTML = data.sheets.map((s) => `<option value="${escapeHtml(s)}">${escapeHtml(s)}</option>`).join("");
    $("mapSheetSelect").value = data.sheet;
  } else {
    sheetRow.classList.add("hidden");
  }
  renderFilePreview(data);
  $("mappingModal").classList.remove("hidden");
}

async function onSheetChange() {
  if (!state.fileSession) return;
  const res = await fetch("/api/file/preview_sheet", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ file_token: state.fileSession.file_token, sheet_name: $("mapSheetSelect").value })
  });
  const data = await res.json();
  if (res.ok) renderFilePreview(data);
}

function renderFilePreview(data) {
  const cols = data.columns || [];
  const optCols = ["(Không có)", ...cols];
  $("mapTextCol").innerHTML = cols.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join("");
  ["mapStarCol", "mapDateCol", "mapProdCol"].forEach((id) => {
    $(id).innerHTML = optCols.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join("");
  });

  $("mapTextCol").value = data.suggested.text_col || cols[0] || "";
  $("mapStarCol").value = data.suggested.star_col || "(Không có)";
  $("mapDateCol").value = data.suggested.date_col || "(Không có)";
  $("mapProdCol").value = data.suggested.product_col || "(Không có)";
  $("mapRowCount").textContent = `${data.total_rows} dòng`;

  const tbl = $("mapPreviewTable");
  const head = `<thead><tr>${cols.map((c) => `<th>${escapeHtml(c)}</th>`).join("")}</tr></thead>`;
  const body = (data.preview_rows || [])
    .map((r) => `<tr>${cols.map((c) => `<td>${escapeHtml(String(r[c] ?? "").slice(0, 70))}</td>`).join("")}</tr>`)
    .join("");
  tbl.innerHTML = head + `<tbody>${body}</tbody>`;
}

async function runFileAnalysis() {
  if (!state.modelReady) return showToast("Mô hình PhoBERT chưa sẵn sàng.");
  if (!state.fileSession) return;

  const payload = {
    file_token: state.fileSession.file_token,
    sheet_name: state.fileSession.sheets?.length ? $("mapSheetSelect").value : null,
    text_col: $("mapTextCol").value,
    star_col: $("mapStarCol").value === "(Không có)" ? null : $("mapStarCol").value,
    date_col: $("mapDateCol").value === "(Không có)" ? null : $("mapDateCol").value,
    product_col: $("mapProdCol").value === "(Không có)" ? null : $("mapProdCol").value,
    skip_empty: $("mapSkipEmpty").checked,
    tone: $("toneSelect").value,
    customer_name: $("custNameInput").value || "bạn"
  };

  setBusy(true);
  $("progressBarFill").style.width = "0%";
  $("progressText").textContent = "Đang khởi chạy phân tích tệp...";

  const res = await fetch("/api/analyze/file", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload)
  });
  const data = await res.json();
  if (!res.ok) {
    setBusy(false);
    return alert(data.detail || "Không thể phân tích tệp.");
  }
  $("mappingModal").classList.add("hidden");
  startJobPolling(data.job_id);
}

function startJobPolling(jobId) {
  state.currentJobId = jobId;
  clearTimeout(state.pollTimer);
  const tick = async () => {
    try {
      const res = await fetch(`/api/job/${jobId}`);
      const data = await res.json();
      const pct = data.total ? Math.round((data.done / data.total) * 100) : 0;
      $("progressBarFill").style.width = `${pct}%`;

      if (data.status === "queued") {
        $("progressText").textContent = "Đang chờ trong hàng đợi AI...";
        state.pollTimer = setTimeout(tick, 350);
        return;
      }
      if (data.status === "running") {
        $("progressText").textContent = `Đã xử lý ${data.done.toLocaleString()}/${data.total.toLocaleString()}, còn khoảng ${data.eta.toFixed(1)} giây`;
        state.pollTimer = setTimeout(tick, 180);
        return;
      }

      setBusy(false);
      if (data.status === "error") {
        $("progressText").textContent = "Lỗi phân tích";
        return alert("Lỗi khi suy luận: " + (data.error || "Không rõ"));
      }

      const prefix = data.status === "cancelled" ? "Đã hủy — giữ" : "Hoàn tất";
      $("progressBarFill").style.width = `${data.status === "cancelled" ? pct : 100}%`;
      $("progressText").textContent = `${prefix} ${(data.records || []).length.toLocaleString()} dòng (${data.elapsed}s)`;

      if (data.status === "done") {
        setBusy._hideTimer = setTimeout(() => $("progressStrip").classList.add("hidden"), 3500);
      }

      state.forceExpandFilter = false;
      state.currentSessionId = data.session_id || null;
      state.geminiReports = [];
      onRecordsLoaded(data.records || []);
      if (state.currentSessionId) {
        updateSessionBanner(`Phiên mới #${state.currentSessionId} (${(data.records || []).length} dòng)`);
      }
    } catch {
      setBusy(false);
    }
  };
  tick();
}

async function cancelCurrentJob() {
  if (!state.currentJobId) return;
  $("btnCancelJob").disabled = true;
  $("progressText").textContent = "Đang dừng sau batch hiện tại...";
  await fetch(`/api/job/${state.currentJobId}/cancel`, { method: "POST" });
}

function onRecordsLoaded(records) {
  state.records = records;
  state.selectedStt = null;
  state.shopSolutions = null;
  state.checkedStts.clear();
  updateCheckedCounter();
  $("detailCard").classList.add("hidden");
  $("singleGeminiBox").classList.add("hidden");
  $("badgeCount").textContent = records.length.toLocaleString();
  $("btnCopySolutionsMd").classList.add("hidden");
  $("solutionsResultArea").innerHTML = `
    <div class="card empty-guide-card" style="padding:28px;">
      <h4>Chưa có bản đề xuất giải pháp cho dữ liệu hiện tại</h4>
      <p style="color:var(--muted);margin:6px 0 0;font-size:13.5px;">
        Bấm <strong>"Phân tích nguyên nhân &amp; Đề xuất giải pháp"</strong> để Gemini AI đọc bản tổng hợp vấn đề từ các dòng đang lọc và đề xuất hướng xử lý cụ thể.
      </p>
    </div>`;

  const topics = [...new Set(records.flatMap((r) => r.topics || []))].sort();
  $("fltTopic").innerHTML = ["Tất cả", ...topics].map((t) => `<option value="${escapeHtml(t)}">${escapeHtml(t)}</option>`).join("");
  $("fltTopic").value = "Tất cả";

  updateVisibilityStates();
  applyFilters(true);
  refreshSolutionsTabHeader();
}

// ── LỌC, SẮP XẾP, PHÂN TRANG & HIỂN THỊ BẢNG ──────────────────────────────
function hasActiveFilters() {
  return (
    $("fltSent").value !== "Tất cả" ||
    $("fltPriority").value !== "Tất cả" ||
    $("fltStatus").value !== "Tất cả" ||
    $("fltEmo").value !== "Tất cả" ||
    $("fltTopic").value !== "Tất cả" ||
    $("fltMismatch").value !== "Tất cả" ||
    $("searchInput").value.trim() !== "" ||
    state.urgentOnly
  );
}

function resetFilters() {
  $("fltSent").value = "Tất cả";
  $("fltPriority").value = "Tất cả";
  $("fltStatus").value = "Tất cả";
  $("fltEmo").value = "Tất cả";
  $("fltTopic").value = "Tất cả";
  $("fltMismatch").value = "Tất cả";
  $("searchInput").value = "";
  state.urgentOnly = false;
  $("btnUrgentToggle").classList.remove("active");
  applyFilters(true);
}

function applyFilters(resetPage = false) {
  const sF = $("fltSent").value;
  const pF = $("fltPriority").value;
  const stF = $("fltStatus").value;
  const eF = $("fltEmo").value;
  const tF = $("fltTopic").value;
  const mF = $("fltMismatch").value;
  const kw = $("searchInput").value.trim().toLowerCase();

  $("btnResetFilters").classList.toggle("hidden", !hasActiveFilters());

  let out = state.records.filter((r) => {
    if (sF !== "Tất cả" && r.sentiment_display !== sF) return false;
    if (pF !== "Tất cả" && r.priority_level !== pF) return false;
    if (stF === "Đã xử lý" && !r.processed) return false;
    if (stF === "Chưa xử lý" && r.processed) return false;
    if (eF !== "Tất cả" && r.emotion_display !== eF) return false;
    if (tF !== "Tất cả" && !(r.topics || []).includes(tF)) return false;
    if (mF === "Có lệch sao" && !(r.star_mismatch || "").startsWith("Lệch")) return false;
    if (mF === "Lệch cao" && !(r.star_mismatch || "").startsWith("Lệch cao")) return false;
    if (mF === "Khớp" && r.star_mismatch !== "Khớp") return false;
    if (state.urgentOnly) {
      const urg = ["rất tiêu cực", "tiêu cực"].includes(r.sentiment) ||
                  ["tức giận", "sợ hãi"].includes(r.emotion) ||
                  (r.star_mismatch || "").startsWith("Lệch cao");
      if (!urg) return false;
    }
    if (kw && !(r.text || "").toLowerCase().includes(kw)) return false;
    return true;
  });

  const sortBy = $("sortBy").value;
  if (sortBy === "urgency") out.sort((a, b) => (b.urgency_score - a.urgency_score) || (a.stt - b.stt));
  else if (sortBy === "stt") out.sort((a, b) => a.stt - b.stt);
  else if (sortBy === "conf") out.sort((a, b) => (a.sentiment_conf - b.sentiment_conf) || (a.stt - b.stt));
  else if (sortBy === "star") out.sort((a, b) => ((a.star ?? 99) - (b.star ?? 99)) || (a.stt - b.stt));

  state.filtered = out;
  if (resetPage) state.page = 1;

  renderTable();
  updateKPIs();
  if ($("wsCharts").classList.contains("active")) refreshCharts();
  if ($("wsVerify").classList.contains("active")) refreshStarAgreement();
}

function sentimentBadgeClass(s) {
  if (s === "rất tiêu cực") return "s-rất-tiêu-cực";
  if (s === "tiêu cực") return "s-tiêu-cực";
  if (s === "ngoài phạm vi") return "s-ngoài-phạm-vi";
  if (s === "trung tính" || s === "trung tính / không rõ") return "s-trung-tính";
  if (s === "tích cực") return "s-tích-cực";
  if (s === "rất tích cực") return "s-rất-tích-cực";
  return "s-invalid";
}

function renderTable() {
  const tbody = $("tableBody");
  const total = state.filtered.length;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  state.page = Math.max(1, Math.min(state.page, totalPages));

  const start = (state.page - 1) * PAGE_SIZE;
  const rows = state.filtered.slice(start, start + PAGE_SIZE);

  $("pageInfoText").textContent = `Hiển thị ${total ? start + 1 : 0}–${start + rows.length} / ${total.toLocaleString()} kết quả (Tổng: ${state.records.length.toLocaleString()})`;
  $("pageNumText").textContent = `Trang ${state.page}/${totalPages}`;

  if (!rows.length) {
    tbody.innerHTML = `<tr><td colspan="12" class="empty-cell">Không có dòng nào phù hợp bộ lọc hiện tại.</td></tr>`;
    return;
  }

  tbody.innerHTML = rows.map((r) => {
    const isInvalid = ["không đủ nội dung", "chỉ có số sao", "ngoài phạm vi"].includes(r.sentiment);
    const confStr = ["không đủ nội dung", "chỉ có số sao"].includes(r.sentiment)
      ? "—"
      : (r.sentiment === "ngoài phạm vi" ? `<span title="Xác suất thô của model trước khi gắn cờ ngoài phạm vi">${Math.round(r.sentiment_conf * 100)}%</span>` : `${Math.round(r.sentiment_conf * 100)}%`);

    const starHtml = r.star != null
      ? `${r.star}★`
      : `<span class="neutral-text-cell" title="Chưa có cột số sao trong dữ liệu nhập">—</span>`;

    // Tiết chế màu: chỉ tô nổi cảm xúc tiêu cực mạnh (Tức giận, Sợ hãi), còn lại chữ sạch
    const emoHtml = ["tức giận", "sợ hãi"].includes(r.emotion)
      ? `<span class="emo-alert">${escapeHtml(r.emotion_display)}</span>`
      : `<span class="neutral-text-cell">${escapeHtml(r.emotion_display)}</span>`;

    const topicsList = r.topics || ["Chung"];
    const topicsHtml = (topicsList.length === 1 && topicsList[0] === "Chung")
      ? `<span class="topic-muted">Chung</span>`
      : `<span class="topic-text">${escapeHtml(topicsList.join(", "))}</span>`;

    const mismatchHtml = r.star_mismatch
      ? (r.star_mismatch.startsWith("Lệch")
          ? `<span class="pill mismatch-warn">${escapeHtml(r.star_mismatch)}</span>`
          : `<span class="neutral-text-cell">Khớp</span>`)
      : `<span class="neutral-text-cell" title="Không có cột số sao để đối chiếu">—</span>`;

    // Chỉ tô màu badge Khẩn cấp / Cao / Trung bình; Thấp để text xám nhẹ
    let prioHtml = `<span class="p-thấp-text">Thấp (${r.urgency_score})</span>`;
    if (r.priority_level === "Khẩn cấp") prioHtml = `<span class="pill p-khẩn-cấp">Khẩn cấp (${r.urgency_score})</span>`;
    else if (r.priority_level === "Cao") prioHtml = `<span class="pill p-cao">Cao (${r.urgency_score})</span>`;
    else if (r.priority_level === "Trung bình") prioHtml = `<span class="pill p-trung-bình">Trung bình (${r.urgency_score})</span>`;

    const statusHtml = r.processed
      ? `<span class="pill s-tích-cực">Đã xử lý</span>`
      : `<span class="neutral-text-cell">Chưa</span>`;

    const trClasses = [
      r.stt === state.selectedStt ? "selected" : "",
      r.processed ? "row-done" : (r.priority_level === "Khẩn cấp" ? "row-urgent" : "")
    ].join(" ");
    const shortTxt = r.text.length > 110 ? r.text.slice(0, 107) + "..." : r.text;

    return `
      <tr class="${trClasses}" data-stt="${r.stt}">
        <td class="col-chk"><input type="checkbox" class="row-chk" data-chk-stt="${r.stt}" ${state.checkedStts.has(r.stt) ? "checked" : ""} /></td>
        <td>${r.stt}</td>
        <td title="${escapeHtml(r.text)}">${escapeHtml(shortTxt)}</td>
        <td>${starHtml}</td>
        <td><span class="pill ${sentimentBadgeClass(r.sentiment)}">${escapeHtml(r.sentiment_display)}</span></td>
        <td>${confStr}</td>
        <td>${emoHtml}</td>
        <td>${topicsHtml}</td>
        <td>${mismatchHtml}</td>
        <td>${prioHtml}</td>
        <td>
          <div class="reply-cell-wrap">
            <span class="reply-snippet" title="${escapeHtml(r.reply)}">${escapeHtml(r.reply)}</span>
            <button class="btn btn-secondary btn-xs btn-inline-copy" data-copy-stt="${r.stt}" title="Sao chép gợi ý trả lời">Sao chép</button>
          </div>
        </td>
        <td>${statusHtml}</td>
      </tr>`;
  }).join("");

  tbody.querySelectorAll("tr[data-stt]").forEach((tr) => {
    tr.addEventListener("click", (e) => {
      if (e.target.classList.contains("row-chk") || e.target.classList.contains("btn-inline-copy")) return;
      selectRecord(Number(tr.dataset.stt));
    });
  });
  tbody.querySelectorAll(".row-chk").forEach((chk) => {
    chk.addEventListener("change", (e) => {
      const stt = Number(chk.dataset.chkStt);
      e.target.checked ? state.checkedStts.add(stt) : state.checkedStts.delete(stt);
      updateCheckedCounter();
    });
  });
  tbody.querySelectorAll(".btn-inline-copy").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      const rec = state.records.find((r) => r.stt === Number(btn.dataset.copyStt));
      if (!rec) return;
      await navigator.clipboard.writeText(rec.reply);
      showToast(`Đã sao chép gợi ý trả lời cho dòng #${rec.stt}`);
    });
  });
}

function selectRecord(stt) {
  const rec = state.records.find((r) => r.stt === stt);
  if (!rec) return;
  state.selectedStt = stt;
  renderTable();

  $("detailCard").classList.remove("hidden");
  $("detailSttBadge").textContent = `#${rec.stt}`;
  $("detailFullText").textContent = rec.text;

  const chips = [
    `<span class="pill ${sentimentBadgeClass(rec.sentiment)}">${escapeHtml(rec.sentiment_display)} (${Math.round(rec.sentiment_conf * 100)}%)</span>`,
    `<span class="pill s-trung-tính">${escapeHtml(rec.emotion_display)} (${Math.round(rec.emotion_conf * 100)}%)</span>`
  ];
  if (rec.star != null) chips.push(`<span class="pill s-trung-tính">${rec.star}★ ${escapeHtml(rec.star_mismatch)}</span>`);
  if (rec.date) chips.push(`<span class="pill s-trung-tính">Ngày: ${escapeHtml(rec.date)}</span>`);
  if (rec.product) chips.push(`<span class="pill s-trung-tính">SP: ${escapeHtml(rec.product)}</span>`);
  if (rec.edge_notes) chips.push(`<span class="pill mismatch-warn">${escapeHtml(rec.edge_notes)}</span>`);
  $("detailMetaChips").innerHTML = chips.join("");

  const rawHint = rec.is_ood
    ? `Phát hiện ngoài miền đánh giá (dự đoán thô ban đầu: ${rec.raw_sentiment} ${Math.round(rec.sentiment_conf * 100)}%)`
    : (rec.normalized_text ? `Chuẩn hóa đưa vào PhoBERT: "${rec.normalized_text}"` : "");
  $("detailNormRow").textContent = rawHint;
  $("txtReplyEdit").value = rec.reply;
  $("replyToast").textContent = "";
  $("btnToggleDetailDone").textContent = rec.processed ? "Đánh dấu Chưa xử lý" : "Đánh dấu Đã xử lý";
  renderSingleGeminiBox(rec);

  // Phụ trách & ghi chú nội bộ CSKH
  populateAssignSelect(rec);
  $("detailNoteInput").value = rec.internal_note || "";
  $("detailHandledInfo").textContent = rec.processed && rec.handled_by_name
    ? `Đã xử lý bởi ${rec.handled_by_name}${rec.handled_at ? " (" + rec.handled_at + ")" : ""}`
    : "Chưa có người xác nhận xử lý";
}

async function regenerateSelectedReply() {
  if (state.selectedStt == null || !state.currentSessionId) return;
  const rec = state.records.find((r) => r.stt === state.selectedStt);
  if (!rec) return;
  const res = await fetch("/api/records/reply", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      session_id: state.currentSessionId,
      stt: rec.stt,
      tone: $("toneSelect").value,
      customer_name: $("custNameInput").value || "bạn"
    })
  });
  const data = await res.json();
  if (res.ok) {
    rec.reply = data.reply;
    $("txtReplyEdit").value = data.reply;
    renderTable();
  }
}

async function copySelectedReply() {
  const txt = $("txtReplyEdit").value.trim();
  if (!txt) return;
  if (state.selectedStt != null && state.currentSessionId) {
    const rec = state.records.find((r) => r.stt === state.selectedStt);
    if (rec) {
      rec.reply = txt;
      fetch("/api/records/reply", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: state.currentSessionId, stt: rec.stt, edited_reply: txt })
      });
    }
  }
  await navigator.clipboard.writeText(txt);
  $("replyToast").textContent = "Đã sao chép vào clipboard!";
  renderTable();
}

async function toggleDetailProcessed() {
  if (state.selectedStt == null) return;
  const rec = state.records.find((r) => r.stt === state.selectedStt);
  if (!rec) return;
  await markProcessed([rec.stt], !rec.processed);
  selectRecord(rec.stt);
}

async function markProcessed(stts, processedVal) {
  if (!stts.length) return showToast("Hãy tick chọn ít nhất 1 dòng.");
  if (!state.currentSessionId) return;
  const res = await fetch("/api/records/mark_processed", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: state.currentSessionId, stts, processed: processedVal })
  });
  const data = await res.json();
  if (!res.ok) return showToast(data.detail || "Không thể cập nhật trạng thái.");
  const set = new Set(stts);
  state.records.forEach((r) => {
    if (set.has(r.stt)) {
      r.processed = processedVal;
      r.handled_by_name = processedVal ? (data.handled_by_name || (state.user && state.user.full_name) || "") : "";
    }
  });
  applyFilters(false);
}

// ── KPI & BIỂU ĐỒ SVG ──────────────────────────────────────────────────────
function updateKPIs() {
  const recs = state.filtered;
  const total = recs.length;
  const neg = recs.filter((r) => ["tiêu cực", "rất tiêu cực"].includes(r.sentiment)).length;
  const urgent = recs.filter((r) => ["Khẩn cấp", "Cao"].includes(r.priority_level)).length;
  const done = recs.filter((r) => r.processed).length;
  const stars = recs.map((r) => r.star).filter((s) => s != null);

  $("kpiTotal").textContent = total.toLocaleString();
  $("kpiTotalSub").textContent = `Tiêu cực: ${neg.toLocaleString()} (${total ? ((neg / total) * 100).toFixed(1) : 0}%)`;
  $("kpiUrgent").textContent = urgent.toLocaleString();
  $("kpiDone").textContent = `${done.toLocaleString()} / ${total.toLocaleString()}`;
  $("kpiDoneSub").textContent = `Còn lại: ${(total - done).toLocaleString()} chưa xử lý`;
  $("kpiStar").textContent = stars.length ? `${(stars.reduce((a, b) => a + b, 0) / stars.length).toFixed(2)}★` : "—";
  $("kpiStarSub").textContent = stars.length ? `${stars.length.toLocaleString()} đánh giá có sao` : "Chưa ánh xạ cột sao";
}

function renderBarList(el, items) {
  if (!items.length) {
    el.innerHTML = `<div class="muted-text" style="text-align:center">Chưa có dữ liệu thống kê</div>`;
    return;
  }
  const maxVal = Math.max(...items.map((x) => x.value), 1);
  const sumVal = items.reduce((a, b) => a + b.value, 0) || 1;
  el.innerHTML = items.map((it) => {
    const w = Math.max(2, (it.value / maxVal) * 100);
    const pct = ((it.value / sumVal) * 100).toFixed(0);
    return `
      <div class="bar-row">
        <div class="bar-lbl" title="${escapeHtml(it.label)}">${escapeHtml(it.label)}</div>
        <div class="bar-track"><div class="bar-fill" style="width:${w}%;background:${it.color}"></div></div>
        <div class="bar-val">${it.value} (${pct}%)</div>
      </div>`;
  }).join("");
}

async function refreshCharts() {
  const recs = state.filtered;
  if (state.chartMode === "overview") {
    const sCounts = {};
    recs.forEach((r) => sCounts[r.sentiment] = (sCounts[r.sentiment] || 0) + 1);
    renderBarList(
      $("chartSentiment"),
      SENTIMENT_ORDER.filter(([k]) => sCounts[k]).map(([k, lbl, col]) => ({ label: lbl, value: sCounts[k], color: col }))
    );

    const eCounts = {};
    recs.forEach((r) => eCounts[r.emotion] = (eCounts[r.emotion] || 0) + 1);
    renderBarList(
      $("chartEmotion"),
      Object.entries(EMOTION_META).filter(([k]) => eCounts[k]).map(([k, [lbl, col]]) => ({
        label: lbl, value: eCounts[k], color: col
      }))
    );

    const tCounts = {};
    recs.filter((r) => ["tiêu cực", "rất tiêu cực"].includes(r.sentiment))
        .forEach((r) => (r.topics || []).forEach((t) => tCounts[t] = (tCounts[t] || 0) + 1));
    const topTopics = Object.entries(tCounts).sort((a, b) => b[1] - a[1]).slice(0, 7)
      .map(([t, c]) => ({ label: t, value: c, color: "#f97316" }));
    renderBarList($("chartTopics"), topTopics);

    if (!recs.length || !state.currentSessionId) {
      $("chartKeywords").innerHTML = `<div class="muted-text" style="text-align:center">Chưa có dữ liệu</div>`;
    } else {
      const res = await fetch("/api/analytics/compute", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: state.currentSessionId, stts: recs.map((r) => r.stt) })
      });
      const data = await res.json();
      const kwItems = [
        ...data.neg_keywords.slice(0, 5).map(([w, c]) => ({ label: `(-) ${w}`, value: c, color: "#ef4444" })),
        ...data.pos_keywords.slice(0, 5).map(([w, c]) => ({ label: `(+) ${w}`, value: c, color: "#22c55e" }))
      ];
      renderBarList($("chartKeywords"), kwItems);
    }
  } else {
    renderTrendCharts(recs);
  }
}

function renderTrendCharts(recs) {
  const dateRecs = recs.filter((r) => r.date);
  const elTime = $("chartTimeTrend");
  if (!dateRecs.length) {
    elTime.innerHTML = `<div class="muted-text" style="text-align:center">Chưa ánh xạ cột Ngày trong tệp tải lên.</div>`;
  } else {
    const byDate = {};
    dateRecs.forEach((r) => {
      const d = r.date.slice(0, 10);
      if (!byDate[d]) byDate[d] = { pos: 0, neg: 0 };
      if (["tích cực", "rất tích cực"].includes(r.sentiment)) byDate[d].pos++;
      if (["tiêu cực", "rất tiêu cực"].includes(r.sentiment)) byDate[d].neg++;
    });
    const dates = Object.keys(byDate).sort().slice(-20);
    const W = 520, H = 200, padL = 34, padB = 34, padT = 16, padR = 16;
    const maxY = Math.max(...dates.map((d) => Math.max(byDate[d].pos, byDate[d].neg)), 1);
    const xPos = (i) => padL + (dates.length === 1 ? (W - padL - padR) / 2 : (i / (dates.length - 1)) * (W - padL - padR));
    const yPos = (v) => H - padB - (v / maxY) * (H - padT - padB);

    const ptsPos = dates.map((d, i) => `${xPos(i)},${yPos(byDate[d].pos)}`).join(" ");
    const ptsNeg = dates.map((d, i) => `${xPos(i)},${yPos(byDate[d].neg)}`).join(" ");
    const dots = dates.map((d, i) => `
      <circle cx="${xPos(i)}" cy="${yPos(byDate[d].pos)}" r="3.5" fill="#16a34a"><title>${d}: ${byDate[d].pos} tích cực</title></circle>
      <circle cx="${xPos(i)}" cy="${yPos(byDate[d].neg)}" r="3.5" fill="#dc2626"><title>${d}: ${byDate[d].neg} tiêu cực</title></circle>
      <text x="${xPos(i)}" y="${H - 12}" text-anchor="middle" font-size="9" fill="#475569">${d.slice(5)}</text>
    `).join("");

    elTime.innerHTML = `
      <svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto">
        <line x1="${padL}" y1="${H - padB}" x2="${W - padR}" y2="${H - padB}" stroke="#cbd5e1"/>
        <line x1="${padL}" y1="${padT}" x2="${padL}" y2="${H - padB}" stroke="#cbd5e1"/>
        <polyline fill="none" stroke="#16a34a" stroke-width="2.2" points="${ptsPos}"/>
        <polyline fill="none" stroke="#dc2626" stroke-width="2.2" points="${ptsNeg}"/>
        ${dots}
      </svg>
      <div class="muted-text" style="text-align:center">Xanh: Tích cực &nbsp;&nbsp;|&nbsp;&nbsp; Đỏ: Tiêu cực</div>`;
  }

  const prodRecs = recs.filter((r) => r.product);
  const elProd = $("chartProductNeg");
  if (!prodRecs.length) {
    elProd.innerHTML = `<div class="muted-text" style="text-align:center">Chưa ánh xạ cột Sản phẩm / Mã đơn.</div>`;
  } else {
    const pCounts = {};
    prodRecs.filter((r) => ["tiêu cực", "rất tiêu cực"].includes(r.sentiment))
            .forEach((r) => pCounts[r.product] = (pCounts[r.product] || 0) + 1);
    const items = Object.entries(pCounts).sort((a, b) => b[1] - a[1]).slice(0, 8)
      .map(([p, c]) => ({ label: p, value: c, color: "#dc2626" }));
    renderBarList(elProd, items);
  }
}

// ── KIỂM CHỨNG & ĐỐI CHIẾU ────────────────────────────────────────────────
async function refreshStarAgreement() {
  const box = $("starAgreeBox");
  if (!state.records.length || !state.currentSessionId) {
    box.textContent = "Chưa có dữ liệu phân tích.";
    return;
  }
  const res = await fetch("/api/analytics/compute", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: state.currentSessionId, stts: state.records.map((r) => r.stt) })
  });
  const data = await res.json();
  const agr = data.star_agreement;
  if (!agr.total_with_star) {
    box.textContent = "Dữ liệu hiện tại chưa có cột Số sao để đối chiếu.";
    return;
  }

  const headCols = agr.sent_cols.map((c) => `<th>${escapeHtml(c)}</th>`).join("");
  const rowsHtml = agr.matrix_rows.map((mr) => `
    <tr>
      <td><strong>${mr.star}★</strong></td>
      ${agr.sent_cols.map((c) => `<td>${mr.counts[c] || 0}</td>`).join("")}
    </tr>`).join("");

  box.innerHTML = `
    <div style="margin-bottom:10px;color:var(--text)">
      <div>• Tổng mẫu có sao &amp; nội dung chữ: <strong>${agr.total_with_star}</strong></div>
      <div>• Khớp giữa Sao và Sắc thái: <strong style="color:var(--success)">${agr.matched} (${agr.agreement_pct}%)</strong></div>
      <div>• Lệch cao (nghi ngờ mỉa mai / bấm nhầm): <strong style="color:var(--danger)">${agr.mismatched_high}</strong> • Lệch nhẹ: <strong>${agr.mismatched_mild}</strong></div>
    </div>
    <table class="data-table compact"><thead><tr><th>Sao</th>${headCols}</tr></thead><tbody>${rowsHtml}</tbody></table>`;
}

async function onEvalFileSelected() {
  const f = $("evalFileInput").files[0];
  $("evalFileInput").value = "";
  if (!f) return;
  state.evalFilePending = f;
  await submitEvalFile(f, "", "", "");
}

async function submitEvalFile(file, textCol, sentCol, emoCol) {
  const fd = new FormData();
  fd.append("file", file);
  fd.append("text_col", textCol);
  fd.append("sent_col", sentCol);
  fd.append("emo_col", emoCol);
  $("manualEvalBox").textContent = "Đang chạy kiểm chứng mô hình trên tệp nhãn tay...";
  const res = await fetch("/api/verify/manual", { method: "POST", body: fd });
  const data = await res.json();
  if (!res.ok) return alert(data.detail || "Lỗi kiểm chứng.");

  if (data.needs_mapping) {
    const cols = data.columns || [];
    const opt = ["(Không có)", ...cols];
    $("evalTextCol").innerHTML = cols.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join("");
    $("evalSentCol").innerHTML = opt.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join("");
    $("evalEmoCol").innerHTML = opt.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join("");
    $("evalTextCol").value = data.suggested_text || cols[0];
    $("evalMapModal").classList.remove("hidden");
    return;
  }

  let html = `<div>Đã kiểm chứng <strong>${data.total_rows}</strong> mẫu.</div>`;
  for (const [key, title] of [["sentiment", "Sắc thái (Sentiment)"], ["emotion", "Cảm xúc (Emotion)"]]) {
    const block = data[key];
    if (!block) continue;
    html += `
      <div style="margin-top:12px">
        <strong style="color:var(--primary)">${title} — Accuracy: ${block.accuracy}% (${block.count} mẫu)</strong>
        <pre class="eval-report">${escapeHtml(block.report)}</pre>
      </div>`;
  }
  $("manualEvalBox").innerHTML = html;
}

async function runManualEvalWithMapping() {
  if (!state.evalFilePending) return;
  const s = $("evalSentCol").value === "(Không có)" ? "" : $("evalSentCol").value;
  const e = $("evalEmoCol").value === "(Không có)" ? "" : $("evalEmoCol").value;
  if (!s && !e) return alert("Vui lòng chọn ít nhất 1 cột nhãn thật.");
  $("evalMapModal").classList.add("hidden");
  await submitEvalFile(state.evalFilePending, $("evalTextCol").value, s, e);
}

// ── CẤU HÌNH & XUẤT BÁO CÁO ────────────────────────────────────────────────
async function onIndustryChange() {
  const res = await fetch("/api/config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      shop_name: state.config.shop_name,
      low_conf_threshold: state.config.low_conf_threshold,
      emoji_mode: state.config.emoji_mode,
      max_rows: state.config.max_rows,
      batch_size: state.config.batch_size,
      industry: $("industrySelect").value,
      session_id: state.currentSessionId
    })
  });
  const upd = await res.json();
  if (!res.ok) return showToast(upd.detail || "Không thể đổi ngành hàng.");
  await loadConfig();
  if (state.records.length && upd.records) {
    onRecordsLoaded(upd.records);
  }
  showToast("Đã chuyển bộ từ khóa ngành hàng!");
}

async function openSettingsModal() {
  await loadConfig();
  const c = state.config;
  $("cfgShopName").value = c.shop_name;
  $("cfgLowConf").value = c.low_conf_threshold;
  $("cfgEmojiMode").value = c.emoji_mode;
  $("cfgMaxRows").value = c.max_rows;
  $("cfgBatchSize").value = c.batch_size;

  const badge = $("cfgGeminiKeyBadge");
  if (c.gemini_has_key) {
    badge.className = "gemini-key-status ok";
    badge.textContent = `Đã lưu: ${c.gemini_key_masked || "***"}`;
  } else {
    badge.className = "gemini-key-status missing";
    badge.textContent = "Chưa có key";
  }
  $("cfgGeminiKey").value = "";
  $("cfgClearGeminiKey").checked = false;
  const models = c.gemini_models || ["gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-3.1-pro-preview", "gemini-4-argon", "gemini-4-carbon"];
  $("cfgGeminiModel").innerHTML = models.map((m) => `<option value="${escapeHtml(m)}">${escapeHtml(m)}</option>`).join("");
  $("cfgGeminiModel").value = models.includes(c.gemini_model) ? c.gemini_model : models[0];

  $("cfgTopicsText").value = Object.entries(c.topics_dict || {})
    .map(([k, v]) => `${k}: ${v.join(", ")}`)
    .join("\n");
  $("settingsModal").classList.remove("hidden");
}

async function saveSettings() {
  const topics = {};
  $("cfgTopicsText").value.split(/\r?\n/).forEach((line) => {
    if (!line.includes(":")) return;
    const idx = line.indexOf(":");
    const name = line.slice(0, idx).trim();
    const kws = line.slice(idx + 1).split(",").map((x) => x.trim()).filter(Boolean);
    if (name) topics[name] = kws;
  });

  const payload = {
    shop_name: $("cfgShopName").value || "Shop",
    low_conf_threshold: Number($("cfgLowConf").value),
    emoji_mode: $("cfgEmojiMode").value,
    max_rows: Number($("cfgMaxRows").value),
    batch_size: Number($("cfgBatchSize").value),
    industry: $("industrySelect").value,
    topics_dict: topics,
    gemini_model: $("cfgGeminiModel").value,
    clear_gemini_key: $("cfgClearGeminiKey").checked,
    session_id: state.currentSessionId
  };
  const newKey = $("cfgGeminiKey").value.trim();
  if (newKey) payload.gemini_api_key = newKey;

  const res = await fetch("/api/config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload)
  });
  const data = await res.json();
  if (!res.ok) return alert(data.detail || "Lỗi lưu cấu hình.");
  $("settingsModal").classList.add("hidden");
  await loadConfig();
  if (state.records.length) onRecordsLoaded(data.records);
  showToast("Đã lưu cấu hình!");
}

function openExportModal(fmt) {
  if (!state.records.length) return showToast("Chưa có dữ liệu để xuất.");
  state.exportFmt = fmt;
  $("exportModalTitle").textContent = fmt === "csv" ? "Xuất báo cáo CSV (UTF-8 BOM)" : "Xuất báo cáo Excel (.xlsx)";
  $("expFilteredCnt").textContent = state.filtered.length;
  $("expAllCnt").textContent = state.records.length;
  $("expUnprocCnt").textContent = state.records.filter((r) => !r.processed).length;
  $("exportModal").classList.remove("hidden");
}

async function doExport() {
  const scope = document.querySelector('input[name="exportScope"]:checked').value;
  $("exportModal").classList.add("hidden");
  const url = state.exportFmt === "csv" ? "/api/export/csv" : "/api/export/xlsx";
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: state.currentSessionId, scope, stts: state.filtered.map((r) => r.stt) })
  });
  if (!res.ok) {
    const err = await res.json();
    return alert(err.detail || "Lỗi xuất báo cáo.");
  }
  const blob = await res.blob();
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = state.exportFmt === "csv" ? "bao_cao_phan_tich.csv" : "bao_cao_phan_tich.xlsx";
  a.click();
  URL.revokeObjectURL(a.href);
}

// ── GEMINI AI SOLUTIONS ────────────────────────────────────────────────────
function refreshSolutionsTabHeader() {
  const statusEl = $("solutionsKeyStatus");
  const scopeEl = $("solutionsScopeDesc");
  if (!statusEl || !scopeEl) return;

  const cfg = state.config || {};
  if (cfg.gemini_has_key) {
    statusEl.className = "gemini-key-status ok";
    statusEl.textContent = `Đã cấu hình API Key (${cfg.gemini_key_masked || "***"}) • Model: ${cfg.gemini_model || "gemini-3.8-flash"}`;
  } else {
    statusEl.className = "gemini-key-status missing";
    statusEl.textContent = "Chưa có Gemini API Key — bấm 'Cấu hình API Key' để nhập";
  }

  if (state.records.length) {
    const scopeCnt = state.filtered.length;
    const negCnt = state.filtered.filter((r) => r.sentiment === "tiêu cực" || r.sentiment === "rất tiêu cực").length;
    scopeEl.innerHTML = `Phạm vi phân tích hiện tại: <strong>${scopeCnt.toLocaleString()}</strong> đánh giá đang lọc (gồm <strong>${negCnt.toLocaleString()}</strong> tiêu cực / rất tiêu cực). Dữ liệu chỉ gửi lên Gemini AI khi bạn bấm nút bên cạnh.`;
  } else {
    scopeEl.textContent = "Tổng hợp nguyên nhân gốc rễ và đề xuất giải pháp vận hành / CSKH từ tập đánh giá đang lọc. Dữ liệu chỉ gửi lên Google Gemini API khi bạn bấm nút bên cạnh.";
  }
}

function renderSingleGeminiBox(rec) {
  const box = $("singleGeminiBox");
  if (!rec || !rec.gemini_advice) {
    box.classList.add("hidden");
    box.innerHTML = "";
    return;
  }
  const adv = rec.gemini_advice;
  const actionsHtml = (adv.internal_actions || []).map((a) => `<li>${escapeHtml(a)}</li>`).join("");
  box.innerHTML = `
    <div class="gemini-single-head">
      <span>Phân tích &amp; Giải pháp riêng (Gemini AI)</span>
      <span class="gemini-model-tag">${escapeHtml(adv.model || "gemini")}</span>
    </div>
    <p><strong>Nguyên nhân gốc rễ:</strong> ${escapeHtml(adv.root_cause || "")}</p>
    ${actionsHtml ? `<div><strong>Hành động nội bộ gợi ý:</strong><ul>${actionsHtml}</ul></div>` : ""}`;
  box.classList.remove("hidden");
}

async function runGeminiSingleAdvice() {
  if (state.selectedStt == null || !state.currentSessionId) return showToast("Hãy chọn 1 dòng đánh giá trước.");
  const rec = state.records.find((r) => r.stt === state.selectedStt);
  if (!rec) return;

  const btn = $("btnGeminiSingle");
  const origHtml = btn.innerHTML;
  btn.disabled = true;
  btn.textContent = "Đang hỏi Gemini...";
  try {
    const res = await fetch("/api/gemini/advise_single", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        session_id: state.currentSessionId,
        stt: rec.stt,
        tone: $("toneSelect").value,
        customer_name: $("custNameInput").value || "bạn"
      })
    });
    const data = await res.json();
    if (!res.ok) {
      showToast(data.detail || "Lỗi gọi Gemini API.", 4200);
      if (res.status === 400 || res.status === 401 || res.status === 403) {
        if (confirm(`${data.detail}\n\nMở cửa sổ Cấu hình để kiểm tra API Key?`)) openSettingsModal();
      }
      return;
    }

    rec.gemini_advice = data;
    if (data.suggested_reply) {
      rec.reply = data.suggested_reply;
      $("txtReplyEdit").value = data.suggested_reply;
      renderTable();
    }
    renderSingleGeminiBox(rec);
    showToast("Đã nhận giải pháp & câu trả lời riêng từ Gemini AI!");
  } catch (err) {
    showToast("Không kết nối được máy chủ: " + err.message, 3500);
  } finally {
    btn.disabled = false;
    btn.innerHTML = origHtml;
  }
}

function severityBadgeClass(sev) {
  const s = String(sev || "").toLowerCase();
  if (s.includes("khẩn")) return "prio-khan";
  if (s.includes("cao")) return "prio-cao";
  return "prio-tb";
}

function renderShopSolutions(data) {
  const area = $("solutionsResultArea");
  const stats = data.digest_stats || {};
  const cardsHtml = (data.issue_solutions || []).map((item) => {
    const sols = (item.solutions || []).map((s) => `<li>${escapeHtml(s)}</li>`).join("");
    return `
      <div class="solution-card">
        <div class="solution-card-head">
          <h4>${escapeHtml(item.issue || "Vấn đề")}</h4>
          <span class="pill ${severityBadgeClass(item.severity)}">${escapeHtml(item.severity || "Trung bình")}</span>
        </div>
        <div>
          <div class="sol-section-label">Bằng chứng dữ liệu</div>
          <p>${escapeHtml(item.evidence || "—")}</p>
        </div>
        <div>
          <div class="sol-section-label">Nguyên nhân gốc rễ</div>
          <p>${escapeHtml(item.root_cause || "—")}</p>
        </div>
        <div>
          <div class="sol-section-label">Giải pháp thực thi</div>
          <ul>${sols || "<li>Chưa có chi tiết</li>"}</ul>
        </div>
        <div class="sol-impact">Tác động kỳ vọng: ${escapeHtml(item.expected_impact || "Cải thiện trải nghiệm khách hàng")}</div>
      </div>`;
  }).join("");

  const checklistHtml = (data.cskh_checklist || []).map((c) => `<li>${escapeHtml(c)}</li>`).join("");

  area.innerHTML = `
    <div class="solutions-summary-banner">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:6px;">
        <h4 style="margin:0;">Tổng quan &amp; Định hướng xử lý</h4>
        <span class="gemini-model-tag">${escapeHtml(data.model || "gemini")} • ${stats.total_reviews || 0} mẫu (${stats.negative_pct ?? 0}% tiêu cực)</span>
      </div>
      <p>${escapeHtml(data.executive_summary || "")}</p>
    </div>
    <div class="solutions-grid">${cardsHtml}</div>
    ${checklistHtml ? `<div class="checklist-card"><h4>Checklist hành động ngay cho đội CSKH / Vận hành</h4><ul>${checklistHtml}</ul></div>` : ""}`;
  $("btnCopySolutionsMd").classList.remove("hidden");
}

async function runGeminiShopSolutions() {
  if (!state.records.length || !state.currentSessionId) return showToast("Chưa có dữ liệu đánh giá để tổng hợp giải pháp.");
  const targetStts = state.filtered.length ? state.filtered.map((r) => r.stt) : state.records.map((r) => r.stt);

  const btn = $("btnGenerateShopSolutions");
  btn.disabled = true;
  $("solutionsLoading").classList.remove("hidden");
  try {
    const res = await fetch("/api/gemini/advise_shop", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: state.currentSessionId, stts: targetStts })
    });
    const data = await res.json();
    if (!res.ok) {
      const msg = data.detail || "Lỗi tạo giải pháp Gemini.";
      $("solutionsResultArea").innerHTML = `
        <div class="callout-warn" style="margin-top:0;">
          <strong>Không thể tạo giải pháp từ Gemini API:</strong><br/>
          <span style="word-break:break-word;">${escapeHtml(msg)}</span>
        </div>`;
      showToast("Lỗi gọi Gemini API — xem chi tiết ở khung bên dưới.", 4000);
      if (res.status === 400 || res.status === 401 || res.status === 403) {
        if (confirm(`${msg}\n\nMở cửa sổ Cấu hình để kiểm tra API Key?`)) openSettingsModal();
      }
      return;
    }
    state.shopSolutions = data;
    renderShopSolutions(data);
    await loadGeminiReportsHistory(state.currentSessionId);
    showToast("Đã tạo kế hoạch giải pháp từ Gemini AI!");
  } catch (err) {
    showToast("Lỗi kết nối: " + err.message, 3500);
  } finally {
    btn.disabled = false;
    $("solutionsLoading").classList.add("hidden");
  }
}

async function copySolutionsMarkdown() {
  const d = state.shopSolutions;
  if (!d) return;
  const lines = [
    `# Giải pháp đề xuất bởi Gemini AI (${d.model || ""})`,
    "",
    "## Tổng quan",
    d.executive_summary || "",
    ""
  ];
  (d.issue_solutions || []).forEach((it, idx) => {
    lines.push(`## ${idx + 1}. ${it.issue || "Vấn đề"} [${it.severity || ""}]`);
    lines.push(`- **Bằng chứng:** ${it.evidence || ""}`);
    lines.push(`- **Nguyên nhân:** ${it.root_cause || ""}`);
    lines.push("- **Giải pháp:**");
    (it.solutions || []).forEach((s) => lines.push(`  - ${s}`));
    lines.push(`- **Tác động kỳ vọng:** ${it.expected_impact || ""}`);
    lines.push("");
  });
  if ((d.cskh_checklist || []).length) {
    lines.push("## Checklist CSKH");
    d.cskh_checklist.forEach((c) => lines.push(`- [ ] ${c}`));
  }
  await navigator.clipboard.writeText(lines.join("\n"));
  showToast("Đã sao chép kế hoạch giải pháp dạng Markdown!");
}

// ── MULTI-TENANT: AUTH, LỊCH SỬ PHIÊN, NHÂN SỰ & GHI CHÚ CSKH ──────────────
function bindAuthAndMultiTenantEvents() {
  document.querySelectorAll("[data-auth-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-auth-tab]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      const t = btn.dataset.authTab;
      $("loginForm").classList.toggle("active", t === "login");
      $("regShopForm").classList.toggle("active", t === "regShop");
      $("regStaffForm").classList.toggle("active", t === "regStaff");
      $("authErrBox").classList.add("hidden");
    });
  });

  $("loginForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    await submitAuth("/api/auth/login", {
      username: $("loginUser").value.trim(),
      password: $("loginPass").value
    });
  });

  $("regShopForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    await submitAuth("/api/auth/register_shop", {
      shop_name: $("regShopName").value.trim(),
      industry: $("regShopIndustry").value,
      full_name: $("regOwnerFull").value.trim(),
      username: $("regOwnerUser").value.trim(),
      password: $("regOwnerPass").value
    });
  });

  $("regStaffForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    await submitAuth("/api/auth/register_staff", {
      invite_code: $("regInviteCode").value.trim(),
      full_name: $("regStaffFull").value.trim(),
      username: $("regStaffUser").value.trim(),
      password: $("regStaffPass").value
    });
  });

  $("btnLogout").addEventListener("click", async () => {
    await fetch("/api/auth/logout", { method: "POST" });
    await showAuthView();
  });

  $("btnOpenSessions").addEventListener("click", openSessionsModal);
  $("btnBannerSessions").addEventListener("click", openSessionsModal);
  $("btnOpenStaff").addEventListener("click", openStaffModal);
  $("btnOpenPwd").addEventListener("click", () => {
    $("pwdOld").value = "";
    $("pwdNew").value = "";
    $("pwdModal").classList.remove("hidden");
  });
  $("btnSavePwd").addEventListener("click", changeMyPassword);
  $("btnSaveNote").addEventListener("click", saveDetailNoteAssign);
  $("detailAssignSelect").addEventListener("change", saveDetailNoteAssign);

  $("btnCopyInvite").addEventListener("click", async () => {
    await navigator.clipboard.writeText($("staffInviteCode").textContent.trim());
    showToast("Đã sao chép mã mời!");
  });
  $("btnRotateInvite").addEventListener("click", async () => {
    const res = await fetch("/api/shop/rotate_invite", { method: "POST" });
    const d = await res.json();
    if (res.ok) {
      $("staffInviteCode").textContent = d.invite_code;
      showToast("Đã tạo mã mời mới!");
    }
  });
  $("btnAddStaff").addEventListener("click", createStaffAccount);
}

async function submitAuth(url, payload) {
  const errBox = $("authErrBox");
  errBox.classList.add("hidden");
  try {
    const res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    const data = await res.json();
    if (!res.ok) {
      errBox.textContent = data.detail || "Không thể đăng nhập / đăng ký.";
      errBox.classList.remove("hidden");
      return;
    }
    await onAuthenticated(data.user);
  } catch (err) {
    errBox.textContent = "Lỗi kết nối máy chủ: " + err.message;
    errBox.classList.remove("hidden");
  }
}

async function changeMyPassword() {
  const res = await fetch("/api/auth/change_password", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ old_password: $("pwdOld").value, new_password: $("pwdNew").value })
  });
  const d = await res.json();
  if (!res.ok) return alert(d.detail || "Không thể đổi mật khẩu.");
  $("pwdModal").classList.add("hidden");
  showToast("Đã đổi mật khẩu thành công!");
}

function updateSessionBanner(customLabel) {
  const banner = $("activeSessionBanner");
  const info = $("activeSessionInfo");
  if (!state.currentSessionId && !customLabel) {
    banner.classList.add("hidden");
    return;
  }
  banner.classList.remove("hidden");
  if (customLabel) {
    info.innerHTML = `Phiên đang mở: <strong>${escapeHtml(customLabel)}</strong>`;
  } else if (state.currentSessionMeta) {
    const m = state.currentSessionMeta;
    info.innerHTML = `Phiên đang mở: <strong>${escapeHtml(m.title)}</strong> • Tạo bởi ${escapeHtml(m.created_by_name || "")} (${escapeHtml(m.created_at || "")})`;
  }
}

async function openSessionsModal() {
  $("sessionsModal").classList.remove("hidden");
  const box = $("sessionsListBox");
  box.textContent = "Đang tải danh sách phiên...";
  const res = await fetch("/api/sessions");
  const data = await res.json();
  const list = data.sessions || [];
  if (!list.length) {
    box.innerHTML = `<div class="muted-text">Cửa hàng chưa có phiên phân tích nào được lưu.</div>`;
    return;
  }
  const isOwner = state.user && state.user.role === "owner";
  box.innerHTML = list.map((s) => `
    <div class="history-item">
      <div>
        <div style="font-weight:700;font-size:13.5px;">${escapeHtml(s.title)}</div>
        <div class="muted-text" style="font-size:12px;">
          ${s.total_rows} dòng • Đã xử lý: ${s.processed_count}/${s.total_rows} • Tạo bởi ${escapeHtml(s.created_by_name || "—")} • ${escapeHtml(s.created_at)}
        </div>
      </div>
      <div style="display:flex;gap:6px;flex-wrap:wrap;">
        <button class="btn btn-primary btn-sm" onclick="openSessionById(${s.id}, true)">Mở phiên</button>
        ${isOwner ? `<button class="btn btn-secondary btn-sm" onclick="renameSessionPrompt(${s.id}, '${escapeHtml(s.title).replaceAll("'", "\\'")}')">Đổi tên</button>` : ""}
        ${isOwner ? `<button class="btn btn-danger-soft btn-sm" onclick="deleteSessionById(${s.id})">Xóa</button>` : ""}
      </div>
    </div>`).join("");
}

async function openSessionById(sessionId, closeModal = false) {
  const res = await fetch(`/api/sessions/${sessionId}`);
  const data = await res.json();
  if (!res.ok) return showToast(data.detail || "Không thể mở phiên.");
  state.currentSessionId = sessionId;
  state.currentSessionMeta = data.session;
  state.geminiReports = data.gemini_reports || [];
  onRecordsLoaded(data.records || []);
  updateSessionBanner();
  renderSolutionsHistory();
  if (state.geminiReports.length) {
    state.shopSolutions = state.geminiReports[0];
    renderShopSolutions(state.geminiReports[0]);
  }
  if (closeModal) $("sessionsModal").classList.add("hidden");
}

async function renameSessionPrompt(sessionId, oldTitle) {
  const next = prompt("Nhập tên mới cho phiên phân tích:", oldTitle);
  if (!next || !next.trim()) return;
  const res = await fetch(`/api/sessions/${sessionId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ title: next.trim() })
  });
  if (res.ok) {
    if (state.currentSessionId === sessionId && state.currentSessionMeta) {
      state.currentSessionMeta.title = next.trim();
      updateSessionBanner();
    }
    await openSessionsModal();
    showToast("Đã đổi tên phiên!");
  }
}

async function deleteSessionById(sessionId) {
  if (!confirm("Xóa vĩnh viễn phiên phân tích này và toàn bộ kết quả bên trong?")) return;
  const res = await fetch(`/api/sessions/${sessionId}`, { method: "DELETE" });
  if (res.ok) {
    if (state.currentSessionId === sessionId) {
      state.currentSessionId = null;
      state.currentSessionMeta = null;
      onRecordsLoaded([]);
      updateSessionBanner();
    }
    await openSessionsModal();
    showToast("Đã xóa phiên phân tích!");
  }
}

async function loadShopStaff() {
  try {
    const res = await fetch("/api/staff");
    if (!res.ok) return;
    const d = await res.json();
    state.shopStaff = d.staff || [];
  } catch {}
}

function populateAssignSelect(rec) {
  const sel = $("detailAssignSelect");
  if (!sel || !state.user) return;
  const isOwner = state.user.role === "owner";
  const opts = [`<option value="">-- Chưa phân công --</option>`];
  state.shopStaff.filter((u) => u.is_active).forEach((u) => {
    if (isOwner || u.id === state.user.user_id || u.id === rec.assigned_to) {
      opts.push(`<option value="${u.id}">${escapeHtml(u.full_name)} (${u.role === "owner" ? "Chủ shop" : "CSKH"})</option>`);
    }
  });
  sel.innerHTML = opts.join("");
  sel.value = rec.assigned_to ? String(rec.assigned_to) : "";
}

async function saveDetailNoteAssign() {
  if (state.selectedStt == null || !state.currentSessionId) return;
  const rec = state.records.find((r) => r.stt === state.selectedStt);
  if (!rec) return;
  const val = $("detailAssignSelect").value;
  const res = await fetch("/api/records/note", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      session_id: state.currentSessionId,
      stt: rec.stt,
      internal_note: $("detailNoteInput").value,
      assigned_to: val ? Number(val) : null,
      clear_assign: !val
    })
  });
  const d = await res.json();
  if (!res.ok) return showToast(d.detail || "Không thể lưu ghi chú.");
  if (d.record) {
    rec.internal_note = d.record.internal_note;
    rec.assigned_to = d.record.assigned_to;
    rec.assigned_to_name = d.record.assigned_to_name;
  }
  showToast("Đã lưu ghi chú & phân công CSKH!");
}

async function openStaffModal() {
  $("staffModal").classList.remove("hidden");
  const res = await fetch("/api/staff");
  const d = await res.json();
  if (!res.ok) return showToast(d.detail || "Không thể tải danh sách nhân sự.");
  state.shopStaff = d.staff || [];
  $("staffInviteCode").textContent = d.invite_code || "—";

  const rows = state.shopStaff.map((u) => {
    const isOwner = u.role === "owner";
    const statusTxt = u.is_active ? "Đang hoạt động" : "Đã khóa";
    const btn = isOwner
      ? `<span class="muted-text">Chủ shop</span>`
      : `<button class="btn ${u.is_active ? "btn-danger-soft" : "btn-green-soft"} btn-sm" onclick="toggleStaffActive(${u.id}, ${!u.is_active})">${u.is_active ? "Khóa" : "Mở khóa"}</button>`;
    return `<tr><td>${escapeHtml(u.full_name)}</td><td><code>${escapeHtml(u.username)}</code></td><td>${isOwner ? "Chủ shop" : "CSKH"}</td><td>${statusTxt}</td><td>${btn}</td></tr>`;
  }).join("");
  $("staffListBox").innerHTML = `<table class="data-table compact"><thead><tr><th>Họ tên</th><th>Tài khoản</th><th>Vai trò</th><th>Trạng thái</th><th>Thao tác</th></tr></thead><tbody>${rows}</tbody></table>`;
}

async function createStaffAccount() {
  const res = await fetch("/api/staff", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      full_name: $("newStaffFull").value.trim(),
      username: $("newStaffUser").value.trim(),
      password: $("newStaffPass").value
    })
  });
  const d = await res.json();
  if (!res.ok) return alert(d.detail || "Không thể tạo nhân viên.");
  $("newStaffFull").value = "";
  $("newStaffUser").value = "";
  $("newStaffPass").value = "";
  await openStaffModal();
  showToast("Đã tạo tài khoản nhân viên CSKH!");
}

async function toggleStaffActive(userId, nextActive) {
  const res = await fetch(`/api/staff/${userId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ is_active: nextActive })
  });
  if (res.ok) {
    await openStaffModal();
    showToast(nextActive ? "Đã mở khóa tài khoản!" : "Đã khóa tài khoản!");
  }
}

async function loadGeminiReportsHistory(sessionId) {
  if (!sessionId) return;
  const res = await fetch(`/api/gemini/reports/${sessionId}`);
  if (!res.ok) return;
  const d = await res.json();
  state.geminiReports = d.reports || [];
  renderSolutionsHistory();
}

function renderSolutionsHistory() {
  const box = $("solutionsHistoryBox");
  if (!box) return;
  if (!state.geminiReports || !state.geminiReports.length) {
    box.classList.add("hidden");
    box.innerHTML = "";
    return;
  }
  box.classList.remove("hidden");
  box.innerHTML = `<div class="card" style="padding:14px;">
    <h4 style="margin:0 0 10px;font-size:14px;">Lịch sử báo cáo giải pháp Gemini của phiên này (${state.geminiReports.length})</h4>
    ${state.geminiReports.map((r, idx) => `
      <div class="history-item">
        <div>
          <strong>#${state.geminiReports.length - idx} • ${escapeHtml(r.model || "")}</strong> (${escapeHtml(r.scope_desc || "")})
          <div class="muted-text" style="font-size:12px;">Tạo bởi ${escapeHtml(r.created_by_name || "")} • ${escapeHtml(r.created_at || "")}</div>
        </div>
        <button class="btn btn-secondary btn-sm" onclick="viewSavedGeminiReport(${idx})">Xem lại</button>
      </div>`).join("")}
  </div>`;
}

function viewSavedGeminiReport(idx) {
  const rep = state.geminiReports[idx];
  if (!rep) return;
  state.shopSolutions = rep;
  renderShopSolutions(rep);
}

document.addEventListener("DOMContentLoaded", init);
