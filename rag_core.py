import json
import os
import pickle
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import faiss
import fitz
import numpy as np
from openai import OpenAI

from storage import StorageManager


EMBEDDING_MODEL = "text-embedding-3-small"
CHAT_MODEL = "gpt-4o"


class RAGService:
    """處理 PDF 解析、chunk、FAISS、檢索與 OpenAI 問答。"""

    def __init__(self, storage: StorageManager) -> None:
        self.storage = storage
        self._client: Optional[OpenAI] = None
        self._index: Optional[faiss.Index] = None
        self._metadata: Optional[List[Dict[str, Any]]] = None
        self._index_config: Optional[Dict[str, Any]] = None

    def _get_client(self) -> OpenAI:
        if self._client is not None:
            return self._client

        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise RuntimeError("尚未設定 OPENAI_API_KEY 環境變數。")

        self._client = OpenAI(api_key=api_key)
        return self._client

    def _normalize_text(self, text: str) -> str:
        return text.replace("\r", "").strip()

    def _extract_pages(self, pdf_path: Path) -> List[Dict[str, Any]]:
        # 只讀取文字型 PDF，不做 OCR；每頁文字保留頁碼供檢索結果顯示。
        pages: List[Dict[str, Any]] = []
        with fitz.open(pdf_path) as doc:
            for page_index, page in enumerate(doc, start=1):
                text = self._normalize_text(page.get_text("text"))
                if text:
                    pages.append({"page": page_index, "text": text})
        return pages

    def _chunk_pages(
        self,
        filename: str,
        pages: List[Dict[str, Any]],
        chunk_size: int,
        overlap: int,
    ) -> List[Dict[str, Any]]:
        if chunk_size <= 0:
            raise ValueError("chunk_size 必須大於 0。")
        if overlap < 0:
            raise ValueError("overlap 不可小於 0。")
        if overlap >= chunk_size:
            raise ValueError("overlap 必須小於 chunk_size。")

        # 先把整份文件攤平成單一字串，再用字元數滑動切 chunk。
        flattened_parts: List[str] = []
        page_spans: List[Dict[str, Any]] = []
        cursor = 0

        for page in pages:
            text = page["text"]
            flattened_parts.append(text)
            start = cursor
            end = start + len(text)
            page_spans.append({"page": page["page"], "start": start, "end": end})
            cursor = end
            flattened_parts.append("\n")
            cursor += 1

        full_text = "".join(flattened_parts).strip()
        if not full_text:
            return []

        chunks: List[Dict[str, Any]] = []
        # 使用 overlap 控制 chunk 重疊範圍，避免段落在切分後失去上下文。
        step = chunk_size - overlap
        start = 0
        chunk_index = 0

        while start < len(full_text):
            end = min(start + chunk_size, len(full_text))
            chunk_text = full_text[start:end].strip()
            if chunk_text:
                related_pages = sorted(
                    {
                        span["page"]
                        for span in page_spans
                        if span["end"] > start and span["start"] < end
                    }
                )
                page_from = related_pages[0] if related_pages else None
                page_to = related_pages[-1] if related_pages else None
                chunks.append(
                    {
                        "chunk_id": f"{filename}::chunk_{chunk_index:04d}",
                        "source_file": filename,
                        "text": chunk_text,
                        "page_from": page_from,
                        "page_to": page_to,
                        "pages": related_pages,
                        "char_start": start,
                        "char_end": end,
                    }
                )
                chunk_index += 1

            if end >= len(full_text):
                break
            start += step

        return chunks

    def _embed_texts(self, texts: List[str]) -> np.ndarray:
        client = self._get_client()
        vectors: List[List[float]] = []
        batch_size = 32

        # 分批呼叫 embeddings，避免一次送太多文字造成請求過大。
        for index in range(0, len(texts), batch_size):
            batch = texts[index : index + batch_size]
            response = client.embeddings.create(model=EMBEDDING_MODEL, input=batch)
            vectors.extend(item.embedding for item in response.data)

        return np.array(vectors, dtype="float32")

    def build_index(self, chunk_size: int, overlap: int) -> Dict[str, Any]:
        documents = self.storage.list_pdfs()
        if not documents:
            raise RuntimeError("目前沒有可建立索引的 PDF 文件。")

        all_chunks: List[Dict[str, Any]] = []
        for document in documents:
            pdf_path = self.storage.get_pdf_path(document["name"])
            pages = self._extract_pages(pdf_path)
            all_chunks.extend(
                self._chunk_pages(
                    filename=document["name"],
                    pages=pages,
                    chunk_size=chunk_size,
                    overlap=overlap,
                )
            )

        if not all_chunks:
            raise RuntimeError("所有 PDF 都沒有可用文字內容，無法建立索引。")

        # 先做向量化，再建立 FAISS CPU 索引並寫入 DATA_DIR/index。
        embeddings = self._embed_texts([chunk["text"] for chunk in all_chunks])
        index = faiss.IndexFlatL2(embeddings.shape[1])
        index.add(embeddings)
        faiss.write_index(index, str(self.storage.faiss_path))

        with self.storage.metadata_path.open("wb") as handle:
            pickle.dump(all_chunks, handle)

        # index_config 會保存索引對應的 chunk 參數與文件快照，供 UI 比對提示。
        index_config = {
            "chunk_size": chunk_size,
            "overlap": overlap,
            "embedding_model": EMBEDDING_MODEL,
            "document_snapshot": self.storage.collect_document_snapshot(),
            "chunk_count": len(all_chunks),
            "built_at": datetime.now(timezone.utc).isoformat(),
        }
        self.storage.index_config_path.write_text(
            json.dumps(index_config, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        self._index = index
        self._metadata = all_chunks
        self._index_config = index_config
        return self.get_index_status(chunk_size=chunk_size, overlap=overlap)

    def load_index(self) -> bool:
        if self._index is not None and self._metadata is not None:
            return True

        if not (
            self.storage.faiss_path.exists()
            and self.storage.metadata_path.exists()
            and self.storage.index_config_path.exists()
        ):
            return False

        self._index = faiss.read_index(str(self.storage.faiss_path))
        with self.storage.metadata_path.open("rb") as handle:
            self._metadata = pickle.load(handle)
        self._index_config = json.loads(
            self.storage.index_config_path.read_text(encoding="utf-8")
        )
        return True

    def get_index_status(self, chunk_size: int, overlap: int) -> Dict[str, Any]:
        current_docs = self.storage.collect_document_snapshot()
        self.load_index()

        warnings: List[str] = []
        config = self._index_config or {}
        has_index = (
            self.storage.faiss_path.exists()
            and self.storage.metadata_path.exists()
            and self.storage.index_config_path.exists()
        )

        if not current_docs:
            warnings.append("目前知識庫沒有 PDF 文件。")

        if not has_index:
            warnings.append("尚未建立索引，請先重建索引。")
        else:
            indexed_docs = config.get("document_snapshot", [])
            if indexed_docs != current_docs:
                warnings.append("文件清單或版本已變更，請重建索引。")
            if config.get("chunk_size") != chunk_size or config.get("overlap") != overlap:
                warnings.append("目前 UI 的 chunk 參數與已建索引不同，重建索引後才會生效。")

        return {
            "has_index": has_index,
            "warnings": warnings,
            "index_config": config,
            "current_documents": current_docs,
            "data_dir": str(self.storage.data_dir),
            "kb_dir": str(self.storage.kb_dir),
            "index_dir": str(self.storage.index_dir),
        }

    def retrieve(self, query: str, top_k: int) -> List[Dict[str, Any]]:
        if not self.load_index() or self._index is None or self._metadata is None:
            raise RuntimeError("索引尚未建立，無法執行檢索。")

        query_vector = self._embed_texts([query])
        top_k = max(1, min(top_k, len(self._metadata)))
        # FAISS IndexFlatL2 回傳的是距離，數值越小代表越接近。
        distances, indices = self._index.search(query_vector, top_k)

        results: List[Dict[str, Any]] = []
        for rank, (distance, idx) in enumerate(zip(distances[0], indices[0]), start=1):
            if idx < 0:
                continue
            metadata = self._metadata[idx].copy()
            metadata.update(
                {
                    "rank": rank,
                    "distance": float(distance),
                    "score": float(1 / (1 + distance)),
                }
            )
            results.append(metadata)
        return results

    def build_context_text(self, contexts: List[Dict[str, Any]]) -> str:
        if not contexts:
            return ""

        blocks: List[str] = []
        for item in contexts:
            page_label = (
                f"{item['page_from']}"
                if item["page_from"] == item["page_to"]
                else f"{item['page_from']}-{item['page_to']}"
            )
            blocks.append(
                "\n".join(
                    [
                        f"[Rank {item['rank']}]",
                        f"檔案：{item['source_file']}",
                        f"頁碼：{page_label}",
                        f"Chunk：{item['chunk_id']}",
                        item["text"],
                    ]
                )
            )
        return "\n\n==========\n\n".join(blocks)

    def generate_answer(
        self,
        system_prompt: str,
        user_prompt: str,
        contexts: List[Dict[str, Any]],
        history: List[Dict[str, str]],
        use_rag: bool,
        temperature: float,
    ) -> Dict[str, Any]:
        client = self._get_client()
        messages: List[Dict[str, str]] = [{"role": "system", "content": system_prompt}]
        context_text = self.build_context_text(contexts) if use_rag else ""

        # RAG 模式會把真正檢索出的 context 以 system message 方式交給模型。
        if use_rag:
            if context_text:
                messages.append(
                    {
                        "role": "system",
                        "content": (
                            "以下是本次檢索取得的文件內容，請優先根據這些內容回答。"
                            "若內容不足，請直接說明。\n\n"
                            f"{context_text}"
                        ),
                    }
                )
            else:
                messages.append(
                    {
                        "role": "system",
                        "content": "本次啟用 RAG，但沒有檢索到有效內容，請明確說明資料不足。",
                    }
                )

        for turn in history:
            user_message = (turn.get("user") or "").strip()
            assistant_message = (turn.get("assistant") or "").strip()
            if user_message:
                messages.append({"role": "user", "content": user_message})
            if assistant_message:
                messages.append({"role": "assistant", "content": assistant_message})

        messages.append({"role": "user", "content": user_prompt})
        response = client.chat.completions.create(
            model=CHAT_MODEL,
            temperature=temperature,
            messages=messages,
        )
        answer = response.choices[0].message.content or ""
        return {
            "answer": answer.strip(),
            "context_text": context_text,
            "model": CHAT_MODEL,
        }
