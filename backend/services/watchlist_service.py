from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from backend.config import DATA_DIR
from backend.database import now_iso

WATCHLISTS_PATH = DATA_DIR / "watchlists.json"

DEFAULT_WATCHLIST_GROUPS: list[dict[str, Any]] = [
    {
        "id": "tw_core",
        "name": "台股核心市值與高息",
        "market": "TW",
        "description": "台股主流權值、高股息與科技指標 ETF（10 檔）",
        "is_preset": True,
        "items": [
            {"symbol": "0050", "market": "TW", "name": "元大台灣50", "category": "市值型", "note": ""},
            {"symbol": "006208", "market": "TW", "name": "富邦台50", "category": "市值型", "note": ""},
            {"symbol": "0056", "market": "TW", "name": "元大高股息", "category": "高股息", "note": ""},
            {"symbol": "00878", "market": "TW", "name": "國泰永續高股息", "category": "高股息", "note": ""},
            {"symbol": "00919", "market": "TW", "name": "群益台灣精選高息", "category": "高股息", "note": ""},
            {"symbol": "00929", "market": "TW", "name": "復華台灣科技優息", "category": "高股息/科技", "note": ""},
            {"symbol": "00713", "market": "TW", "name": "元大台灣高息低波", "category": "高股息/低波", "note": ""},
            {"symbol": "00939", "market": "TW", "name": "統一台灣高息動能", "category": "高股息", "note": ""},
            {"symbol": "00733", "market": "TW", "name": "富邦臺灣中小", "category": "中小型", "note": ""},
            {"symbol": "00757", "market": "TW", "name": "統一FANG+", "category": "海外科技", "note": ""},
        ],
    },
    {
        "id": "tw_active",
        "name": "台股主動型 ETF",
        "market": "TW",
        "description": "台股主動操作 ETF 追蹤（每日換股關注）",
        "is_preset": True,
        "items": [
            {"symbol": "00981A", "market": "TW", "name": "主動統一台股增長", "category": "主動台股", "note": "統一投信每日直連"},
            {"symbol": "00980A", "market": "TW", "name": "主動野村臺灣優選", "category": "主動台股", "note": ""},
            {"symbol": "00982A", "market": "TW", "name": "主動群益台灣強棒", "category": "主動台股", "note": ""},
            {"symbol": "00984A", "market": "TW", "name": "主動安聯台灣高息", "category": "主動台股", "note": ""},
            {"symbol": "00988A", "market": "TW", "name": "主動統一全球創新", "category": "主動海外", "note": "統一投信每日直連"},
            {"symbol": "00992A", "market": "TW", "name": "主動群益科技創新", "category": "主動台股", "note": ""},
            {"symbol": "00993A", "market": "TW", "name": "主動安聯台灣", "category": "主動台股", "note": ""},
            {"symbol": "00403A", "market": "TW", "name": "主動統一升級50", "category": "主動台股", "note": "統一投信每日直連"},
            {"symbol": "00406A", "market": "TW", "name": "主動中信台灣收益", "category": "主動台股", "note": ""},
            {"symbol": "00415A", "market": "TW", "name": "主動群益核心50", "category": "主動台股", "note": ""},
        ],
    },
    {
        "id": "bond_mix",
        "name": "台美債券型 ETF",
        "market": "MIX",
        "description": "長天期美債與投資等級債核心標的",
        "is_preset": True,
        "items": [
            {"symbol": "00679B", "market": "TW", "name": "元大美債20年", "category": "長天期美債", "note": "元大每日直連"},
            {"symbol": "00687B", "market": "TW", "name": "國泰20年美債", "category": "長天期美債", "note": ""},
            {"symbol": "00937B", "market": "TW", "name": "群益ESG投等債20+", "category": "投等債", "note": ""},
            {"symbol": "00931B", "market": "TW", "name": "統一美債20年", "category": "長天期美債", "note": "統一投信每日直連"},
            {"symbol": "00870B", "market": "TW", "name": "元大15年EM主權債", "category": "新興債", "note": "元大每日直連"},
            {"symbol": "TLT", "market": "US", "name": "iShares 20+ Year Treasury Bond ETF", "category": "長天期美債", "note": ""},
            {"symbol": "AGG", "market": "US", "name": "iShares Core U.S. Aggregate Bond ETF", "category": "綜合債", "note": ""},
            {"symbol": "BND", "market": "US", "name": "Vanguard Total Bond Market ETF", "category": "綜合債", "note": ""},
        ],
    },
    {
        "id": "us_tech",
        "name": "美股科技與大盤",
        "market": "US",
        "description": "美股核心指數、半導體與主題創新 ETF",
        "is_preset": True,
        "items": [
            {"symbol": "SPY", "market": "US", "name": "SPDR S&P 500 ETF Trust", "category": "大盤指數", "note": ""},
            {"symbol": "VOO", "market": "US", "name": "Vanguard S&P 500 ETF", "category": "大盤指數", "note": ""},
            {"symbol": "VTI", "market": "US", "name": "Vanguard Total Stock Market ETF", "category": "全市場", "note": ""},
            {"symbol": "QQQ", "market": "US", "name": "Invesco QQQ Trust", "category": "科技成長", "note": ""},
            {"symbol": "SOXX", "market": "US", "name": "iShares Semiconductor ETF", "category": "半導體", "note": ""},
            {"symbol": "SMH", "market": "US", "name": "VanEck Semiconductor ETF", "category": "半導體", "note": ""},
            {"symbol": "ARKK", "market": "US", "name": "ARK Innovation ETF", "category": "主動創新", "note": ""},
            {"symbol": "SCHD", "market": "US", "name": "Schwab U.S. Dividend Equity ETF", "category": "高股息", "note": ""},
        ],
    },
    {
        "id": "my_custom",
        "name": "我的自選名單",
        "market": "MIX",
        "description": "自由編輯、搬移與備註的個人追蹤群組",
        "is_preset": False,
        "items": [
            {"symbol": "0050", "market": "TW", "name": "元大台灣50", "category": "市值型", "note": ""},
            {"symbol": "00981A", "market": "TW", "name": "主動統一台股增長", "category": "主動台股", "note": ""},
            {"symbol": "QQQ", "market": "US", "name": "Invesco QQQ Trust", "category": "科技成長", "note": ""},
            {"symbol": "TLT", "market": "US", "name": "iShares 20+ Year Treasury Bond ETF", "category": "長天期美債", "note": ""},
        ],
    },
]


def load_watchlists(path: Path | None = None) -> dict[str, Any]:
    target = path or WATCHLISTS_PATH
    if not target.exists():
        data = {"version": 1, "updated_at": now_iso(), "groups": copy.deepcopy(DEFAULT_WATCHLIST_GROUPS)}
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return data
    try:
        return json.loads(target.read_text(encoding="utf-8"))
    except Exception:
        return {"version": 1, "updated_at": now_iso(), "groups": copy.deepcopy(DEFAULT_WATCHLIST_GROUPS)}


def save_watchlists(groups: list[dict[str, Any]], path: Path | None = None) -> dict[str, Any]:
    target = path or WATCHLISTS_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    data = {"version": 1, "updated_at": now_iso(), "groups": groups}
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data


def reset_watchlists(path: Path | None = None) -> dict[str, Any]:
    return save_watchlists(copy.deepcopy(DEFAULT_WATCHLIST_GROUPS), path=path)
