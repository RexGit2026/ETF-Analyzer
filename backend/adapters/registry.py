from __future__ import annotations

import json
import logging
from typing import Any

from backend.adapters.base import BaseHoldingAdapter, SnapshotResult
from backend.adapters.tw_api_optional import FinMindOptionalAdapter, FugleOptionalAdapter
from backend.adapters.tw_ezmoney import EzMoneyAdapter
from backend.adapters.tw_issuers import (
    CapitalEtfAdapter,
    CathayEtfAdapter,
    FhTrustEtfAdapter,
    FubonEtfAdapter,
    YuantaEtfAdapter,
)
from backend.adapters.tw_moneydj import MoneyDJAdapter
from backend.adapters.tw_wantgoo import WantGooAdapter
from backend.adapters.us_api_optional import EodhdOptionalAdapter, FmpOptionalAdapter
from backend.adapters.us_ark import ArkAdapter
from backend.adapters.us_invesco import InvescoAdapter
from backend.adapters.us_ishares import ISharesAdapter
from backend.adapters.us_schwab import SchwabAdapter
from backend.adapters.us_sec_nport import SecNportAdapter
from backend.adapters.us_ssga import SsgaAdapter
from backend.adapters.us_vaneck import VanEckAdapter
from backend.adapters.us_vanguard import VanguardAdapter

logger = logging.getLogger(__name__)

ADAPTER_MAP: dict[str, BaseHoldingAdapter] = {
    "tw_yuanta": YuantaEtfAdapter(),
    "tw_ezmoney": EzMoneyAdapter(),
    "tw_cathay": CathayEtfAdapter(),
    "tw_capital": CapitalEtfAdapter(),
    "tw_fubon": FubonEtfAdapter(),
    "tw_fhtrust": FhTrustEtfAdapter(),
    "tw_wantgoo": WantGooAdapter(),
    "tw_moneydj": MoneyDJAdapter(),
    "tw_fugle": FugleOptionalAdapter(),
    "tw_finmind": FinMindOptionalAdapter(),
    "us_ishares": ISharesAdapter(),
    "us_ssga": SsgaAdapter(),
    "us_ark": ArkAdapter(),
    "us_invesco": InvescoAdapter(),
    "us_vanguard": VanguardAdapter(),
    "us_vaneck": VanEckAdapter(),
    "us_schwab": SchwabAdapter(),
    "us_sec_nport": SecNportAdapter(),
    "us_fmp": FmpOptionalAdapter(),
    "us_eodhd": EodhdOptionalAdapter(),
}


def prepare_etf_dict(row: Any) -> dict[str, Any]:
    d = dict(row)
    raw_cfg = d.get("adapter_config_json")
    if isinstance(raw_cfg, str):
        try:
            d["adapter_config"] = json.loads(raw_cfg)
        except Exception:
            d["adapter_config"] = {}
    elif "adapter_config" not in d:
        d["adapter_config"] = {}
    return d


def build_adapter_chain(etf_dict: dict[str, Any], settings: dict[str, str]) -> list[BaseHoldingAdapter]:
    market = str(etf_dict.get("market", "TW")).upper()
    primary_key = str(etf_dict.get("adapter_key", "auto"))
    chain_keys: list[str] = []

    if market == "TW":
        if settings.get("fugle_api_key"):
            chain_keys.append("tw_fugle")
        if primary_key in ("tw_yuanta", "tw_ezmoney") and primary_key not in chain_keys:
            chain_keys.append(primary_key)
        if "tw_wantgoo" not in chain_keys:
            chain_keys.append("tw_wantgoo")
        if "tw_moneydj" not in chain_keys:
            chain_keys.append("tw_moneydj")
        if settings.get("finmind_api_key") and "tw_finmind" not in chain_keys:
            chain_keys.append("tw_finmind")
    else:
        if primary_key in ADAPTER_MAP and primary_key not in chain_keys:
            chain_keys.append(primary_key)
        if "us_sec_nport" not in chain_keys:
            chain_keys.append("us_sec_nport")
        if settings.get("fmp_api_key") and "us_fmp" not in chain_keys:
            chain_keys.append("us_fmp")
        if settings.get("eodhd_api_key") and "us_eodhd" not in chain_keys:
            chain_keys.append("us_eodhd")

    return [ADAPTER_MAP[k] for k in chain_keys if k in ADAPTER_MAP]


def fetch_latest_with_fallback(etf_row: Any, settings: dict[str, str]) -> tuple[SnapshotResult, list[str]]:
    etf_dict = prepare_etf_dict(etf_row)
    chain = build_adapter_chain(etf_dict, settings)
    errors: list[str] = []

    for adapter in chain:
        try:
            snap = adapter.fetch_latest(etf_dict, settings)
            if snap.holdings:
                return snap, errors
            errors.append(f"{adapter.key}: returned 0 holdings")
        except Exception as exc:
            msg = f"{adapter.key}: {exc}"
            logger.info("Fallback trace for %s -> %s", etf_dict["symbol"], msg)
            errors.append(msg)

    raise RuntimeError(f"All adapters failed for {etf_dict['symbol']}: " + " | ".join(errors))


def fetch_historical_with_fallback(
    etf_row: Any, periods: int, settings: dict[str, str]
) -> tuple[list[SnapshotResult], list[str]]:
    etf_dict = prepare_etf_dict(etf_row)
    errors: list[str] = []
    market = str(etf_dict.get("market", "TW")).upper()

    if market == "US":
        candidates: list[BaseHoldingAdapter] = []
        primary_key = str(etf_dict.get("adapter_key", ""))
        if primary_key == "us_ishares":
            candidates.append(ADAPTER_MAP["us_ishares"])
        candidates.append(ADAPTER_MAP["us_sec_nport"])
    else:
        candidates = []
        if settings.get("fugle_api_key"):
            candidates.append(ADAPTER_MAP["tw_fugle"])

    if not candidates:
        raise RuntimeError(
            f"{etf_dict['symbol']} 免費模式暫無歷史回補來源；台股可透過 CSV 匯入歷史快照，或於設定填入 Fugle API Key。"
        )

    for adapter in candidates:
        try:
            snaps = adapter.fetch_historical(etf_dict, periods, settings)
            if snaps:
                return snaps, errors
            errors.append(f"{adapter.key}: returned 0 historical snapshots")
        except Exception as exc:
            errors.append(f"{adapter.key}: {exc}")

    raise RuntimeError(f"Historical backfill failed for {etf_dict['symbol']}: " + " | ".join(errors))
