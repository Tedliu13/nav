import os
from typing import Any, Dict, List

from flask import Flask, jsonify, render_template, request
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.utils import secure_filename

from rag_core import RAGService
from storage import DEFAULT_SETTINGS, StorageManager


app = Flask(__name__)
# 讓 Flask 正確識別 Railway 反向代理傳來的 HTTPS / Host 資訊。
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
app.config["MAX_CONTENT_LENGTH"] = 100 * 1024 * 1024
app.config["PREFERRED_URL_SCHEME"] = "https"

storage = StorageManager()
rag_service = RAGService(storage)


def _parse_settings(payload: Dict[str, Any]) -> Dict[str, Any]:
    # 將前端傳入的設定做型別轉換與基本驗證，避免寫入不合法參數。
    settings = DEFAULT_SETTINGS.copy()
    settings.update(payload or {})
    settings["use_rag"] = bool(settings.get("use_rag", True))
    settings["temperature"] = float(settings.get("temperature", 0))
    settings["top_k"] = int(settings.get("top_k", 4))
    settings["chunk_size"] = int(settings.get("chunk_size", 1000))
    settings["overlap"] = int(settings.get("overlap", 150))
    settings["history_rounds"] = int(settings.get("history_rounds", 4))
    settings["system_prompt"] = str(settings.get("system_prompt", "")).strip()
    if settings["chunk_size"] <= 0:
        raise ValueError("chunk_size 必須大於 0。")
    if settings["overlap"] < 0 or settings["overlap"] >= settings["chunk_size"]:
        raise ValueError("overlap 必須介於 0 到 chunk_size - 1。")
    if settings["top_k"] <= 0:
        raise ValueError("top_k 必須大於 0。")
    if settings["history_rounds"] < 0:
        raise ValueError("history_rounds 不可小於 0。")
    return settings


def _response_bootstrap(settings: Dict[str, Any]) -> Dict[str, Any]:
    # 首頁初始化時需要的資料集中由這裡回傳，避免前端額外串多支 API。
    return {
        "settings": settings,
        "documents": storage.list_pdfs(),
        "index_status": rag_service.get_index_status(
            chunk_size=settings["chunk_size"],
            overlap=settings["overlap"],
        ),
    }


@app.route("/")
def home() -> str:
    return render_template("index.html")


@app.get("/api/bootstrap")
def bootstrap() -> Any:
    settings = storage.load_settings()
    return jsonify(_response_bootstrap(settings))


@app.post("/api/settings/save")
def save_settings() -> Any:
    payload = request.get_json(silent=True) or {}
    settings = _parse_settings(payload)
    saved = storage.save_settings(settings)
    return jsonify(
        {
            "message": "設定已儲存到 DATA_DIR/settings.json。",
            **_response_bootstrap(saved),
        }
    )


@app.post("/api/settings/load")
def load_settings() -> Any:
    settings = storage.load_settings()
    return jsonify(
        {
            "message": "已從 DATA_DIR/settings.json 載入設定。",
            **_response_bootstrap(settings),
        }
    )


@app.post("/api/upload")
def upload_pdf() -> Any:
    if "file" not in request.files:
        return jsonify({"error": "未收到上傳檔案。"}), 400

    upload = request.files["file"]
    if not upload.filename:
        return jsonify({"error": "請選擇 PDF 檔案。"}), 400

    filename = secure_filename(upload.filename)
    if not filename.lower().endswith(".pdf"):
        return jsonify({"error": "只接受 PDF 檔案。"}), 400

    # PDF 一律寫入 DATA_DIR/kb，確保 Railway Volume 可持久保存。
    upload.save(storage.get_pdf_path(filename))
    settings = storage.load_settings()
    return jsonify(
        {
            "message": f"已上傳 {filename}。若要納入檢索，請重建索引。",
            **_response_bootstrap(settings),
        }
    )


@app.delete("/api/files/<path:filename>")
def delete_file(filename: str) -> Any:
    target = secure_filename(filename)
    deleted = storage.delete_pdf(target)
    if not deleted:
        return jsonify({"error": f"找不到檔案：{target}"}), 404

    settings = storage.load_settings()
    return jsonify(
        {
            "message": f"已刪除 {target}。請重建索引以同步資料狀態。",
            **_response_bootstrap(settings),
        }
    )


@app.post("/api/rebuild-index")
def rebuild_index() -> Any:
    payload = request.get_json(silent=True) or {}
    settings = _parse_settings(payload)
    # 重建索引時直接採用目前 UI 參數，並同步寫入 index_config.json。
    status = rag_service.build_index(
        chunk_size=settings["chunk_size"],
        overlap=settings["overlap"],
    )
    return jsonify(
        {
            "message": "索引重建完成。",
            "index_status": status,
            "documents": storage.list_pdfs(),
        }
    )


@app.post("/api/chat")
def chat() -> Any:
    payload = request.get_json(silent=True) or {}
    settings = _parse_settings(payload.get("settings") or {})
    user_prompt = str(payload.get("question", "")).strip()
    if not user_prompt:
        return jsonify({"error": "請輸入問題。"}), 400

    history_payload = payload.get("history") or []
    history: List[Dict[str, str]] = [
        {
            "user": str(item.get("user", "")).strip(),
            "assistant": str(item.get("assistant", "")).strip(),
        }
        for item in history_payload
        if isinstance(item, dict)
    ]
    if settings["history_rounds"] == 0:
        history = []
    else:
        history = history[-settings["history_rounds"] :]

    contexts: List[Dict[str, Any]] = []
    # RAG 開啟時一定先做向量檢索，再把 context 交給模型。
    if settings["use_rag"]:
        contexts = rag_service.retrieve(user_prompt, settings["top_k"])

    result = rag_service.generate_answer(
        system_prompt=settings["system_prompt"],
        user_prompt=user_prompt,
        contexts=contexts,
        history=history,
        use_rag=settings["use_rag"],
        temperature=settings["temperature"],
    )

    return jsonify(
        {
            "answer": result["answer"],
            "contexts": contexts,
            "context_text": result["context_text"],
            "model": result["model"],
            "index_status": rag_service.get_index_status(
                chunk_size=settings["chunk_size"],
                overlap=settings["overlap"],
            ),
        }
    )


@app.post("/api/clear-chat")
def clear_chat() -> Any:
    return jsonify({"message": "對話已清空。"})


@app.errorhandler(Exception)
def handle_error(error: Exception) -> Any:
    return jsonify({"error": str(error)}), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "8000")), debug=True)
