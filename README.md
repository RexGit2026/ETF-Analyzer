# 台美股 ETF 持股成分、變化與規模歸因分析系統

本機與 GitHub Pages 雙棲的台美股 ETF 追蹤與分析儀表板，同時支援 **股票型與債券型 ETF**、**台股全市場 ~366 檔規模追蹤**、**XQ 風格任意兩日持股變化比對**，並支援 **GitHub Actions 每日自動累積歷史資料**。

## 核心功能

1. **XQ 風格單一 ETF 頁面（六合一分頁）**：整合 `持股明細`、`區域分布`、`產業分布`、`持有類股/債券年期`、`投資比例彙總表`、`規模與資金流拆解`，提供 **任意兩日日期區間** 與 **`1日 / 2日 / 3日 / 5日 / 10日 / 30日`** 快捷切換、`全部 / 加碼 / 減碼 / 新增持有 / 出清 / 持平` 篩選與精確千分位股數。
2. **台股真實每日持股＋全台 ~366 檔規模追蹤**：
   - 內建統一投信當日 JSON 解析器（支援 `00981A` 主動統一台股增長，含股票＋台指期貨＋淨資產/單位數）。
   - 內建元大官網 `__NUXT__` 當日解析器（完整抓取 `0050` 50 檔股票＋期貨、`00679B` 40 檔美債）。
   - 透過證交所 `all_etf.txt` 一鍵追蹤全台 ~366 檔 ETF 每日淨值、發行單位數、折溢價與申贖流向。
3. **ETF 規模縮小／放大歸因拆解**：無殘差恆等式 `ΔAUM = 價格／淨值貢獻 + 申購／贖回淨流量貢獻`，搭配瀑布圖與累計雙軸圖。
4. **跨 ETF 重疊度與個人投資組合透視**：加權重疊熱力圖與台幣／美金自動換算穿透分析。
5. **個股／債券反向追蹤與多檔 ETF 共振買賣排行**。
6. **異動警示、CSV / 4 工作表 Excel 匯出**。

## 本機快速啟動

雙擊 **`scripts\start.bat`**（或 PowerShell 執行 `.\scripts\start.ps1`），自動開啟 `http://127.0.0.1:8000`。

## CLI 常用指令

```powershell
# 同步全台 ~366 檔台股 ETF 規模、淨值、折溢價與單位數
.\.venv\Scripts\python.exe -m backend.cli sync-tw-market

# 同步核心追蹤池最新持股、股價與匯率
.\.venv\Scripts\python.exe -m backend.cli sync --market ALL

# 匯出 GitHub Pages 靜態 JSON 資料包
.\.venv\Scripts\python.exe -m backend.cli export-static --out frontend/public/static-data

# 回補美股歷史快照（SEC Form N-PORT 精準系列）
.\.venv\Scripts\python.exe -m backend.cli backfill --symbol SOXX --periods 3
.\.venv\Scripts\python.exe -m backend.cli backfill --symbol TLT --periods 3

# 查看目前資料庫狀態
.\.venv\Scripts\python.exe -m backend.cli status
```

## 如何在自己的 GitHub 啟用「免費每日自動更新＋雲端網頁」

專案已內建 [daily-sync.yml](.github/workflows/daily-sync.yml)，推上 GitHub 後電腦關機也能每天自動抓資料並發布免費網站：

1. 在 GitHub 建立一個 **Public Repository**（例如 `etf-analyzer`；若使用 Private Repo，Actions 仍可免費每日累積 SQLite 資料庫，只是免費 GitHub Pages 僅限 Public Repo）。
2. 將此資料夾推送至您的 GitHub Repository：
   ```powershell
   git init
   git add .
   git commit -m "Initial commit: ETF Analyzer"
   git branch -M main
   git remote add origin https://github.com/<你的帳號>/<repo名稱>.git
   git push -u origin main
   ```
3. 到 GitHub Repository 的 **Settings → Actions → General → Workflow permissions**，選擇 **Read and write permissions** 並儲存。
4. 到 **Settings → Pages → Build and deployment → Source**，選擇 **GitHub Actions**。
5. 到 **Actions → Daily ETF Sync & Deploy Pages** 點擊 **Run workflow** 測試第一次執行；完成後即可打開 `https://<你的帳號>.github.io/<repo名稱>/` 使用雲端版儀表板，之後每個交易日台灣 18:00（台股盤後）與 08:00（美股盤後）都會自動更新並永久累積每日歷史！

## 測試

```powershell
.\.venv\Scripts\python.exe -m pytest tests/ -v
```
