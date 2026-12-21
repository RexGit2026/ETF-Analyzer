from __future__ import annotations

import csv
import io
import sqlite3
from typing import Any

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

from backend.services.analytics import (
    compute_aum_attribution,
    compute_breakdown,
    compute_etf_diff,
)

STATUS_ZH = {
    "NEW": "新納入",
    "REMOVED": "剔除",
    "INCREASED": "增持",
    "DECREASED": "減持",
    "ACTIVE_INCREASED": "主動增持",
    "ACTIVE_DECREASED": "主動減持",
    "FLOW_DRIVEN": "申贖帶動",
    "PRICE_DRIFT_ONLY": "純價格漂移",
    "UNCHANGED": "未變動",
    "SNAPSHOT": "快照",
}


def _style_header(ws: openpyxl.worksheet.worksheet.Worksheet, col_count: int) -> None:
    fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    font = Font(color="FFFFFF", bold=True)
    for col in range(1, col_count + 1):
        cell = ws.cell(row=1, column=col)
        cell.fill = fill
        cell.font = font
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.freeze_panes = "A2"


def export_etf_csv(conn: sqlite3.Connection, etf_id: int, from_date: str | None = None, to_date: str | None = None) -> tuple[str, bytes]:
    diff = compute_etf_diff(conn, etf_id, from_date=from_date, to_date=to_date)
    sym = diff["etf"]["symbol"]
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "識別鍵", "代號", "名稱", "類型", "變化狀態",
        f"前期權重%({diff['from_date']})", f"本期權重%({diff['to_date']})", "權重變化Δ%",
        "前期股數/面額", "本期股數/面額", "股數/面額增減", "股數變化%",
        "估計買賣金額(原生幣別)", "估計買賣金額(TWD)", "產業", "票息%", "到期日",
    ])
    for item in diff["items"]:
        writer.writerow([
            item["constituent_key"],
            item["ticker"] or "",
            item["name"],
            item["holding_type"],
            STATUS_ZH.get(item["status"], item["status"]),
            item["weight_from"],
            item["weight_to"],
            item["delta_weight_pct"],
            item["qty_from"] if item["qty_from"] is not None else "",
            item["qty_to"] if item["qty_to"] is not None else "",
            item["delta_qty"] if item["delta_qty"] is not None else "",
            item["delta_qty_pct"] if item["delta_qty_pct"] is not None else "",
            item["est_flow_native"] if item["est_flow_native"] is not None else "",
            item["est_flow_twd"] if item["est_flow_twd"] is not None else "",
            item["sector"] or "",
            item["coupon_rate"] if item["coupon_rate"] is not None else "",
            item["maturity_date"] or "",
        ])
    filename = f"{sym}_holdings_{diff['to_date'] or 'latest'}.csv"
    return filename, buf.getvalue().encode("utf-8-sig")


def export_etf_xlsx(conn: sqlite3.Connection, etf_id: int, from_date: str | None = None, to_date: str | None = None) -> tuple[str, bytes]:
    diff = compute_etf_diff(conn, etf_id, from_date=from_date, to_date=to_date)
    attr = compute_aum_attribution(conn, etf_id, from_date=from_date, to_date=to_date)
    brk = compute_breakdown(conn, etf_id, as_of_date=diff["to_date"], compare_date=diff["from_date"])
    sym = diff["etf"]["symbol"]

    wb = openpyxl.Workbook()

    # Sheet 1: Diff
    ws1 = wb.active
    ws1.title = "持股變化明細"
    headers1 = [
        "識別鍵", "代號", "名稱", "類型", "狀態",
        "前期權重%", "本期權重%", "權重變化Δ%",
        "前期數量", "本期數量", "數量增減", "數量變化%",
        "每單位股數變化%", "估計買賣金額(原生)", "估計買賣金額(TWD)",
        "產業", "票息%", "到期日", "信評",
    ]
    ws1.append(headers1)
    for item in diff["items"]:
        ws1.append([
            item["constituent_key"], item["ticker"] or "", item["name"], item["holding_type"],
            STATUS_ZH.get(item["status"], item["status"]),
            item["weight_from"], item["weight_to"], item["delta_weight_pct"],
            item["qty_from"], item["qty_to"], item["delta_qty"], item["delta_qty_pct"],
            item["basket_delta_pct"], item["est_flow_native"], item["est_flow_twd"],
            item["sector"] or "", item["coupon_rate"], item["maturity_date"] or "", item["credit_rating"] or "",
        ])
    _style_header(ws1, len(headers1))

    # Sheet 2: Latest Holdings
    ws2 = wb.create_sheet("最新完整持股")
    headers2 = ["代號", "ISIN/CUSIP", "名稱", "類型", "權重%", "股數", "面額", "市值", "幣別", "產業", "國家", "票息%", "到期日"]
    ws2.append(headers2)
    for item in diff["items"]:
        if item["status"] == "REMOVED":
            continue
        ws2.append([
            item["ticker"] or "", item["isin_or_cusip"] or "", item["name"], item["holding_type"],
            item["weight_to"], item["shares_to"], item["par_value_to"], item["market_value_to"],
            item["currency"], item["sector"] or "", item["country"] or "", item["coupon_rate"], item["maturity_date"] or "",
        ])
    _style_header(ws2, len(headers2))

    # Sheet 3: AUM Attribution
    ws3 = wb.create_sheet("規模與資金流拆解")
    headers3 = ["日期", "單位淨值(NAV)", "收盤價", "折溢價%", "發行單位數", "資產規模(AUM)", "單日總變動", "單日價格貢獻", "單日申贖貢獻", "累計價格貢獻", "累計申贖貢獻"]
    ws3.append(headers3)
    for row in attr.get("series", []):
        ws3.append([
            row.get("as_of_date"), row.get("nav"), row.get("market_price"), row.get("premium_discount_pct"),
            row.get("shares_outstanding"), row.get("aum_native"), row.get("daily_aum_change"),
            row.get("daily_price_contrib"), row.get("daily_flow_contrib"),
            row.get("cum_price_contrib"), row.get("cum_flow_contrib"),
        ])
    _style_header(ws3, len(headers3))

    # Sheet 4: Breakdown
    ws4 = wb.create_sheet("產業或年期分布")
    headers4 = ["分類", "項目", "權重%", "前期權重%", "變化Δ%"]
    ws4.append(headers4)
    for s in brk.get("sectors", []):
        ws4.append(["產業", s["name"], s["weight_to"], s["weight_from"], s["delta"]])
    for m in brk.get("maturity_buckets", []):
        if m["weight_pct"] > 0:
            ws4.append(["債券到期年期", m["bucket"], m["weight_pct"], None, None])
    _style_header(ws4, len(headers4))

    for ws in (ws1, ws2, ws3, ws4):
        for col_cells in ws.columns:
            length = max(len(str(c.value or "")) for c in col_cells[:50])
            ws.column_dimensions[col_cells[0].column_letter].width = min(max(length + 3, 12), 36)

    out = io.BytesIO()
    wb.save(out)
    filename = f"{sym}_analysis_{diff['to_date'] or 'latest'}.xlsx"
    return filename, out.getvalue()


def export_portfolio_xlsx(result: dict[str, Any]) -> tuple[str, bytes]:
    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "投資組合配置"
    h1 = ["ETF 代號", "名稱", "市場", "幣別", "組合權重%", f"換算金額({result['display_currency']})", "最新持股日"]
    ws1.append(h1)
    for a in result.get("allocations", []):
        ws1.append([a["symbol"], a["name"], a["market"], a["etf_currency"], a["portfolio_weight_pct"], a["display_value"], a["as_of_date"] or ""])
    _style_header(ws1, len(h1))

    ws2 = wb.create_sheet("穿透個股總曝險")
    h2 = ["識別鍵", "代號", "名稱", "類型", "幣別", "產業", "真實總權重%", f"真實金額({result['display_currency']})", "來源 ETF"]
    ws2.append(h2)
    for h in result.get("holdings", []):
        srcs = ", ".join(f"{s['symbol']}({s['contrib_pct']:.2f}%)" for s in h.get("sources", []))
        ws2.append([h["constituent_key"], h["ticker"] or "", h["name"], h["holding_type"], h["currency"], h["sector"], h["effective_weight_pct"], h.get("effective_value"), srcs])
    _style_header(ws2, len(h2))

    ws3 = wb.create_sheet("資產與產業分布")
    h3 = ["維度", "類別", "權重%"]
    ws3.append(h3)
    for x in result.get("asset_class_split", []):
        ws3.append(["資產類別", x["name"], x["weight_pct"]])
    for x in result.get("currency_split", []):
        ws3.append(["幣別", x["name"], x["weight_pct"]])
    for x in result.get("sector_split", []):
        ws3.append(["產業", x["name"], x["weight_pct"]])
    _style_header(ws3, len(h3))

    out = io.BytesIO()
    wb.save(out)
    return "portfolio_lookthrough.xlsx", out.getvalue()
