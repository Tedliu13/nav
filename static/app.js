const state = {
  settings: null,
  documents: [],
  indexStatus: null,
  history: [],
  contexts: [],
  contextText: "",
};

const el = {};

document.addEventListener("DOMContentLoaded", async () => {
  bindElements();
  bindEvents();
  await loadBootstrap();
});

function bindElements() {
  el.systemPrompt = document.getElementById("systemPrompt");
  el.useRag = document.getElementById("useRag");
  el.temperature = document.getElementById("temperature");
  el.topK = document.getElementById("topK");
  el.historyRounds = document.getElementById("historyRounds");
  el.chunkSize = document.getElementById("chunkSize");
  el.overlap = document.getElementById("overlap");
  el.indexHint = document.getElementById("indexHint");
  el.chatMessages = document.getElementById("chatMessages");
  el.questionInput = document.getElementById("questionInput");
  el.docList = document.getElementById("docList");
  el.docCount = document.getElementById("docCount");
  el.indexSummary = document.getElementById("indexSummary");
  el.contextList = document.getElementById("contextList");
  el.contextText = document.getElementById("contextText");
  el.contextStatus = document.getElementById("contextStatus");
  el.dataDirBadge = document.getElementById("dataDirBadge");
  el.statusBadge = document.getElementById("statusBadge");
  el.toast = document.getElementById("toast");
  el.fileInput = document.getElementById("fileInput");
  el.sendBtn = document.getElementById("sendBtn");
}

function bindEvents() {
  document.getElementById("saveSettingsBtn").addEventListener("click", saveSettings);
  document.getElementById("loadSettingsBtn").addEventListener("click", loadSettings);
  document.getElementById("sendBtn").addEventListener("click", sendQuestion);
  document.getElementById("clearChatBtn").addEventListener("click", clearChat);
  document.getElementById("rebuildIndexBtn").addEventListener("click", rebuildIndex);
  document.getElementById("uploadForm").addEventListener("submit", uploadPdf);
  [el.chunkSize, el.overlap, el.useRag].forEach((node) => {
    node.addEventListener("input", () => {
      renderIndexWarning();
      renderContexts();
    });
    node.addEventListener("change", () => {
      renderIndexWarning();
      renderContexts();
    });
  });
}

async function loadBootstrap() {
  // 啟動時先向後端拿目前設定、文件清單與索引狀態。
  const data = await api("/api/bootstrap");
  applyBootstrap(data);
  toast("已載入目前設定與資料狀態。");
}

function applyBootstrap(data) {
  state.settings = data.settings;
  state.documents = data.documents;
  state.indexStatus = data.index_status;
  fillSettings(data.settings);
  renderDocuments();
  renderIndexStatus();
  renderIndexWarning();
  renderChat();
  renderContexts();
}

function fillSettings(settings) {
  el.systemPrompt.value = settings.system_prompt || "";
  el.useRag.checked = Boolean(settings.use_rag);
  el.temperature.value = settings.temperature;
  el.topK.value = settings.top_k;
  el.historyRounds.value = settings.history_rounds;
  el.chunkSize.value = settings.chunk_size;
  el.overlap.value = settings.overlap;
}

function collectSettings() {
  // 所有控制參數統一從畫面讀取，避免各 API 取值不一致。
  return {
    system_prompt: el.systemPrompt.value.trim(),
    use_rag: el.useRag.checked,
    temperature: Number(el.temperature.value || 0),
    top_k: Number(el.topK.value || 4),
    history_rounds: Number(el.historyRounds.value || 4),
    chunk_size: Number(el.chunkSize.value || 1000),
    overlap: Number(el.overlap.value || 150),
  };
}

function getHistoryForRequest(historyRounds) {
  if (historyRounds === 0) {
    return [];
  }
  return state.history.slice(-historyRounds);
}

function renderDocuments() {
  el.docCount.textContent = String(state.documents.length);
  if (!state.documents.length) {
    el.docList.innerHTML = '<div class="doc-item">目前尚無 PDF 文件。</div>';
    return;
  }

  el.docList.innerHTML = state.documents
    .map(
      (doc) => `
        <div class="doc-item">
          <div class="meta-list">
            <strong>${escapeHtml(doc.name)}</strong>
            <span>大小：${formatBytes(doc.size)}</span>
            <span>更新：${formatDate(doc.modified_at)}</span>
          </div>
          <button class="btn btn-ghost" data-delete="${encodeURIComponent(doc.name)}">刪除</button>
        </div>
      `
    )
    .join("");

  el.docList.querySelectorAll("[data-delete]").forEach((button) => {
    button.addEventListener("click", async () => {
      const filename = decodeURIComponent(button.dataset.delete);
      const data = await api(`/api/files/${encodeURIComponent(filename)}`, {
        method: "DELETE",
      });
      state.documents = data.documents;
      state.indexStatus = data.index_status;
      renderDocuments();
      renderIndexStatus();
      renderIndexWarning();
      toast(data.message);
    });
  });
}

function renderIndexStatus() {
  const status = state.indexStatus;
  if (!status) {
    return;
  }

  el.dataDirBadge.textContent = status.data_dir;
  const hasWarnings = status.warnings && status.warnings.length > 0;
  el.statusBadge.textContent = hasWarnings ? "需要注意" : "狀態正常";
  el.statusBadge.className = `badge ${hasWarnings ? "" : "badge-muted"}`.trim();

  const config = status.index_config || {};
  const summaryLines = [
    `知識庫資料夾：${status.kb_dir}`,
    `索引資料夾：${status.index_dir}`,
    `目前文件數：${status.current_documents.length}`,
    `索引存在：${status.has_index ? "是" : "否"}`,
  ];

  if (status.has_index) {
    summaryLines.push(`索引 chunk_size：${config.chunk_size}`);
    summaryLines.push(`索引 overlap：${config.overlap}`);
    summaryLines.push(`索引 chunk 數：${config.chunk_count ?? "-"}`);
    summaryLines.push(`建立時間：${formatDate(config.built_at)}`);
  }

  if (status.warnings && status.warnings.length) {
    summaryLines.push(`提醒：${status.warnings.join(" | ")}`);
  }

  el.indexSummary.innerHTML = summaryLines.map((line) => `<span>${escapeHtml(line)}</span>`).join("");
}

function renderIndexWarning() {
  const status = state.indexStatus;
  if (!status) {
    return;
  }

  const currentChunk = Number(el.chunkSize.value || 0);
  const currentOverlap = Number(el.overlap.value || 0);
  const config = status.index_config || {};
  const warnings = [...(status.warnings || [])];

  if (
    status.has_index &&
    (config.chunk_size !== currentChunk || config.overlap !== currentOverlap)
  ) {
    warnings.push("你已修改 chunk_size 或 overlap，必須重建索引後才會套用到檢索。");
  }

  if (!warnings.length) {
    el.indexHint.classList.add("hidden");
    el.indexHint.textContent = "";
    return;
  }

  el.indexHint.classList.remove("hidden");
  el.indexHint.textContent = warnings.join(" ");
}

function renderChat() {
  if (!state.history.length) {
    el.chatMessages.innerHTML = '<div class="message assistant"><div class="message-role">系統</div><div>尚無對話，請先輸入問題。</div></div>';
    return;
  }

  const blocks = [];
  state.history.forEach((turn) => {
    blocks.push(`
      <div class="message user">
        <div class="message-role">使用者</div>
        <div>${escapeHtml(turn.user).replace(/\n/g, "<br>")}</div>
      </div>
    `);
    blocks.push(`
      <div class="message assistant">
        <div class="message-role">助理</div>
        <div>${escapeHtml(turn.assistant).replace(/\n/g, "<br>")}</div>
      </div>
    `);
  });
  el.chatMessages.innerHTML = blocks.join("");
  el.chatMessages.scrollTop = el.chatMessages.scrollHeight;
}

function renderContexts() {
  const useRag = el.useRag ? el.useRag.checked : true;
  if (!useRag) {
    el.contextStatus.textContent = "本次關閉 RAG，未使用任何 Context。";
    el.contextList.innerHTML = '<div class="context-item">RAG OFF，本次不檢索文件。</div>';
    el.contextText.textContent = "本次未傳送 Context。";
    return;
  }

  if (!state.contexts.length) {
    el.contextStatus.textContent = "尚未檢索到內容，或本次尚未送出查詢。";
    el.contextList.innerHTML = '<div class="context-item">目前沒有可顯示的檢索結果。</div>';
    el.contextText.textContent = state.contextText || "尚未有 Context。";
    return;
  }

  el.contextStatus.textContent = `本次共取用 ${state.contexts.length} 個 chunks。`;
  el.contextList.innerHTML = state.contexts
    .map((item) => {
      const pageText =
        item.page_from === item.page_to ? `${item.page_from}` : `${item.page_from}-${item.page_to}`;
      return `
        <div class="context-item">
          <div class="meta-list">
            <strong>Rank ${item.rank} | ${escapeHtml(item.source_file)}</strong>
            <span>頁碼：${escapeHtml(pageText)}</span>
            <span>Chunk ID：${escapeHtml(item.chunk_id)}</span>
            <span>距離：${Number(item.distance).toFixed(4)} / 分數：${Number(item.score).toFixed(4)}</span>
          </div>
          <pre>${escapeHtml(item.text)}</pre>
        </div>
      `;
    })
    .join("");
  el.contextText.textContent = state.contextText || "本次未傳送 Context。";
}

async function saveSettings() {
  const data = await api("/api/settings/save", {
    method: "POST",
    body: JSON.stringify(collectSettings()),
  });
  applyBootstrap(data);
  toast(data.message);
}

async function loadSettings() {
  const data = await api("/api/settings/load", { method: "POST" });
  applyBootstrap(data);
  toast(data.message);
}

async function rebuildIndex() {
  const data = await api("/api/rebuild-index", {
    method: "POST",
    body: JSON.stringify(collectSettings()),
  });
  state.documents = data.documents;
  state.indexStatus = data.index_status;
  renderDocuments();
  renderIndexStatus();
  renderIndexWarning();
  toast(data.message);
}

async function uploadPdf(event) {
  event.preventDefault();
  const file = el.fileInput.files[0];
  if (!file) {
    toast("請先選擇 PDF 檔案。");
    return;
  }

  const formData = new FormData();
  formData.append("file", file);
  const data = await api("/api/upload", {
    method: "POST",
    body: formData,
    isFormData: true,
  });
  applyBootstrap(data);
  el.fileInput.value = "";
  toast(data.message);
}

async function sendQuestion() {
  const question = el.questionInput.value.trim();
  if (!question) {
    toast("請先輸入問題。");
    return;
  }

  const settings = collectSettings();
  el.sendBtn.disabled = true;

  try {
    const data = await api("/api/chat", {
      method: "POST",
      body: JSON.stringify({
        question,
        settings,
        history: getHistoryForRequest(settings.history_rounds),
      }),
    });
    state.history.push({ user: question, assistant: data.answer });
    state.contexts = data.contexts || [];
    state.contextText = data.context_text || "";
    state.indexStatus = data.index_status;
    el.questionInput.value = "";
    renderChat();
    renderIndexStatus();
    renderIndexWarning();
    renderContexts();
  } finally {
    el.sendBtn.disabled = false;
  }
}

async function clearChat() {
  await api("/api/clear-chat", { method: "POST" });
  state.history = [];
  state.contexts = [];
  state.contextText = "";
  renderChat();
  renderContexts();
  toast("對話已清空。");
}

async function api(url, options = {}) {
  const init = {
    method: options.method || "GET",
    headers: options.isFormData ? {} : { "Content-Type": "application/json" },
    body: options.body,
  };
  const response = await fetch(url, init);
  const data = await response.json();
  if (!response.ok) {
    toast(data.error || "發生錯誤。");
    throw new Error(data.error || "Request failed");
  }
  return data;
}

function toast(message) {
  el.toast.textContent = message;
  el.toast.classList.remove("hidden");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => {
    el.toast.classList.add("hidden");
  }, 3200);
}

function escapeHtml(text) {
  return String(text ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function formatBytes(bytes) {
  if (!Number.isFinite(bytes)) {
    return "-";
  }
  const units = ["B", "KB", "MB", "GB"];
  let size = bytes;
  let unit = 0;
  while (size >= 1024 && unit < units.length - 1) {
    size /= 1024;
    unit += 1;
  }
  return `${size.toFixed(size >= 10 || unit === 0 ? 0 : 1)} ${units[unit]}`;
}

function formatDate(isoString) {
  if (!isoString) {
    return "-";
  }
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) {
    return isoString;
  }
  return date.toLocaleString("zh-TW", { hour12: false });
}
