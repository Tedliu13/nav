import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List


DEFAULT_SETTINGS: Dict[str, Any] = {
    "use_rag": True,
    "temperature": 0.0,
    "top_k": 4,
    "chunk_size": 1000,
    "overlap": 150,
    "history_rounds": 4,
    "system_prompt": (
        "你是一個嚴謹的 PDF 文件問答助理。"
        "若有提供檢索內容，請優先根據內容回答，避免杜撰。"
        "若資料不足，請明確說明不足之處。"
    ),
}


class StorageManager:
    """集中管理 Railway Volume 與本機開發的資料目錄。"""

    def __init__(self) -> None:
        project_root = Path(__file__).resolve().parent
        data_root = os.getenv("DATA_DIR", str(project_root / "data"))
        self.data_dir = Path(data_root).resolve()
        self.kb_dir = self.data_dir / "kb"
        self.index_dir = self.data_dir / "index"
        self.settings_path = self.data_dir / "settings.json"
        self.faiss_path = self.index_dir / "faiss.index"
        self.metadata_path = self.index_dir / "metadata.pkl"
        self.index_config_path = self.index_dir / "index_config.json"
        self.ensure_dirs()

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.kb_dir.mkdir(parents=True, exist_ok=True)
        self.index_dir.mkdir(parents=True, exist_ok=True)

    def load_settings(self) -> Dict[str, Any]:
        if not self.settings_path.exists():
            return DEFAULT_SETTINGS.copy()

        try:
            data = json.loads(self.settings_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return DEFAULT_SETTINGS.copy()

        merged = DEFAULT_SETTINGS.copy()
        merged.update(data)
        return merged

    def save_settings(self, settings: Dict[str, Any]) -> Dict[str, Any]:
        merged = DEFAULT_SETTINGS.copy()
        merged.update(settings)
        self.settings_path.write_text(
            json.dumps(merged, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return merged

    def list_pdfs(self) -> List[Dict[str, Any]]:
        files: List[Dict[str, Any]] = []
        for path in sorted(self.kb_dir.glob("*.pdf")):
            stat = path.stat()
            files.append(
                {
                    "name": path.name,
                    "size": stat.st_size,
                    "modified_at": datetime.fromtimestamp(
                        stat.st_mtime,
                        tz=timezone.utc,
                    ).isoformat(),
                }
            )
        return files

    def get_pdf_path(self, filename: str) -> Path:
        return self.kb_dir / filename

    def delete_pdf(self, filename: str) -> bool:
        path = self.get_pdf_path(filename)
        if not path.exists():
            return False
        path.unlink()
        return True

    def collect_document_snapshot(self) -> List[Dict[str, Any]]:
        snapshot: List[Dict[str, Any]] = []
        for item in self.list_pdfs():
            snapshot.append(
                {
                    "name": item["name"],
                    "size": item["size"],
                    "modified_at": item["modified_at"],
                }
            )
        return snapshot
