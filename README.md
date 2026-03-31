# Railway PDF RAG 問答系統

這個專案是一個可直接部署到 Railway 的 Web 版 PDF RAG 問答系統，使用以下技術：

- Flask
- OpenAI API
- FAISS CPU
- PyMuPDF

所有持久化資料都會放在 `DATA_DIR` 指定的目錄中，包含：

- `kb/`：上傳的 PDF
- `index/faiss.index`：FAISS 索引
- `index/metadata.pkl`：chunk metadata
- `index/index_config.json`：索引參數
- `settings.json`：系統設定

若本機未設定 `DATA_DIR`，會自動 fallback 到專案內的 `data/`。

## 專案重點

- 四欄式 Web UI
- PDF 上傳、刪除、文件清單顯示
- 字元切 chunk，支援 `chunk_size` 與 `overlap`
- RAG ON / OFF 切換
- `temperature`、`top-k`、對話輪數可調
- 顯示檢索 chunks 與實際送給模型的 Context
- 設定可儲存到 `DATA_DIR/settings.json`
- 可直接部署到 Railway

## Railway 部署設定

### 1. 準備專案

把這個專案推到 GitHub，確認以下檔案已存在：

- `app.py`
- `requirements.txt`
- `Procfile`
- `runtime.txt`

Railway 會用 `Procfile` 啟動服務：

```txt
web: gunicorn app:app
```

### 2. 在 Railway 建立新專案

1. 登入 Railway
2. 點選 `New Project`
3. 選擇 `Deploy from GitHub repo`
4. 選擇這個專案的 GitHub repository

### 3. 建立 Railway Volume

這個專案必須使用 Volume 保存 PDF、索引與設定檔，不然重啟後資料會遺失。

操作方式：

1. 進入 Railway 專案
2. 新增一個 Volume
3. 將 Volume 掛載到：

```txt
/data
```

### 4. 設定環境變數

進入 Railway 專案的 Variables，至少設定以下兩個：

```txt
OPENAI_API_KEY=你的 OpenAI API Key
DATA_DIR=/data
```

說明：

- `OPENAI_API_KEY`：提供 OpenAI embeddings 與 chat completions 使用
- `DATA_DIR=/data`：指定所有持久化資料都寫進 Railway Volume

### 5. 部署後的資料結構

部署成功後，系統會自動建立以下目錄：

```txt
/data
├─ kb/
├─ index/
│  ├─ faiss.index
│  ├─ metadata.pkl
│  └─ index_config.json
└─ settings.json
```

### 6. Railway 啟動方式

Railway 會自動安裝 `requirements.txt`，並使用以下指令啟動：

```txt
gunicorn app:app
```

不需要額外手動設定啟動命令，只要 `Procfile` 存在即可。

### 7. 部署完成後如何使用

1. 開啟 Railway 提供的網域
2. 進入首頁後先上傳 PDF
3. 視需要調整：
   - `chunk_size`
   - `overlap`
   - `top-k`
   - `temperature`
   - `System Prompt`
4. 點選 `重建索引`
5. 開始問答

### 8. 什麼情況需要重建索引

以下情況都要重建索引：

- 新增 PDF
- 刪除 PDF
- 修改 `chunk_size`
- 修改 `overlap`

如果 UI 參數與目前索引參數不一致，畫面會顯示提示。

### 9. 部署失敗時優先檢查

如果 Railway 部署後不能正常使用，先檢查這幾項：

1. `OPENAI_API_KEY` 是否有設定
2. `DATA_DIR` 是否設成 `/data`
3. Railway Volume 是否真的掛載到 `/data`
4. 是否已上傳 PDF 並重建索引
5. PDF 是否為文字型 PDF，而不是掃描圖檔 PDF

## 本機開發方式

### Windows PowerShell

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:OPENAI_API_KEY="你的 OpenAI API Key"
python app.py
```

若你也想在本機模擬 Railway Volume，可額外設定：

```powershell
$env:DATA_DIR="C:\你的路徑\data"
python app.py
```

若未設定 `DATA_DIR`，會自動使用：

```txt
./data
```

啟動後開啟：

```txt
http://127.0.0.1:8000
```

## 注意事項

- 只支援文字型 PDF，不做 OCR
- `settings.json` 不會放在專案根目錄，而是放在 `DATA_DIR`
- Railway 重啟後，資料是否保留取決於你是否正確掛載 Volume
